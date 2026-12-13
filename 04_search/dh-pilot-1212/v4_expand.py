"""Separate, train-only close calls. Keep every split of the original run frozen."""
from pathlib import Path
from contextlib import contextmanager
from collections import Counter
import sys,traceback
import rank_data as rd
from rank_panel import Panel,dist
from v4_fair import OUT,BIN
from run_pilot import read,write,code_id
from pilot_entry import HERE,load_pilot
from hybrid_proof import public,match,digest

NEW=OUT/'train_only'
def close_pair(self):
    if not self.eligible:return None
    a=self.rows[0]
    limit=6 if self.mode else 3
    pool=[row for row in self.rows[1:] if a['score']-row['score']<=limit and dist(a,row)>.3]
    if not pool:return None
    # No outcomes are used to construct the pair. Prefer different tactical decisions.
    def priority(row):
        x,y=a['x'],row['x']
        clash=sum(abs(x[k]-y[k]) for k in ('face_damage','our_attack','their_attack','delayed','free_trade_risk'))
        return min(6,dist(a,row))+.8*min(3,clash)-.25*(a['score']-row['score'])
    return [a,max(pool,key=priority)]
def protocol():
    rd.lock();NEW.mkdir(parents=True,exist_ok=True)
    roots=[dict(seed=12180000+i,seat=1+i%2,other='dh' if (i//2)%2==0 else 'blood',split='new_train',
                min_turn=[2,2,3,4][(i//4)%4],futures=list(range(12181000+10*i,12181004+10*i))) for i in range(96)]
    settings=dict(inputs=code_id([BIN,HERE/'rank_data.py',HERE/'rank_panel.py',HERE/'v4_expand.py']),
        roots=roots,development_only=True,prefix='frozen v3',max_manual_gap=dict(tempo=3,closing=6))
    path=OUT/'train_protocol.json'
    if path.exists():assert read(path)==settings
    else:write(path,settings)
    return roots
def rerun(b,m,ds,r,which,future):
    from v4_fair import fair_public
    path=r['paths'][which];target=r['seat']-1
    s=b.send(dict(command='ai_rollout_load',saveId=r['saveId'],futureSeed=future))
    v=public(b,s);assert digest(v)==r['root']
    keys=[];aligned=0
    for a in path['actions']+[[path['end_key'],path['stop_key'],'END']]:
        if keys:v=public(b,s)
        i=match(v,a)
        if i is None and keys:
            projected=fair_public(b,s)
            i=match(projected,a)
            if i is not None:
                assert v['legal_actions']==projected['legal_actions']
                aligned+=1
        if i is None or rd.owner(s)!=target or s['turn']!=r['turn']:raise ValueError('Unmatched '+a[2])
        s=rd.step(b,s,i);keys.append(i)
    for _ in range(500):
        if s['over']:
            result=s['players'][target]['result']
            return dict(which=which,future=future,score={'WON':1,'LOST':0,'TIED':.5}[result],turn=s['turn'],indices=keys,aligned=aligned)
        i=rd.preference(b,s,ds,m,r['roles'][rd.owner(s)])
        keys.append(i);s=rd.step(b,s,i)
    raise ValueError('No terminal result')
def collect(b,m,cat,ds,src,f):
    if f.exists():return read(f)
    old=Panel.pair
    try:
        Panel.pair=close_pair
        r=rd.sample(b,ds,m,cat,src)
    finally:Panel.pair=old
    write(f,r)
    return r
def main():
    roots=protocol()
    if sys.argv[1]=='init':return
    mode=sys.argv[1]; assert mode in ('roots','labels','restore')
    if mode=='restore':
        roots=[read(p.with_suffix('.json')) for p in sorted(rd.SOURCE.glob('*.fault'))]
        assert len(roots)==12
    folder=(OUT/'recovered') if mode=='restore' else NEW
    folder.mkdir(exist_ok=True)
    m,_,be=load_pilot();rd.sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    err=0
    with rd.sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rd.rules(b)
        for src in roots[int(sys.argv[2])::int(sys.argv[3])]:
            f=folder/f"{src['seed']}.json"
            try:
                if mode=='restore':
                    r=read(f) if f.exists() else dict(src,runs=[])
                else:r=collect(b,m,cat,ds,src,f)
                if mode=='roots' or r['status']!='ready':
                    print(src['seed'],r['status'],flush=True);continue
                for future in r['futures']:
                    for which in (0,1):
                        if any(x['future']==future and x['which']==which for x in r['runs']):continue
                        r['runs'].append(rerun(b,m,ds,r,which,future));write(f,r)
                assert len(r['runs'])==8
                r['rates']=[sum(y['score'] for y in r['runs'] if y['which']==j)/4 for j in (0,1)]
                r['delta']=r['rates'][1]-r['rates'][0];r['status']='done';write(f,r)
                print(r['seed'],r['status'],r['split'],flush=True)
            except Exception as ex:
                err+=1;traceback.print_exc(limit=5);write(f.with_suffix('.fault'),dict(error=repr(ex)))
    if err:raise SystemExit(f'{err} invalid roots')
if __name__=='__main__':main()
