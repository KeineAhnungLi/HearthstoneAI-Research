"""Run a paired DH integration check. Same frozen leaf scorer and decks in both seats."""
from v4_policy import Gate,RoutePolicy,load_scorer
from v4_fair import OUT,BIN
from rank_data import load_pilot,sim,public,preference,digest,step,owner,rules,write,read,code_id
from rank_panel import capture
from hybrid_proof import token
from hybrid_selective import Selective
from pilot_entry import HERE
import sys
def play(b,m,ds,catalog,score,seed,seat):
    order=['v3','v3'];order[seat-1]='v4'
    agents=[RoutePolicy(ds['dh'][0]['cards'],catalog,score) if side=='v4' else
        Selective(ds['dh'][0]['cards'],'dh','selective',catalog) for side in order]
    s=b.send(dict(command='new',seed=seed,decks=[ds['dh'][0]]*2))
    trace=[]
    while not s['over']:
        assert len(trace)<500
        a=owner(s);obj=agents[a];v=public(b,s)
        p=preference(b,s,ds,m,'dh')
        if order[a]=='v4':i,info=obj.act(b,s,v,p)
        else:
            with capture(score):i,info=obj.act(b,s,v,p)
        assert 0<=i<len(v['legal_actions'])
        obj.record(v,i)
        trace.append(dict(key=digest(v),turn=s['turn'],actor=order[a],selected=token(v,i),index=i,
                          model=token(v,p),action_key=v['legal_actions'][i]['key'],detail=info))
        s=step(b,s,i)
    return dict(seed=seed,seat=seat,root=trace[0]['key'],steps=trace,result=s['players'][seat-1]['result'])
if __name__=='__main__':
    seed=int(sys.argv[1]);assert seed>=12192000
    d=OUT/'smoke';d.mkdir(parents=True,exist_ok=True)
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    score=load_scorer();root=None
    with sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        for seat in [1,2]:
            f=d/f'{seed}_{seat}.json'
            if not f.exists():write(f,play(b,m,ds,cat,score,seed,seat))
            r=read(f)
            if root is not None:assert root==r['root']
            root=r['root']
            print(seed,seat,r['result'],len(r['steps']),flush=True)
