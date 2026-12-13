"""Find the first unverified field. Never alter observed actions."""
from rank_data import *
from v4_fair import BIN,OUT,fair_public
from rank_inspect import compare
m,_,be=load_pilot();sim.DLL=BIN
def at(v,k):
    for i in k.strip('/').split('/'):
        v=v[int(i)] if isinstance(v,list) else v.get(i)
    return v
with sim.quiet_bridge(be.DOTNET) as b:
    for f in (OUT/'labeled').glob('*.fair.fault'):
        r=read(OUT/'train_only'/(f.name[:8]+'.json'))
        g=f.with_name(f.name[:8]+'.json')
        ix=len(read(g)['runs']) if g.exists() else 0
        if ix==8:continue
        path=r['paths'][ix%2]
        def load():return b.send(dict(command='ai_rollout_load',saveId=r['saveId'],futureSeed=r['futures'][ix//2]))
        s=load();acts=[]
        print(r['seed'],[a[2] for a in path['actions']])
        for a in path['actions']+[[path['end_key'],path['stop_key'],'END']]:
            v=public(b,s);i=match(v,a)
            if i is None:
                other=fair_public(b,s);i=match(other,a)
                if i is None:
                    rt=load();pre=b.send(dict(command='plan_preview',revision=rt['revision'],path=acts,randomChoices=[]))
                    p=public(b,pre['state']);assert digest(p)==a[0]
                    print('before',a[2], 'prefix',acts)
                    for d in compare(other,p)[:5]:print(d,str(at(v,d))[:60],str(at(other,d))[:60],str(at(p,d))[:60])
                    break
            acts.append(i);s=step(b,s,i)
