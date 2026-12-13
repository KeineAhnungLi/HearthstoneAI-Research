"""Route only a complete recorded starting deck, never the current hand or remaining cards."""
from collections import Counter
from pathlib import Path
from functools import lru_cache
import json,sys,hashlib,argparse
ROOT=Path(__file__).resolve().parent
if not (ROOT/'deck_policy.py').exists():sys.path.insert(0,str(ROOT.parent/'model'))
from deck_policy import PolicyRunner

def read(p):return json.loads(p.read_bytes())
targets=read(ROOT/'targets.json')
def normalize(cards):
    if not isinstance(cards,(list,tuple)):raise ValueError('Expected starting deck list')
    d=Counter()
    for c in cards:
        if isinstance(c,str):cid,n=c,1
        elif isinstance(c,dict):cid,n=c.get('id') or c.get('cardId'),c.get('count',1)
        else:raise ValueError('Unknown entry format')
        if type(n)!=int or n<1 or not isinstance(cid,str)or not cid:raise ValueError('Expected visible card id and positive count')
        d[cid]+=n
    if sum(d.values())!=30 or max(d.values())>2:raise ValueError('Expected 30 known starting cards')
    return tuple(sorted(d.elements()))
index={normalize(t['cards']):t for t in targets}
assert len(index)==len(targets)
def identify(cards):
    return index.get(normalize(cards))
@lru_cache(maxsize=4)
def load_id(k):
    row,=[x for x in targets if x['id']==k]
    p=ROOT/'weights'/k/'best.pt'
    if hashlib.sha256(p.read_bytes()).hexdigest()!=read(p.with_name('metrics.json'))['checkpoint_sha256']:
        raise RuntimeError('Unexpected model digest')
    model=PolicyRunner(p)
    if normalize(model.deck['cards'])!=normalize(row['cards']):raise RuntimeError('Deck mismatch')
    return model

def choose(view):
    """Give it the same actor-only, legal-action projection used for baseline inference."""
    c=view['context']
    if any(e.get('owner')=='opponent' and e.get('zone') in ('hand','deck','secret','offer') for e in c['entities']):
        raise ValueError('Private opponent zone is not an input')
    t=identify(c['knownDeck'])
    if not t:raise LookupError('Unlisted starting deck. Keep the previous BC or collect data first.')
    result=load_id(t['id']).choose(view)
    return dict(result,variant=t['id'],exact_training_games=t['train'],same_recorder_group=t['personal'])
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--id');p.add_argument('--code');p.add_argument('--check',action='store_true')
    args=p.parse_args()
    if args.check:
        import torch
        torch.set_num_threads(1)
        for t in targets:
            key=t['id']
            assert identify(list(reversed(t['cards'])))==t and identify(load_id(key).deck['cards'])==t
        print('Restored',len(index),'checkpoints and verified all deck identities.')
    else:
        rows=[g for g in targets if (not args.id or g['id']==args.id)and(not args.code or g['code']==args.code.strip())]
        if not rows:raise SystemExit('No exact deck code or identifier found.')
        for t in rows:print(t['id'],t['name'],'direct',t['train'],ROOT/'weights'/t['id']/'best.pt')
