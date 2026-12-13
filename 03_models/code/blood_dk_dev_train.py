"""Train Blood DK on the archived split with matched initialization experiments."""
import argparse
import gzip
import json
import random
from types import SimpleNamespace

import torch
from torch import nn
from torch.nn import functional as F

from blood_dk_dev_data import OUT
from deck_policy import DeckPolicy, collate, encode
from run_burn_mage_transfer import OUT as OLD_SHARED
from train_deck_policy import digest, train_one
from train_ranked_policies import write


BASE=OLD_SHARED/'general/models/all-standard-shared/best.pt'


def simple_effects(row):
    action=row['input']['legal_actions'][row['label']]
    cards={e['ref']:e for e in row['input']['context']['entities']}
    source=cards.get(action.get('source'),{})
    target=cards.get(action.get('target'),{})
    out=[0]*15
    if action['kind'] in ('play','hero_power','trade','prepare'):
        out[8]=-(source.get('cost') or 0) if action['kind'] in ('play','hero_power') else -1
    if action['kind']=='play':
        out[3]=-1
        if source.get('type') in ('MINION','LOCATION'):
            out[2]=out[9]=1
    if action['kind']=='attack' and target.get('zone')=='hero':
        damage=max(0,source.get('atk') or 0)
        absorbed=min(damage,target.get('armor') or 0)
        offset=0 if target['owner']=='self' else 4
        out[offset]=-(damage-absorbed)
        out[offset+1]=-absorbed
    return out


def pretrain(arm, seed, batch_size):
    out=OUT/'pretraining'/arm/f'{seed}.pt'
    if out.exists() and out.with_suffix('.json').exists():
        return out
    torch.manual_seed(seed)
    template=torch.load(BASE,map_location='cpu',weights_only=True)
    config=template['model_config']
    vocab=template['vocab']
    model=DeckPolicy(len(vocab),**config).cuda()
    head=nn.Linear(config['dim']*5+5,15).cuda()
    optimizer=torch.optim.AdamW(list(model.parameters())+list(head.parameters()),lr=4e-4,weight_decay=.02)
    source=OUT/'mechanism.jsonl.gz'
    by_split={'train':[],'validation':[]}
    scale=torch.tensor([5,5,2,2,5,5,2,2,3,2,2,2,2,2,2],device='cuda')
    with gzip.open(source,'rt',encoding='utf8') as f:
        for line in f:
            row=json.loads(line)
            by_split[row['split']].append((encode(row['input'],vocab,row['label']),row['delta'],simple_effects(row)))
    rng=random.Random(seed)
    train=by_split['train']; valid=by_split['validation']
    print('pretrain',arm,seed,len(train),len(valid),flush=True)
    best=float('inf'); history=[]
    out.parent.mkdir(parents=True,exist_ok=True)
    for epoch in range(3):
        model.train()
        ids=list(range(len(train)));rng.shuffle(ids)
        for start in range(0,len(ids),batch_size):
            batch=[train[i] for i in ids[start:start+batch_size]]
            encoded=collate([r[0] for r in batch],'cuda')
            optimizer.zero_grad(set_to_none=True)
            logits,features=model(encoded,return_action_features=True)
            if arm=='imitation':
                loss=F.cross_entropy(logits,encoded['labels'])
            else:
                target=torch.tensor([r[1] for r in batch],device='cuda')
                picked=features[torch.arange(len(batch),device='cuda'),encoded['labels']]
                error=F.smooth_l1_loss(head(picked),target/scale,reduction='none')
                loss=(error*(1+2*(target!=0))).mean()
            loss.backward()
            optimizer.step()
        model.eval()
        nll=0.; sq=0.; zero=0.; nonzero_sq=0.; nonzero_zero=0.; nonzero=0; nonzero_correct=0; count=0
        field_errors=torch.zeros(15,device='cuda')
        field_rules=torch.zeros(15,device='cuda')
        field_nonzero=torch.zeros(15,device='cuda')
        rules_sq=rules_nz_sq=0.
        with torch.inference_mode():
            for start in range(0,len(valid),batch_size):
                batch=valid[start:start+batch_size]
                encoded=collate([r[0] for r in batch],'cuda')
                logits,features=model(encoded,return_action_features=True)
                if arm=='imitation':
                    nll+=F.cross_entropy(logits,encoded['labels'],reduction='sum').item()
                else:
                    target=torch.tensor([r[1] for r in batch],device='cuda')
                    rules=torch.tensor([r[2] for r in batch],device='cuda')
                    picked=features[torch.arange(len(batch),device='cuda'),encoded['labels']]
                    prediction=head(picked)*scale
                    error=(prediction-target).square()
                    sq+=error.sum().item()
                    zero+=target.square().sum().item()
                    nz=target!=0
                    rules_error=(rules-target).square()
                    rules_sq+=rules_error.sum().item()
                    rules_nz_sq+=rules_error[nz].sum().item()
                    field_errors+=error.sum(dim=0)
                    field_rules+=rules_error.sum(dim=0)
                    field_nonzero+=nz.sum(dim=0)
                    nonzero_sq+=error[nz].sum().item()
                    nonzero_zero+=target[nz].square().sum().item()
                    nonzero+=nz.sum().item()
                    nonzero_correct+=((prediction.round()==target)&nz).sum().item()
                    count+=target.numel()
        report={'epoch':epoch+1,'train_rows':len(train),'validation_rows':len(valid)}
        if arm=='imitation':
            score=nll/len(valid)
            report['nll']=score
        else:
            score=nonzero_sq/max(1,nonzero)
            report.update(mse=sq/max(1,count),zero_mse=zero/max(1,count),nonzero_mse=score,
                          nonzero_zero_mse=nonzero_zero/max(1,nonzero),nonzero_count=nonzero,
                          nonzero_exact=nonzero_correct/max(1,nonzero),rules_mse=rules_sq/max(1,count),
                          nonzero_rules_mse=rules_nz_sq/max(1,nonzero),
                          field_mse=(field_errors/len(valid)).tolist(),
                          field_rules_mse=(field_rules/len(valid)).tolist(),
                          field_nonzero=field_nonzero.tolist())
        history.append(report)
        print(report,flush=True)
        if score<best:
            best=score
            # Both pretraining arms reset the final decision head identically.
            with torch.random.fork_rng(devices=[]):
                torch.manual_seed(seed+314)
                scorer=DeckPolicy(len(vocab),**config).scorer.state_dict()
            weights={k:v.detach().cpu() for k,v in model.state_dict().items() if not k.startswith('scorer.')}
            weights.update({f'scorer.{k}':v for k,v in scorer.items()})
            torch.save(dict(template,model=weights),out)
    write(out.with_suffix('.json'),dict(history=history,corpus_sha256=digest(source)))
    return out


