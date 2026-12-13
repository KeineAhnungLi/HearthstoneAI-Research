"""Offline BC, same 128 x 3 x 4 DeckPolicy for general and approved specialist packs.
Only Python, NumPy and PyTorch are needed. Uses a fixed, train-internal group split."""
from pathlib import Path
import argparse, json, hashlib, time, random, os, sys
import numpy as np
import torch
import torch.nn.functional as F
from deck_policy import DeckPolicy, KINDS, VERSION, PolicyRunner, CONSEQUENCE_FIELDS

HERE=Path(__file__).resolve().parent
CONFIG=dict(dim=128,layers=3,heads=4,dropout=.15,consequences='enabled')
def read(p):return json.loads(p.read_text('utf8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,x):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf8')
    os.replace(tmp,p)

class Packed:
    def __init__(self,root,part):
        # Merge equivalent ragged blocks without object/pickle deserialization.
        keys=('sizes','cats','nums','selected','mask','refs','kinds','action_nums','consequences')
        blocks={k:[] for k in keys}
        for chunk in part['chunks']:
            f=root/chunk['file']
            if sha(f)!=chunk['sha256']:raise ValueError('tensor checksum failed')
            with np.load(f,allow_pickle=False) as z:
                if set(z.files)!=set(keys):raise ValueError('unrecognized tensor field')
                for k in keys:blocks[k].append(z[k])
            s=blocks['sizes'][-1]
            if s.shape!=(chunk['rows'],3) or s[:,0].sum()!=len(blocks['cats'][-1]) or s[:,1].sum()!=len(blocks['kinds'][-1]):
                raise ValueError('Invalid ragged offsets')
        for key,ls in blocks.items():
            if key in ('selected','cats'):
                width=max(x.shape[1] for x in ls)
                for j,x in enumerate(ls):
                    if x.shape[1]<width:ls[j]=np.pad(x,((0,0),(0,width-x.shape[1])),constant_values=0 if key=='cats' else -1)
            setattr(self,key,np.concatenate(ls))
            ls.clear()
        self.nt,self.na,self.y=self.sizes.T.astype(np.int64)
        self.rt=self.nt.cumsum()-self.nt
        self.ra=self.na.cumsum()-self.na
        if np.any(self.nt<1) or np.any(self.na<2) or np.any(self.y<0) or np.any(self.y>=self.na) or not np.all(self.mask[self.ra+self.y]):
            raise ValueError('invalid labels')
        self.kind=self.kinds[self.ra+self.y]
        self.mull=np.flatnonzero(self.kind==KINDS.index('mulligan'))
        if not self.mull.size:raise ValueError('No verified mulligan labels')
    def batch(self,ix,device):
        def gather(n,start):
            l=n[ix,None];a=np.arange(l.max())
            return start[ix,None]+np.minimum(a,l-1),a>=l
        r,pad=gather(self.nt,self.rt)
        a,no=gather(self.na,self.ra)
        d={'cats':self.cats[r].astype(np.int64),'nums':self.nums[r],'padding':pad,
           'refs':self.refs[a].astype(np.int64),'kinds':self.kinds[a].astype(np.int64),
           'action_nums':self.action_nums[a],'selected':self.selected[a].astype(np.int64),
           'mask':self.mask[a]&~no,'labels':self.y[ix],'consequences':self.consequences[a]}
        return {k:torch.from_numpy(v).to(device) for k,v in d.items()}

@torch.inference_mode()
def evaluate(model,data,dev,batch):
    model.eval()
    n=len(data.y);nll=np.zeros(n);ok=np.zeros(n,dtype=bool);top3=ok.copy()
    types=[];correct=[];seen=[]
    for j in range(0,n,batch):
        ix=np.arange(j,min(n,j+batch))
        b=data.batch(ix,dev)
        logits=model(b)
        labels=b['labels']
        loss=F.cross_entropy(logits,labels,reduction='none')
        if not torch.isfinite(loss).all():raise RuntimeError('Non-finite validation loss')
        nll[ix]=loss.cpu().numpy()
        pred=logits.argmax(1).cpu().numpy()
        ok[ix]=pred==data.y[ix]
        top3[ix]=(logits.topk(min(3,logits.shape[1]),dim=-1).indices==labels[:,None]).any(dim=1).cpu().numpy()
        for k,row in enumerate(ix):
            if data.kind[row]!=KINDS.index('mulligan'):continue
            offers=set(data.selected[data.ra[row]:data.ra[row]+data.na[row]].ravel())-{-1}
            chosen=set(data.selected[data.ra[row]+data.y[row]])-{-1}
            guessed=set(data.selected[data.ra[row]+pred[k]])-{-1}
            seen.append(len(offers));correct.append(len(offers)-len(chosen^guessed))
    def group(mask):
        count=int(np.sum(mask))
        return dict(n=count,top1=float(ok[mask].mean()),top3=float(top3[mask].mean()),nll=float(nll[mask].mean())) if count else None
    mul=data.kind==KINDS.index('mulligan')
    other=~mul
    by_kind={k:group(data.kind==i) for i,k in enumerate(KINDS) if np.any(data.kind==i)}
    score=float(.2*nll[mul].mean()+.8*nll[other].mean()) if np.any(other) else float(nll.mean())
    return dict(**group(np.ones(n,dtype=bool)),selection_loss=score,ordinary=group(other&(data.kind!=KINDS.index('choose'))),
                by_kind=by_kind,mulligan_per_card=sum(correct)/sum(seen) if sum(seen) else None)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,default=HERE)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--epochs',type=int,default=6);p.add_argument('--batch',type=int,default=96)
    p.add_argument('--device',choices=['auto','cpu','cuda'],default='auto')
    p.add_argument('--seed',type=int,default=1213);p.add_argument('--threads',type=int,default=3)
    p.add_argument('--lr',type=float,default=4e-4)
    args=p.parse_args();start=time.time()
    if min(args.epochs,args.batch,args.threads)<1:raise ValueError('Positive parameters required')
    dev=('cuda' if torch.cuda.is_available() else 'cpu') if args.device=='auto' else args.device
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed);random.seed(args.seed);rng=np.random.default_rng(args.seed)
    if dev=='cuda':
        torch.cuda.manual_seed_all(args.seed)
        torch.set_float32_matmul_precision('high')
    src=args.data;out=args.out
    meta=read(src/'meta.json')
    if meta['schema']!='BC1213-candidate-v1' or list(CONSEQUENCE_FIELDS)!=meta['components']:raise ValueError('Incompatible feature pack')
    if meta['scope']=='specialist':
        if sum(x['games'] for x in meta['parts'].values())<100 or sum(x['mulligan_games'] for x in meta['parts'].values())<80:
            raise ValueError('Specialist training blocked by insufficient examples')
    elif meta['scope']!='general':raise ValueError('Unknown scope')
    if sha(HERE/'deck_policy.py')!=meta['policy_sha256'] or sha(src/'vocab.json')!=meta['vocab_sha256']:raise ValueError('Feature or vocabulary digest mismatch')
    vocab=read(src/'vocab.json')
    out.mkdir(parents=True,exist_ok=True)
    if (out/'best.pt').exists():raise FileExistsError('Choose a fresh output directory')
    train=Packed(src,meta['parts']['train']);val=Packed(src,meta['parts']['valid'])
    model=DeckPolicy(len(vocab),**CONFIG).to(dev)
    opt=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=.02)
    count=sum(x.numel() for x in model.parameters())
    common=dict(scope=meta['scope'],smoke=bool(meta['smoke']),config=CONFIG,parameters=count,seed=args.seed,
                torch=str(torch.__version__),device=dev,gpu=torch.cuda.get_device_name(0) if dev=='cuda' else None,
                train_decisions=len(train.y),internal_valid_decisions=len(val.y),batch=args.batch,
                pack_sha256=sha(src/'meta.json'),selection='0.2 mulligan NLL + 0.8 non-mulligan NLL',test_used=False)
    print(json.dumps(common),flush=True)
    best=float('inf');curves=[];best_epoch=0
    for epoch in range(1,args.epochs+1):
        model.train()
        extra=max(0,round((len(train.y)-len(train.mull))*.25)-len(train.mull))
        order=np.concatenate([np.arange(len(train.y)),rng.choice(train.mull,extra,replace=True)])
        rng.shuffle(order);total=torch.zeros((),device=dev)
        for start_i in range(0,len(order),args.batch):
            ix=order[start_i:start_i+args.batch];b=train.batch(ix,dev)
            opt.zero_grad(set_to_none=True);logits=model(b);loss=F.cross_entropy(logits,b['labels'])
            loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True)
            opt.step();total+=loss.detach()*len(ix)
        metrics=evaluate(model,val,dev,args.batch)
        curve=dict(epoch=epoch,train_nll=float(total)/len(order),training_draws=len(order),
                   valid=metrics,elapsed_s=round(time.time()-start,1))
        curves.append(curve);print(json.dumps(curve),flush=True)
        if metrics['selection_loss']<best-.001:
            best=metrics['selection_loss'];best_epoch=epoch
            save=dict(schema_version=VERSION,model=model.state_dict(),model_config=CONFIG,
                      vocab=vocab,deck=meta['deck'],epoch=epoch,supports_mulligan=True)
            torch.save(save,out/'checkpoint.tmp');os.replace(out/'checkpoint.tmp',out/'best.pt')
        write(out/'progress.json',dict(status='training',epoch=epoch,best_epoch=best_epoch,summary=curve))
    runner=PolicyRunner(out/'best.pt',device=dev)
    check=evaluate(runner.model,val,dev,args.batch)
    if abs(check['selection_loss']-best)>1e-4:raise RuntimeError('Saved model verification failed')
    result=dict(**common,best_epoch=best_epoch,internal_validation=check,curves=curves,elapsed_s=round(time.time()-start,1),
                checkpoint_sha256=sha(out/'best.pt'))
    write(out/'metrics.json',result);write(out/'progress.json',dict(status='complete',best_epoch=best_epoch))
    print(json.dumps(dict(status='complete',best_epoch=best_epoch,valid_top1=check['top1'])),flush=True)
if __name__=='__main__':main()
