"""Post-hoc paired interventions for actual new-vs-old divergences.
Evaluate 4 scorers on the common decision, then force only the two recorded
turn suffixes on fresh streams. Do not touch the weights or arena results.
"""
from v5_arena import *
from v5_fit import context,local_weights,oldmodel
from rank_panel import brief
from v4_policy import Choices
from rank_compare import compare
from rank_confirm import force
from closing_value import PublicTracker
from rank_fit import make_scorer
FORK=D/'forks'
def candidates(b,s,v,p,void,mode,scores):
    memo=ProbeMemo(b)
    memo.prefix=digest(v);memo.rev=s['revision']
    results={}
    for name,scorer in scores.items():
        if isinstance(scorer,Conditional):scorer.bind(v)
        panel=Choices(v,mode,scorer)
        choices,report=compare(memo,s,v,p,void,mode,panel=panel)
        seq,a=panel.choose(p,choices,report,Gate())
        results[name]=dict(kind=a['kind'],advantage=a.get('advantage'),cutoff=a.get('threshold'),
                         action_keys=[r[1] for r in seq] or [v['legal_actions'][p]['key']],
                         labels=[r[2] for r in seq] or [token(v,p)],top=a.get('top'),score=a.get('top_score'))
    return results

def contrast(b,m,ds,scores,game,other,diff,offset):
    seed=game['seed']
    a=game['trace'];h=other['trace']
    actor=a[diff]['actor_seat']-1;turn=a[diff]['turn']
    before={tr[diff]['player']:tr for tr in [a,h]}
    assert set(before)=={'new','old'}
    def decision(row):
        return row['detail'].get('comparison',{}).get('v4',{})
    steps=[j for j in range(diff+1) if a[j]['turn']==turn and decision(a[j]) and decision(h[j])]
    changed=[j for j in steps if (decision(a[j]).get('planned'),decision(a[j])['kind'])!=(decision(h[j]).get('planned'),decision(h[j])['kind'])]
    idx=changed[-1] if changed else steps[-1] if steps else None
    out=dict(seed=seed,turn=turn,actor_seat=actor+1,diff=diff,plan_step=idx,mirror=game['score']+other['score'])
    s=b.send(dict(command='new',seed=seed,decks=[ds['dh'][0]]*2))
    tracker=PublicTracker(ds['dh'][0]['cards'])
    for j in range(diff+1):
        v=public(b,s)
        if owner(s)==actor:tracker.see(v)
        if j==idx:
            mode=a[j]['detail']['comparison']['stage']=='closing'
            p=preference(b,s,ds,m,'dh')
            assert token(v,p)==a[j]['model']==h[j]['model'] and digest(v)==a[j]['key']==h[j]['key']
            scores4=candidates(b,s,v,p,tracker.void(v),mode,scores)
            g=context(brief(v['context']),mode)
            out.update(context=g,stage='closing' if mode else 'tempo',start=brief(v['context']),
                       shadow=scores4,local_weights=local_weights(read(WEIGHT),g))
            out['reproduced']=all((scores4[model]['kind']==decision(tr[j])['kind'] and
                 scores4[model]['labels']==decision(tr[j]).get('planned',[tr[j]['model']])) for model,tr in before.items())
            out['context_changed']=scores4['new']['action_keys']!=scores4['refit']['action_keys']
        if j==diff:break
        if owner(s)==actor:tracker.acted(v,a[j]['index'])
        s=force(b,s,a[j])
    assert digest(public(b,s))==a[diff]['key']==h[diff]['key']
    paths={model:[r for r in tr[diff:] if r['turn']==turn] for model,tr in before.items()}
    out.update(root=a[diff]['key'],saveId=b.send(dict(command='save'))['saveId'],
               moves={k:[r['selected'] for r in seq] for k,seq in paths.items()},runs=[])
    for future in range(12220000+offset*10,12220008+offset*10):
        result={'future':future}
        for name,rows in paths.items():
            s=b.send(dict(command='ai_rollout_load',saveId=out['saveId'],futureSeed=future))
            assert digest(public(b,s))==out['root']
            try:
                for r in rows:s=force(b,s,r)
            except ValueError as e:
                return dict(out,status='unmatched',reason=str(e),arm=name)
            assert s['over'] or (s['turn']!=turn and owner(s)!=actor)
            indices=[]
            while not s['over']:
                assert len(indices)<500
                i=preference(b,s,ds,m,'dh');s=step(b,s,i);indices.append(i)
            result[name]=dict(score={'WON':1,'TIED':.5,'LOST':0}[s['players'][actor]['result']],follow=indices)
        out['runs'].append(result)
    return dict(out,status='done',points={name:sum(r[name]['score'] for r in out['runs']) for name in paths})

def run():
    FORK.mkdir(exist_ok=True)
    seeds=read(D/'protocol.json')['seeds'];jobs=[]
    for n,seed in enumerate(seeds):
        paths=[game_path(seed,'new','old',j) for j in [1,2]]
        if not all(f.exists() for f in paths):continue
        g,h=map(read,paths)
        diff=next((j for j,(a,c) in enumerate(zip(g['trace'],h['trace'])) if a['action_key']!=c['action_key']),None)
        if diff is not None and not (FORK/f'{seed}.json').exists():jobs.append((n,seed,diff))
    # Stable by seed; workers may see different ongoing arena progress.
    jobs=[x for x in jobs if x[0]%int(sys.argv[2])==int(sys.argv[1])]
    if not jobs:return
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={'dh':deck_spec(m['dh'])}
    scores={'manual':None,'old':load_scorer(),'refit':Conditional(read(CONTROL)),'new':Conditional(read(WEIGHT))}
    with sim.quiet_bridge(be.DOTNET) as b:
        for offset,seed,diff in jobs:
            try:
                g,h=[read(game_path(seed,'new','old',j)) for j in (1,2)]
                r=contrast(b,m,ds,scores,g,h,diff,offset)
                write(FORK/f'{seed}.json',r)
                print(seed,r['status'],r.get('reproduced'),r.get('context_changed'),r.get('points'),flush=True)
            except Exception as e:
                traceback.print_exc(limit=6);write(FORK/f'{seed}.fault',dict(error=repr(e)))
if __name__=='__main__':run()