def train(arms, seed, epochs, batch, threads, pretrain_seed=None):
    torch.set_num_threads(threads)
    with gzip.open(OUT/'specialist.json.gz','rt',encoding='utf8') as f:
        payload=json.load(f)
    prepared=payload['prepared']
    for arm in arms:
        output=OUT/'neural'/arm/f'{seed}'
        if list(output.glob('*/metrics.json')):
            continue
        if arm in ('imitation','mechanism'):
            init=pretrain(arm,seed if pretrain_seed is None else pretrain_seed,batch)
        elif arm=='old-transfer':
            init=BASE
        else:
            init=None
        args=SimpleNamespace(output=output,seed=seed,epochs=epochs,patience=4,batch_size=batch,
                             device='cuda',auxiliary=arm if arm in ('placement','mulligan') else None)
        print('SFT',arm,seed,flush=True)
        train_one(payload['group'],args,prepared=prepared,
                  initial_checkpoint=init,architecture_checkpoint=None if init else BASE,learning_rate=.00012)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('arms',nargs='+',choices=('random','old-transfer','imitation','mechanism','placement','mulligan'))
    p.add_argument('--seed',type=int,default=1123)
    p.add_argument('--epochs',type=int,default=24)
    p.add_argument('--batch',type=int,default=72)
    p.add_argument('--threads',type=int,default=4)
    p.add_argument('--pretrain-seed',type=int)
    a=p.parse_args()
    train(a.arms,a.seed,a.epochs,a.batch,a.threads,a.pretrain_seed)
