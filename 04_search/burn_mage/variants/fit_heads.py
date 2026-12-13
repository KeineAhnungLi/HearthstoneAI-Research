"""Per-list BC adapters, with immutable shared features and no validation/test input."""
import sys,copy,time,os,json,hashlib,math
import numpy as np, torch
import torch.nn.functional as F
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'03_models/datasets/burn_mage'))
from train import Packed,read,sha,write
from deck_policy import PolicyRunner,KINDS
torch.set_num_threads(3)
torch.manual_seed(1213)
src=Path(__file__).resolve().parent/'training'
base_path=ROOT/'artifacts/historical/449b7d4c0f6e40a99432.pt'
assert sha(base_path)=='449b7d4c0f6e40a99432743ad749dae514da274a029cc354fba02f5764aef189'
dst=Path(sys.argv[1]);dst.mkdir(exist_ok=True,parents=True)
base=PolicyRunner(base_path)
m=base.model.eval()
profile=read(src/'profiles.json')
data=Packed(src,dict(chunks=profile['chunks']))
group=np.array(profile['groups'],dtype=np.int32)
assert len(group)==len(data.y) and not np.any(data.na<2)
start=time.time()
# Retain only compact features of real action rows. No checkpoint receives a validation/split file.
with torch.no_grad():
    features=torch.empty((int(data.na.sum()),645),dtype=torch.float32)
    prior=torch.empty(len(features))
    order=np.argsort(data.nt,kind='stable')
    for k in range(0,len(order),64):
        ix=order[k:k+64];b=data.batch(ix,'cpu')
        logits,f=m(b,return_action_features=True)
        a=np.arange(int(max(data.na[ix])))
        used=a<data.na[ix,None]
        j=(a+data.ra[ix,None])[used]
        features[j]=f[used]
        prior[j]=logits[used]
    assert torch.isfinite(features).all()
print('Encoded',len(group),'positions in',time.time()-start,flush=True)
extra=torch.from_numpy(data.consequences)
mu=data.kind==KINDS.index('mulligan')
def weights(t):
    overlap=np.asarray(t['affinity']);balance=np.array(t['scale'])
    assert len(balance)==max(group)+1 and set(overlap)<={0,24,25,26,27,28,29,30}
    exact=(overlap==30);near=(overlap>=24)&~exact
    n=int(exact.sum())
    full=0.75*n/(n+12) if near.any() else 1.
    per=np.zeros(len(overlap))
    if n:per[exact]=full*balance[exact]/balance[exact].sum()
    if near.any():
        w=balance[near]*np.exp(1.0*(overlap[near]-29.))
        per[near]=(1-full)*w/w.sum()
    assert abs(per.sum()-1)<1e-8
    # Equalize games within each phase, then give 20% of total mass to full mulligan decisions.
    probs=np.zeros(len(group))
    for mask,rate in ((mu,.2),(~mu,.8)):
        c=np.bincount(group[mask],minlength=len(per))
        probs[mask]=per[group[mask]]/c[group[mask]]
        assert probs[mask].sum()>0
        probs[mask]*=rate/probs[mask].sum()
    assert not probs[overlap[group]==0].any()
    return probs,n,full,float(1/np.square(per).sum())
def fit(t):
    a=t['id'];pr,n,rate,effective=weights(t)
    # A separate optimizer, scorer and action-consequence projection for each list.
    scorer=copy.deepcopy(m.scorer).train()
    consequences=copy.deepcopy(m.consequence_score).train()
    params=list(scorer.parameters())+list(consequences.parameters())
    opt=torch.optim.AdamW(params,lr=0.000065,weight_decay=.02)
    steps=min(88,max(12,round(9+3.7*math.sqrt(effective))))
    rows=0;losses=[];picked=set();rng=np.random.default_rng(1213)
    ix0=np.flatnonzero(pr>0);order=np.concatenate([ix0,rng.choice(len(pr),size=steps*64,p=pr)])
    # Randomized sweep of the whole support plus targeted oversampling. Both
    # phases use the same weighted objective, even for a rare exact list.
    rng.shuffle(ix0)
    batches=[(ix0[j:j+128],True) for j in range(0,len(ix0),128)]
    batches.extend((b,False)for b in order[len(ix0):].reshape(steps,64))
    for ix,sweep in batches:
        picked.update(group[ix]);rows+=len(ix)
        v=np.arange(int(max(data.na[ix])));idx=data.ra[ix,None]+np.minimum(v,data.na[ix,None]-1)
        ok=torch.from_numpy((v<data.na[ix,None])&data.mask[idx])
        logits=(scorer(features[idx]).squeeze(-1)+consequences(extra[idx]).squeeze(-1)).masked_fill(~ok,-1.e8)
        teacher=prior[idx].masked_fill(~ok,-1.e8).softmax(-1)
        ce=F.cross_entropy(logits,torch.as_tensor(data.y[ix],dtype=torch.long),reduction='none')
        regularizer=-(teacher*logits.log_softmax(-1)).sum(-1)
        obj=ce*.75+regularizer*.25
        loss=(obj*torch.tensor(pr[ix],dtype=torch.float32)).sum()*len(batches[:math.ceil(len(ix0)/128)]) if sweep else obj.mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params,1.0,error_if_nonfinite=True);opt.step()
        losses.append(float(loss.detach()))
    assert all(math.isfinite(x)for x in losses)
    trained={'scorer.'+k:v.detach()for k,v in scorer.state_dict().items()}
    trained.update({'consequence_score.'+k:v.detach()for k,v in consequences.state_dict().items()})
    delta=sum((v-m.state_dict()[k]).square().sum().item()for k,v in trained.items())**.5
    assert delta>0 and len(picked)==sum(int(i>0)for i in t['affinity'])
    path=dst/f'{a}.pt'
    torch.save(trained,path)
    return dict(id=a,trainable=sum(p.numel()for p in params),support_games=len(picked),exact=n,exact_mass=rate,
        game_ess=effective,support_rows=len(ix0),mulligan=int(mu[ix0].sum()),steps=len(batches),resampled_steps=steps,draws=rows,
        l2_change=delta,head_sha256=sha(path))
stats={}
for target in profile['targets']:
    info=fit(target);stats[target['id']]=info
    print(target['id'],info['exact'],info['support_games'],info['steps'],round(info['l2_change'],4),flush=True)
assert len(stats)==32 and len({x['head_sha256']for x in stats.values()})==32
write(dst/'receipt.json',dict(base=sha(base_path),profiles=sha(src/'profiles.json'),seed=1213,torch=str(torch.__version__),
         script=sha(Path(__file__)),stats=stats,seconds=round(time.time()-start,2)))
print('complete',time.time()-start,flush=True)
