"""Revisit exactly the nine measured intervention rejections. No tuning or training."""
import csv,sys,traceback
from rank_confirm import traces,force
from rank_data import ROOT,step,preference,sim,owner,load_pilot,read,write,rules
from hybrid_proof import token,digest,public,match
from v4_policy import Gate,RoutePolicy,load_scorer
from v4_fair import OUT,BIN
TARGET=OUT/'gate_cases'
def ids():
    with (ROOT/'pairs.csv').open(encoding='utf-8-sig') as fh:
        return [(int(r['seed']),int(r['first_step'])) for r in csv.DictReader(fh) if r['threshold_rejection']=='True']
def act_record(s,v,i,detail):
    return dict(key=digest(v),index=i,actor_seat=owner(s)+1,action_key=v['legal_actions'][i]['key'],
        selected=token(v,i),reason=detail['reason'],aligned=detail.get('fair_projection',False),
        end=detail.get('handoff'),decision=detail.get('comparison',{}).get('v4'))
def evaluate(b,m,ds,cat,scorer,seed,diff,case,gate=Gate()):
    tr=next(t for t in traces(seed,[(1,'mirror'),(2,'mirror')]) if t[diff]['player']=='learned')
    key=next(r for r in tr[:diff+1] if r['turn']==tr[diff]['turn'] and r['detail'].get('abstention')=='insufficient_advantage')
    idx=key['step'];t=key['turn'];actor=key['actor_seat']-1
    obj=RoutePolicy(ds['dh'][0]['cards'],cat,scorer,gate)
    s=b.send(dict(command='new',seed=seed,decks=[ds['dh'][0]]*2))
    for r in tr[:idx]:
        if owner(s)==actor:
            v=public(b,s);obj.m.see(v);obj.record(v,r['index'])
        s=force(b,s,r)
    root=public(b,s);assert digest(root)==key['key']
    old=key['detail']['comparison']
    out=dict(seed=seed,actor=actor+1,turn=t,idx=idx,root=key['key'],saveId=b.send(dict(command='save'))['saveId'],
             old_threshold=old['threshold'],old_gap=old['advantage'],arms={},
             before=[x for x in tr[idx:] if x['turn']==t],after=[],runs=[])
    for j in range(60):
        if s['over'] or owner(s)!=actor or s['turn']!=t:break
        v=public(b,s);p=preference(b,s,ds,m,'dh');seen=[]
        i,detail=obj.act(b,s,v,p,seen=seen)
        if j==0:
            assert token(v,p)==key['model'] and seen
            panel,choices,pref=seen[0];report=detail['comparison']
            for arm,gate in [('old',Gate(1.,3.,False,False)),('lower',Gate(keep=False)),
                             ('keep',Gate(1.,3.,True)),('both',Gate())]:
                seq,choice=panel.choose(pref,choices,dict(report,accepted=bool(choices)),gate)
                out['arms'][arm]=choice
            z=out['arms']['old']
            assert z['kind']=='keep_first' and abs(z['advantage']-old['advantage'])<.0011
            assert z['threshold']==old['threshold']
        out['after'].append(act_record(s,v,i,detail));obj.record(v,i);s=step(b,s,i)
    assert s['over'] or owner(s)!=actor or s['turn']!=t
    out['before']=[{k:r[k] for k in ('key','action_key','actor_seat','index','selected','step')} for r in out['before']]
    for j,r in enumerate(out['after']):r['step']=idx+j
    out['equal']=([r['action_key'] for r in out['before']]==[r['action_key'] for r in out['after']])
    for future in range(12191000+10*case,12191004+10*case):
        scores=dict(future=future)
        for arm in ('before','after'):
            s=b.send(dict(command='ai_rollout_load',saveId=out['saveId'],futureSeed=future))
            assert digest(public(b,s))==out['root']
            try:
                for r in out[arm]:s=force(b,s,r)
            except ValueError as e:return dict(out,status='unmatched',note=str(e))
            assert s['over'] or owner(s)!=actor or s['turn']!=t
            follow=[]
            while not s['over']:
                assert len(follow)<500
                i=preference(b,s,ds,m,'dh');s=step(b,s,i);follow.append(i)
            scores[arm]=dict(score={'WON':1,'LOST':0,'TIED':.5}[s['players'][actor]['result']],indices=follow)
        out['runs'].append(scores)
    out['points']={k:sum(x[k]['score'] for x in out['runs']) for k in ('before','after')}
    return dict(out,status='done')
def run():
    keep_only=sys.argv[3:]==['keep']
    folder=OUT/'gate_keep' if keep_only else TARGET
    folder.mkdir(exist_ok=True,parents=True)
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m};scorer=load_scorer()
    with sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        for n,(k,j) in enumerate(ids()):
            if n%int(sys.argv[2])!=int(sys.argv[1]):continue
            path=folder/f'{k}.json'
            if path.exists():continue
            if keep_only and read(TARGET/path.name)['arms']['both']['kind']=='keep_route':continue
            try:
                r=evaluate(b,m,ds,cat,scorer,k,j,n,Gate(1.,3.) if keep_only else Gate());write(path,r)
                print(k,r['arms']['both']['kind'],r['status'],r.get('points'),flush=True)
            except Exception as e:
                traceback.print_exc(limit=6);write(path.with_suffix('.fault'),dict(error=repr(e)))
if __name__=='__main__':run()
