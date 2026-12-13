"""Local post-hoc fork at first divergence. Reuse identical policies starting at T3."""
import argparse,json
from pathlib import Path
import hybrid_match as games
from hybrid_selective import Selective
from hybrid_proof import public,digest,token
from hybrid_build import BIN
from pilot_entry import load_pilot,HERE
from watfin_faces import rules
from run_pilot import read,write
from hybrid_fresh import lock
import turn_diagnostic as sim
root=games.OUT/'pair2'
folder=games.OUT/'coin_fork'
seed=12128206
futures=list(range(12128501,12128509))
def trajectory(mode):
    return [json.loads(x) for x in (root/f'{seed}_1_{mode}.jsonl').read_text('utf8').splitlines()]
def start(b,m):
    from play_burn_mage import deck_spec
    s=b.send(dict(command='new',seed=seed,decks=[deck_spec(m[k])[0] for k in ['dh','blood']]))
    a=trajectory('selective');h=trajectory('hybrid')
    for x,y in zip(a[:6],h[:6]):
        assert x['key']==y['key']==digest(public(b,s)) and x['action_key']==y['action_key']
        s=b.send(dict(command='act',revision=s['revision'],index=x['index']))
    key=digest(public(b,s))
    assert key==a[6]['key']==h[6]['key']
    assert a[6]['action_key']!=h[6]['action_key'] and s['turn']==4
    assert not [r for r in a[:6] if r['role']=='dh' and r['selected'].startswith('打出')]
    saved=b.send(dict(command='save'))
    meta=dict(saveId=saved['saveId'],seed=seed,seat=1,step=6,root=key,futures=futures,
        lines={name:[r['action_key'] for r in trajectory(arm) if r['turn']==4] for name,arm in [('coin','hybrid'),('sigil','selective')]})
    write(folder/'protocol.json',meta)
    return meta
class Reset:
    def __init__(self,b,meta):self.b=b;self.meta=meta
    def send(self,r):
        if r.get('command')!='new':return self.b.send(r)
        s=self.b.send(dict(command='ai_rollout_load',saveId=self.meta['saveId'],futureSeed=r['seed']))
        assert digest(public(self.b,s))==self.meta['root']
        return s
class Fork(Selective):
    def __init__(self,deck,role,mode,catalog):
        super().__init__(deck,role,'selective' if role=='dh' else 'proof',catalog)
        self.branch=mode;self.n=0
    def act(self,b,s,v,pref):
        if self.role!='dh' or s['turn']!=4:return super().act(b,s,v,pref)
        self.m.see(v)
        line=meta['lines'][self.branch]
        key=line[self.n];self.n+=1
        matches=[i for i,a in enumerate(v['legal_actions']) if a['key']==key]
        assert len(matches)==1
        i=matches[0]
        assert (v['legal_actions'][i]['kind']=='end_turn')==(self.n==len(line))
        return i,dict(reason='forced_root')
if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('shard',type=int)
    args=a.parse_args()
    folder.mkdir(exist_ok=True)
    lock()
    m,_,be=load_pilot();sim.DLL=BIN
    games.Strategy=Fork
    with sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        f=folder/'protocol.json'
        if args.shard==0:
            meta=read(f) if f.exists() else start(b,m)
        else:
            import time
            for _ in range(60):
                if f.exists():break
                time.sleep(.5)
            meta=read(f)
        rb=Reset(b,meta)
        for n,future in enumerate(futures):
            if n%2!=args.shard:continue
            for mode in ('coin','sigil'):
                if not (folder/f'{future}_1_{mode}.json').exists():games.play(rb,m,cat,future,1,mode,folder)
