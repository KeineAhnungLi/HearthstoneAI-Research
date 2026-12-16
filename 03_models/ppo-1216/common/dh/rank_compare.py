"""Isolated comparison hook. Same v3 proposal search, post-beam leaf scores only."""
from collections import Counter
from time import perf_counter
from hybrid_policy import value, ranked_edges, estimate_pick
from hybrid_proof import live,panels,public,digest,move

def compare(b,s,v,preferred,void,mode,cap=None,panel=None):
    r=v['context'];actor=s['current'];fatigue=next(x.get('nextFatigue',1) for x in s['players'] if x['entity']==actor)
    width,depth,fanout=(6,8,6) if mode else (4,6,6)
    budget=cap if cap is not None else (212 if mode else 98)
    t0=perf_counter();calls=0;cuts=Counter();finished=[];aborted=False
    # Every leaf is a possible point to stop within the same turn. Never read
    # a post-handoff snapshot. No end-turn override on partial information.
    base,base_terms=value(r,r,mode,fatigue,void,None)
    pending=[(v,(),[],None,0.)]; first_scores={}
    def record(path,seq,rate,parts):
        row=dict(path=path,moves=seq,score=round(rate,5),terms=parts)
        finished.append(row)
        idx=path[0]
        if idx not in first_scores or first_scores[idx]['score']<row['score']:first_scores[idx]=row
    for level in range(depth):
        if not pending or aborted:break
        children=[]
        for parent,path,seq,washed,order_score in pending:
            ce,cp,cb=panels(parent['context'])
            edges=ranked_edges(parent,preferred if not path else None,mode)
            if level>0 and len(edges)>fanout:cuts['fanout']+=len(edges)-fanout;edges=edges[:fanout]
            for _,i,cid,sel in edges:
                if calls>=budget:aborted=True;break
                a=parent['legal_actions'][i]
                # Score uncertain reveal actions without using their hidden choices.
                if cid in ('EDR_820a','JAIL_EVENT_100','EDR_840') and a['kind']=='play':
                    est=estimate_pick(parent['context'],r,mode,fatigue,void,washed,cid)
                    if est:record(path+(i,),seq+[move(parent,i)],*est)
                    else:cuts['unpriced_offer']+=1
                    continue
                if cid in ('CORE_YOP_001','EDR_856','JAIL_719','BE_013') and a['kind']=='play':
                    cuts['private_or_random']+=1;continue
                if a['kind']=='choose' and cid=='BE_013t1' and live(cb['opponent']):
                    cuts['missile_boundary']+=1;continue
                calls+=1;pp=path+(i,)
                pr=b.send(dict(command='plan_preview',revision=s['revision'],path=pp,randomChoices=[]))
                if pr['status']!='progress':
                    cuts[pr.get('reason',pr['status'])]+=1;continue
                rr=pr['state']
                if rr['turn']!=r['turn'] or rr['current']!=actor:
                    cuts['boundary']+=1;continue
                try:nxt=public(b,rr)
                except ValueError:
                    cuts['projection']+=1;continue
                nc=nxt['context']
                if not nxt['legal_actions'] or nc['activeSide']!='self':continue
                new_wash=washed
                if a['kind']=='choose' and sel.get('zone')=='hand' and panels(nc)[1]['self']['deck']==cp['self']['deck']+1:
                    new_wash=(sel['id'],max(0,sel['cost']-1))
                line=seq+[move(parent,i)]
                score,terms=value(nc,r,mode,fatigue,void,new_wash)
                # Equal final positions: avoid healing a damaged opponent with a
                # preventable Lifesteal trade. Prefer realizing a free attack early.
                gain=order_score
                if a['kind']=='attack' and ce[a['target']]['zone']=='hero':
                    gain+=.001/(1+level)
                if nc['phase']=='action':
                    if any(act['kind']=='end_turn' for act in nxt['legal_actions']):record(pp,line,score+gain,terms)
                    if panel is not None and finished and finished[-1]['path']==pp:
                        panel.leaf(nxt,finished[-1],score,fatigue)
                    bonus=0
                else:
                    # A pending choice is never evaluated as an ending.
                    bonus=9 if mode else 2
                    if cid=='BE_566' and cp['self']['deck']==0:bonus+=9
                if any(act['kind']!='end_turn' for act in nxt['legal_actions']):
                    if mode:
                        # Do not apply the terminal death cliff to a *partial*
                        # sequence. Give heal/target and fatigue prevention time
                        # to resolve. This affects the queue only, not scoring.
                        margin=terms['survival_margin']
                        if margin<=0:bonus+=45+2*abs(margin)
                        if nc['phase']=='choice' and cid=='BE_013t3':bonus+=15
                        if nc['phase']=='choice' and cid=='BE_014':bonus+=7
                    children.append((score+bonus+gain,nxt,pp,line,new_wash,gain))
            if aborted:break
        # Prune by public state only. Preserve multiple first moves even if
        # several board placements or attack orders lead to the same features.
        children.sort(key=lambda k:-k[0])
        pending=[]; seen=set();used=Counter()
        for rate,nxt,pp,line,washed,gain in children:
            c=nxt['context']
            k=digest([c['players'],c['entities'],c['offers'],c['phase'],washed,
                [x['card'] for x in c['history'] if x['turn']==c['turn'] and x['kind']=='play']])
            if k in seen:continue
            if used[pp[0]]>=max(2,width//2) and len(first_scores)>=width:continue
            used[pp[0]]+=1;seen.add(k)
            pending.append((nxt,pp,line,washed,gain))
            if len(pending)==width:break
    if panel is not None and not aborted:
        panel.process(finished)
        first_scores.clear()
        for row in finished:
            idx=row['path'][0]
            if idx not in first_scores or first_scores[idx]['score']<row['score']:first_scores[idx]=row
    best=max(finished,key=lambda x:(x['score'],x['path'][0]==preferred,-len(x['moves'])),default=None)
    init=v['legal_actions'][preferred];unpriced=init['kind']!='end_turn' and preferred not in first_scores
    # Don't substitute a merely available route for an unevaluated policy line.
    # Equivalent minion placements may share the first evaluated action.
    if unpriced:
        def equiv(a):return tuple(a.get(k) for k in ('kind','source','target','branch','selected'))
        unpriced=not any(equiv(v['legal_actions'][i])==equiv(init) for i in first_scores)
    accept=bool(not aborted and best and best['score']>base+.02 and not unpriced)
    if best and mode and best['terms'].get('survival_margin',0)<=0:accept=False
    if aborted:cuts['budget']+=1
    if unpriced:cuts['unscored_policy']+=1
    ranked=sorted(first_scores.values(),key=lambda row:-row['score'])
    report=dict(stage='closing' if mode else 'tempo',calls=calls,cuts=dict(cuts),accepted=accept,
                base=round(base,4),base_terms=base_terms,options=[dict(labels=[m[2] for m in x['moves']],score=x['score'],terms=x['terms']) for x in ranked[:5]],
                ms=round(1000*(perf_counter()-t0),1))
    return (best['moves'] if accept else []),report
