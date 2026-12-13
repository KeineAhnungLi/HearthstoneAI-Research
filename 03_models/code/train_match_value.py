"""Train a causal match-value model and a same-data single-position baseline."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from hashlib import blake2b
import json
from pathlib import Path

from ranked_replay_clean import observed_results
from replay_training import Observation
from train_general_policy import stable_fraction
from train_ranked_policies import LOCAL, read, write

BASE=LOCAL/'general-policy-1122/corpus.json'
INDEX=LOCAL/'match-value-1122/acquisition/ingested/standard-dataset-index.json'
HASH_SIZE=64
SIDE_FIELDS=('mana','maxMana','handCount','deck','secretCount','corpses','overloadPending','overloadLocked')


def frame(view, owner):
    raw=sorted(view['players'],key=lambda p:p['entity']!=owner)
    if len(raw)!=2 or raw[0]['entity']!=owner or any(not p['hero'] for p in raw):
        raise ValueError('Invalid perspective')
    data=[view['turn']/25,float(view['current']==owner)]
    hashes=[0.]*HASH_SIZE

    def cards(vec, prefix):
        for card in vec:
            if not card or not card.get('id'):
                continue
            key=prefix+card['id']
            h=int.from_bytes(blake2b(key.encode(),digest_size=4).digest(),'little')
            hashes[h%HASH_SIZE]+=0.35

    for i,p in enumerate(raw):
        board=[c for c in p['field'] if c]
        hero=p['hero']; weapon=p.get('weapon') or {}
        val=lambda c,k:c.get(k) or 0
        data.extend([val(hero,'health')/30,val(hero,'armor')/12,val(hero,'atk')/6,
                     val(weapon,'atk')/6,val(weapon,'durability')/4,
                     *[val(p,k)/12 for k in SIDE_FIELDS],len(board)/7,
                     sum(val(c,'atk') for c in board)/20,sum(val(c,'health') for c in board)/20,
                     *[sum(bool(c.get(k)) for c in board)/7 for k in
                       ('taunt','frozen','shield','dormant','exhausted','windfury','lifesteal')],
                     sum(val(c,'spellpower') for c in board)/5])
        cards([hero,p.get('power'),p.get('weapon')],f'{i}:fixed:')
        cards(board,f'{i}:board:')
        if i==0:
            hand=p.get('hand') or []
            cards(hand,'own:hand:')
            cost=[val(c,'cost') for c in hand]
            data.extend(sum((c==v or v==7 and c>=7) for c in cost)/10 for v in range(8))
    return data+hashes


def source_games(index=None):
    old=read(BASE)['games']
    split={g['match_key']:g['split'] for g in old}
    seen={}
    for g in old:
        seen.setdefault(g['match_key'],g)
    if index and index.exists():
        for g in read(index)['replays']:
            rid=g['replay_id']; f=LOCAL/'replay-batch'/rid/'summary.json'
            if not f.exists():
                continue
            src=read(f)['source']; key=src.get('matchKey')
            if not key or src.get('format')!='2' or src.get('gameType')!='7':
                continue
            v=stable_fraction(key)
            seen.setdefault(key,dict(replay_id=rid,class_name=g['class_name'],match_key=key,origin='fresh',
                                     split=split.get(key,'test' if v<.10 else 'validation' if v<.20 else 'train')))
    return list(seen.values())


def extract(g,out):
    path=out/'sequences'/f"{g['replay_id']}.json"
    if path.exists():
        return read(path)
    result=None
    try:
        a=read(LOCAL/'replays'/f"{g['replay_id']}.ssr.json")
        if a['source']['matchKey']!=g['match_key']:
            raise ValueError('Match identity changed')
        if any(r['op']=='reset_game' for r in a['events']):
            raise ValueError('Replay reset')
        _,records=observed_results(a)
        player=a['source']['decisionPlayerId']
        states={p:x['result'] for (epoch,p),x in records.items() if epoch==0}
        won=states.get(player)
        enemy=next((v for p,v in states.items() if p!=player),None)
        if (won,enemy) not in ((4,5),(4,8),(5,4),(8,4),(6,6)):
            raise ValueError('Missing complete result')
        obs=Observation(a,track_rules=False,capture_turn_starts=False)
        seq=[]; turns=set()
        for row in a['events']:
            obs.apply(row)
            if row['op']!='tag_change' or row['tag']!=19 or row['value']!=6 or row['entity']!=obs.game:
                continue
            if obs.current() not in obs.players or player not in obs.players:
                continue
            view=obs.view()
            if view['turn'] in turns or view['turn']<1 or any(not p['hero'] or p['hero']['health']<=0 for p in view['players']):
                continue
            seq.append(frame(view,obs.players[player]))
            turns.add(view['turn'])
        if len(seq)>=2:
            result={'match_key':g['match_key'],'replay_id':g['replay_id'],'class_name':g['class_name'],
                    'sequence':seq,'result':{4:1.,5:0.,8:0.,6:.5}[won]}
    except (ValueError,KeyError,FileNotFoundError):
        pass
    write(path,result)
    return result


def collect(out,index,workers):
    games=source_games(index)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        data=[]
        for i,(g,result) in enumerate(zip(games,pool.map(partial(extract,out=out),games,chunksize=6)),1):
            if result:
                data.append(dict(result,split=g['split'],origin=g.get('origin','existing')))
            if i%400==0 or i==len(games):
                print('scanned',i,'/',len(games),'complete_games',len(data),flush=True)
    return data


def models(width):
    import torch
    from torch import nn

    class Value(nn.Module):
        def __init__(self, history):
            super().__init__()
            self.history=history
            self.input=nn.Sequential(nn.Linear(width,48),nn.LayerNorm(48),nn.GELU())
            self.recurrent=nn.GRU(48,40,batch_first=True) if history else None
            self.head=nn.Sequential(nn.Linear(88 if history else 48,32),nn.GELU(),nn.Dropout(.12),nn.Linear(32,1))

        def forward(self, x):
            local=self.input(x)
            if self.recurrent is not None:
                history,_=self.recurrent(local)
                local=torch.cat([local,history],dim=-1)
            return self.head(local).squeeze(-1)
    return Value


def fit(data,out,epochs):
    import torch
    from torch.nn import functional as F
    from torch.nn.utils.rnn import pad_sequence
    torch.set_num_threads(5)
    train=[g for g in data if g['split']=='train']
    val=[g for g in data if g['split']=='validation']
    test=[g for g in data if g['split']=='test']
    sets=[{g['match_key'] for g in d} for d in (train,val,test)]
    assert all(sets) and sum(map(len,sets))==len(set.union(*sets))
    width=len(train[0]['sequence'][0])
    for g in data:
        g['tensor']=torch.tensor(g['sequence'])
    def batch(rows):
        x=pad_sequence([g['tensor'] for g in rows],batch_first=True)
        n=torch.tensor([len(g['tensor']) for g in rows])
        y=torch.tensor([g['result'] for g in rows])[:,None].expand(n.shape[0],x.shape[1])
        mask=torch.arange(x.shape[1])[None,:]<n[:,None]
        return x,y,mask,n
    def metrics(mod, part, prior):
        mod.eval(); sums=Counter(); probs=[]; labels=[]
        with torch.inference_mode():
            for i in range(0,len(part),64):
                x,y,mask,n=batch(part[i:i+64])
                score=mod(x).sigmoid()
                prob=score[mask]; label=y[mask]
                sums['n']+=len(label)
                sums['brier']+=float((prob-label).square().sum())
                sums['constant_brier']+=float((prior-label).square().sum())
                sums['match_brier']+=float((((score-y).square()*mask).sum(1)/n).sum())
                sums['match_const']+=float((((prior-y).square()*mask).sum(1)/n).sum())
                probs.append(prob);labels.append(label)
        P,Y=torch.cat(probs),torch.cat(labels)
        # Midranks handle ties without a quadratic pairwise matrix.
        sorted_p,idx=torch.sort(P)
        _,sizes=torch.unique_consecutive(sorted_p,return_counts=True)
        ends=sizes.cumsum(0); mids=(ends+(ends-sizes)+1)/2
        sorted_y=Y[idx]; keep=sorted_y!=.5
        if not bool(keep.all()):
            P=P[Y!=.5];Y=Y[Y!=.5];sorted_p,idx=torch.sort(P);sorted_y=Y[idx]
            _,sizes=torch.unique_consecutive(sorted_p,return_counts=True)
            ends=sizes.cumsum(0);mids=(ends+(ends-sizes)+1)/2
        p=int((sorted_y==1).sum());q=int((sorted_y==0).sum())
        auc=float((mids.repeat_interleave(sizes)[sorted_y==1].sum()-p*(p+1)/2)/(p*q)) if p and q else None
        return {'matches':len(part),'positions':sums['n'],'brier':sums['brier']/sums['n'],
                'constant_brier':sums['constant_brier']/sums['n'],'match_weighted_brier':sums['match_brier']/len(part),
                'constant_match_weighted_brier':sums['match_const']/len(part),'auc':auc}
    scores={}
    prior=sum(g['result'] for g in train)/len(train)
    Value=models(width)
    for history,name in ((False,'position'),(True,'whole_match_position')):
        torch.manual_seed(1122)
        mod=Value(history)
        opt=torch.optim.AdamW(mod.parameters(),lr=.0018,weight_decay=.018)
        best=float('inf')
        for epoch in range(1,epochs+1):
            mod.train()
            for idx in torch.randperm(len(train)).split(56):
                x,y,mask,n=batch([train[i] for i in idx.tolist()])
                opt.zero_grad()
                loss=((F.binary_cross_entropy_with_logits(mod(x),y,reduction='none')*mask).sum(1)/n).mean()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(mod.parameters(),2.)
                opt.step()
            check=metrics(mod,val,prior)
            print(name,epoch,round(check['match_weighted_brier'],5),flush=True)
            if check['match_weighted_brier']<best:
                best=check['match_weighted_brier'];best_epoch=epoch
                torch.save({'weights':mod.state_dict(),'width':width,'history':history,'schema':'causal-match-value-v1'},out/f'{name}.pt')
        ck=torch.load(out/f'{name}.pt',map_location='cpu',weights_only=True)
        mod.load_state_dict(ck['weights'])
        scores[name]={'best_epoch':best_epoch,'validation':metrics(mod,val,prior),'test':metrics(mod,test,prior)}
    write(out/'value-results.json',{'train_matches':len(train),'train_positions':sum(len(g['sequence']) for g in train),
           'new_matches':dict(Counter(g['split'] for g in data if g['origin']=='fresh')),
           'train_classes':dict(Counter(g['class_name'] for g in train)),'models':scores})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['cache','fit'])
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--index',type=Path)
    p.add_argument('--workers',type=int,default=8)
    p.add_argument('--epochs',type=int,default=6)
    a=p.parse_args()
    target=a.output.resolve()
    target.mkdir(parents=True,exist_ok=True)
    data=collect(target,a.index,a.workers)
    if a.mode=='fit':
        fit(data,target,a.epochs)
