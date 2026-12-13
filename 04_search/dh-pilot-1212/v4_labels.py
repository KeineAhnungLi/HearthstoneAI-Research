"""Development additions. Retain all original receipts and the old split."""
import traceback,sys
import v4_expand as xp
from v4_fair import OUT
from rank_data import read,write,load_pilot,sim,rules,rollout,SOURCE
from run_pilot import code_id
from pilot_entry import HERE
from v4_view import PlanView
from hybrid_proof import public,digest,match

def bound_rollout(b,m,ds,r,which,future):
    from rank_data import owner,step,preference
    row=r['paths'][which]
    s=b.send(dict(command='ai_rollout_load',saveId=r['saveId'],futureSeed=future))
    v=public(b,s);assert digest(v)==r['root']
    reference=PlanView(b,s,v);indices=[];aligned=0
    for a in row['actions']+[[row['end_key'],row['stop_key'],'END']]:
        v=public(b,s)
        i=match(v,a)
        if i is None:
            projected=reference.view(b,s)
            assert projected['legal_actions']==v['legal_actions']
            i=match(projected,a);aligned+=1
        if i is None:raise ValueError('Unmatched '+a[2])
        assert owner(s)==r['seat']-1 and s['turn']==r['turn']
        indices.append(i);s=step(b,s,i)
    while not s['over']:
        assert len(indices)<500
        i=preference(b,s,ds,m,r['roles'][owner(s)])
        indices.append(i);s=step(b,s,i)
    score={'WON':1,'LOST':0,'TIED':.5}[s['players'][r['seat']-1]['result']]
    return dict(which=which,future=future,score=score,turn=s['turn'],indices=indices,aligned=aligned)
def run(mode,shard,count):
    is_restore=mode=='recover'
    if mode=='strict':
        src=OUT/'build/bin/Release/net10.0/Bridge.dll'
    else:
        from v4_fair import BIN as src
    archived=read(OUT/'train_protocol.json')
    assert archived['inputs']==code_id([OUT/'build/bin/Release/net10.0/Bridge.dll',HERE/'rank_data.py',HERE/'rank_panel.py',HERE/'v4_expand.py'])
    roots=sorted(SOURCE.glob('*.fault')) if is_restore else sorted(xp.NEW.glob('*.json'))
    assert len(roots)==(12 if is_restore else 96)
    folder=OUT/('recovered' if is_restore else 'labeled')
    folder.mkdir(exist_ok=True)
    sim.DLL=src;m,_,bridge=load_pilot()
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    with sim.quiet_bridge(bridge.DOTNET) as b:
        for file in roots[shard::count]:
            f=folder/(file.stem+'.json')
            r=read(f) if f.exists() else dict(read(file.with_suffix('.json')),runs=[])
            if r['status']!='ready':continue
            try:
                for j in range(len(r['runs']),8):
                    which,future=j%2,r['futures'][j//2]
                    out=rollout(b,ds,m,r,which,future) if mode=='strict' else bound_rollout(b,m,ds,r,which,future)
                    r['runs'].append(out);write(f,r)
                r['rates']=[sum(x['score'] for x in r['runs'] if x['which']==i)/4 for i in (0,1)]
                r.update(delta=r['rates'][1]-r['rates'][0],status='done')
                write(f,r)
                print(r['seed'],r['status'],flush=True)
            except Exception as e:
                write(f.with_suffix('.'+mode+'.fault'),dict(error=repr(e)))
                print(r['seed'],type(e).__name__,str(e)[:130],flush=True)
if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]))
