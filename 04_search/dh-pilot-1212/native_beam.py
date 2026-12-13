"""Bounded dry-run in live r302 simulator, separate from pre-registered results.
Until ranking is validated, return a suggestion only. Never change a player's action.
"""
from time import perf_counter
from turn_diagnostic import load_pilot, quiet_bridge, check, restore, RUN, OUT, score, digest, public, describe, visible, panels
from summarize import read,save
from budget_replay import WIDTH

def plan(b,root_state,root,*,width=WIDTH,extra=64,depth=6):
    root_score,_=score(root['context'])
    limit=len(root['legal_actions'])+extra
    before=digest(b.send({'command':'ai_state'}));t=perf_counter()
    pending=[(root,[],[])]
    ended=[];steps=0;issues=[];pruned=0
    def rank(r):return -r['delta'],len(r['labels']),tuple(r['labels'])
    while pending and steps<limit:
        candidates=[]
        for par,path,labels in pending:
            if len(path)>=depth:
                issues.append('depth');continue
            for i,act in enumerate(par['legal_actions']):
                if steps>=limit:issues.append('budget');break
                steps+=1
                p=path+[i];names=labels+[describe(par,act)]
                response=b.send(dict(command='ai_turn_preview',revision=root_state['revision'],path=p,randomChoices=[]))
                status=response['status']
                if status=='ended':
                    ctx=par['context']
                    if any('end of your turn' in (m.get('text') or '').lower() and not m.get('silenced') for m in panels(ctx)[2]['self']):
                        issues.append('end_effect');continue
                    ended.append(dict(delta=score(ctx)[0]-root_score,path=p,labels=names,visible=visible(ctx)))
                elif status=='progress':
                    st=response['state']
                    if st['current']!=root_state['current'] or st['turn']!=root_state['turn'] or st.get('choice'):
                        issues.append('pending_or_crossed_turn');continue
                    nxt=public(b,st)
                    if nxt['context']['phase']!='action' or not nxt['legal_actions']:
                        issues.append('no_next');continue
                    candidates.append(dict(input=nxt,path=p,labels=names,delta=score(nxt['context'])[0]-root_score))
                elif status in ('win','self_loss','tie'):
                    ended.append(dict(delta={'win':1000000,'self_loss':-1000000,'tie':0}[status],path=p,labels=names))
                else:issues.append(response.get('reason') or status)
        pruned+=max(0,len(candidates)-width)
        pending=[(r['input'],r['path'],r['labels']) for r in sorted(candidates,key=rank)[:width]]
    if pending:issues.append('budget')
    elapsed=round((perf_counter()-t)*1000,1)
    assert before==digest(b.send({'command':'ai_state'}))
    return dict(steps=steps,pruned=pruned,width=width,limit=limit,elapsed_ms=elapsed,
                unresolved=issues,root_unchanged=True,recommendation=None if issues or not ended else min(ended,key=rank))
def main():
    models,_,backend=load_pilot()
    experiments=[]
    for q in ('Q03','Q06'):
        d=RUN/q
        with quiet_bridge(backend.DOTNET) as b:
            state,obs=restore(b,models,d,read(d/'A.json'))
            suggestion=plan(b,state,obs)
        suggestion['case']=q
        experiments.append(suggestion)
        print(q,suggestion['steps'],suggestion['elapsed_ms'],suggestion['recommendation'])
    # Compare after both decisions. No lookups into complete trees during planning.
    replayed=read(OUT/'budget_replay.json')['cases']
    for v,r in zip(experiments,replayed):
        check(v['case']==r['case'] and v['steps']==r['count'] and v['recommendation']['path']==r['selected']['path'],'archived mismatch')
        v['gap_from_full']=r['best_full']-v['recommendation']['delta']
    save(OUT/'native_beam.json',dict(post_hoc=True,armed=False,results=experiments))
if __name__=='__main__':main()
