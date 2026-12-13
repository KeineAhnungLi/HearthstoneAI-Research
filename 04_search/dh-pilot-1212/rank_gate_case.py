"""Post-hoc decomposition of a failed handoff. Never used to select weights."""
from rank_confirm import *
from hybrid_proof import token
def run():
    seed=12153009
    rec=read(CONF/'12153009_0.json')
    t=traces(seed,[(1,'mirror'),(2,'mirror')])
    new=next(rows for rows in t if rows[rec['step']]['player']=='learned')
    old=next(rows for rows in t if rows[rec['step']]['player']=='manual')
    idx=next(i for i,r in enumerate(new) if r['turn']==rec['turn'])
    firstrow=new[idx]
    assert firstrow['detail']['abstention']=='insufficient_advantage'
    opt=firstrow['detail']['comparison']['options']
    cases={'learned_actual':[x['selected'] for x in new if x['turn']==rec['turn']],
           'manual_actual':[x['selected'] for x in old if x['turn']==rec['turn']],
           'learned_proposed':opt[0]['labels']+['结束回合']}
    assert opt[1]['labels']==cases['manual_actual'][:-1]
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    out=ROOT/'gate_case.json'
    data=dict(seed=seed,idx=idx,lines=cases,futures=list(range(12171000,12171008)),runs=[])
    if out.exists():data=read(out)
    with sim.quiet_bridge(be.DOTNET) as b:
        s=b.send(dict(command='new',seed=seed,decks=[ds['dh'][0]]*2))
        for r in new[:idx]:s=force(b,s,r)
        root=digest(public(b,s));assert root==firstrow['key']==old[idx]['key']
        actor=owner(s);sid=b.send(dict(command='save'))['saveId']
        data.update(root=root,saveId=sid)
        for future in data['futures']:
            for name,labels in cases.items():
                if any(r['name']==name and r['future']==future for r in data['runs']):continue
                s=b.send(dict(command='ai_rollout_load',saveId=sid,futureSeed=future))
                assert root==digest(public(b,s))
                keys=[];seen=[]
                for label in labels:
                    v=public(b,s);seen.append(digest(v))
                    opts=[i for i in range(len(v['legal_actions'])) if token(v,i)==label]
                    assert len(opts)==1 and owner(s)==actor,(label,opts)
                    s=step(b,s,opts[0]);keys.append(opts[0])
                assert owner(s)!=actor
                assert all(x['keys']==seen for x in data['runs'] if x['name']==name)
                while not s['over']:
                    assert len(keys)<500
                    i=preference(b,s,ds,m,'dh')
                    s=step(b,s,i);keys.append(i)
                data['runs'].append(dict(name=name,future=future,keys=seen,indices=keys,score=POINTS[s['players'][actor]['result']]))
                write(out,data)
    data['points']={k:sum(x['score'] for x in data['runs'] if x['name']==k) for k in cases}
    print(data['points']);write(out,data)
if __name__=='__main__':run()
