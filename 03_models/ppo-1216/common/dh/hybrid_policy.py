"""Frozen policy + tactical proofs + visible end-of-turn ranking. Local research only."""
from collections import Counter
from copy import deepcopy
from math import inf
from functools import lru_cache
from time import perf_counter
from hybrid_proof import Proof,public,panels,live,digest,move,match,token,unique,life,worth
from closing_value import PublicTracker,late,closing
from early_value_v2 import early_value,expected_seed_value
from watfin_faces import judge,face

def value(c,r,closing_mode,fatigue,void,washed):
    if closing_mode:return closing(c,r,fatigue,void,washed)
    return early_value(c,r)

def estimate_pick(ctx,root,mode,fatigue,void,washed,cid):
    # Expected visible tempo until the next real choice. No access to the real pool.
    if cid not in ('JAIL_EVENT_100','EDR_820a','EDR_840'):return None
    e,p,b=panels(ctx)
    if not p['self']['mana']:return None
    c=deepcopy(ctx)
    ec,pc,bc=panels(c);u=pc['self']
    base='EDR_820' if cid=='EDR_820a' else cid
    src=next((ec[k] for k in u['hand'] if ec[k]['id']==base and ec[k]['cost']<=u['mana']),None)
    if not src:return None
    u['hand'].remove(src['ref']);u['handCount']-=1;u['mana']-=src['cost']
    free=max(0,7-len(u['field']))
    if not free:return None
    if cid in ('EDR_820a','EDR_840'):
        if mode:return None
        if cid=='EDR_840':
            if not u['deck']:return None
            u['handCount']+=1;u['deck']-=1
        rate,parts=early_value(c,root)
        gain=min(1 if cid=='EDR_840' else 2,free)*expected_seed_value()
        return rate+gain,dict(parts,seed_expectation=gain)
    if mode:return None
    # The offer is observable only after playing. Do not assume a guaranteed hit.
    src.update(zone='field',exhausted=True,position=0)
    u['field'].insert(0,src['ref']);u['handCount']+=1
    lo=early_value(c,root)[0]
    src['atk']+=1;src['health']+=1
    hi=early_value(c,root)[0]
    return .8*hi+.2*lo,dict(hit_value=hi,miss_value=lo,hit_prior=.8)

def ranked_edges(v,prefer,mode):
    e,p,b=panels(v['context']);ret=[];seen=set()
    for i,a in unique(v):
        if a['kind']=='end_turn':continue
        x=e.get(a['source'],{});target=e.get(a['target'],{})
        sel=e.get((a['selected'] or [None])[0],{})
        cid=a.get('branch') or x.get('id') or sel.get('id')
        # Avoid spending the entire width on equivalent copies and placements.
        k=(a['kind'],cid,x.get('cost'),a['target'],x.get('position') if a['kind']=='attack' or cid in ('JAIL_892','CORE_BT_491') else None,sel.get('cost'),sel.get('health'),sel.get('atk'))
        if k in seen:continue
        seen.add(k)
        w=5 if i==prefer else 0
        if a['kind']=='play':
            w+=dict(EDR_820b=12,BE_014=11,BE_566=7,BE_771=9,CORE_SCH_713=7,
                   TLC_902=12,TLC_630t=9,FIR_902=6,JAIL_EVENT_100=8,EDR_820a=7).get(cid,1)
        if a['kind']=='choose':
            w+=dict(BE_013t3=14,BE_013t4=8,BE_013t2=6,BE_013t1=3).get(cid,0)
            if sel.get('zone')=='field':w+=5*int((sel['health'] or 0)<=5)+(sel['atk'] or 0)
        if a['kind']=='attack':w+=7 if target.get('zone')=='hero' else 4
        if a['kind']=='hero_power':w+=4
        ret.append((-w,i,cid,sel))
    return sorted(ret,key=lambda x:(x[0],x[1]))

def compare(b,s,v,preferred,void,mode,cap=None):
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

class Strategy:
    def __init__(self,deck,role,mode='hybrid',catalog=None):
        self.m=PublicTracker(deck);self.role=role;self.mode=mode;self.catalog=catalog
        self.reset()
    def reset(self):
        self.turn=None;self.proven={};self.seq=[];self.nprove=0;self.planned=False;self.last_offer=False
    def act(self,b,s,v,preferred):
        self.m.see(v)
        if self.turn!=s['turn']:
            self.reset();self.turn=s['turn']
        if self.mode=='base' or v['context']['phase']=='mulligan' or v['context']['activeSide']!='self':return preferred,dict(reason='model')
        if self.proven:
            confirm=self.proven.get(digest(v))
            if confirm:
                i=match(v,confirm)
                if i is not None:return i,dict(reason='proof_next')
            self.proven.clear()
            self.nprove=0
        if self.seq:
            i=match(v,self.seq[0])
            if i is not None:
                self.seq.pop(0)
                return i,dict(reason='plan_next')
            self.seq=[];self.planned=False
        if self.last_offer:
            self.last_offer=False
            if s.get('choice') and self.catalog:
                cand=[face(c,'visibleRaces') for c in s['choice']['cards']]
                pred=judge(cand,self.catalog) if len(cand)==3 else None
                if pred is not None:
                    j=pred[0]
                    ref=v['context']['offers'][j]
                    hit=[i for i,a in enumerate(v['legal_actions']) if a['selected']==[ref]]
                    if len(hit)==1:return hit[0],dict(reason='visible_frog',explanation=pred[1])
        info=dict(reason='model')
        if self.nprove<2 and worth(v):
            pr=Proof(b,s,32);plan=pr.prove(v);self.nprove+=1
            info.update(probes=pr.calls,stops=dict(pr.cuts))
            if plan:
                i=match(v,plan[digest(v)])
                if i is not None:
                    self.proven=plan
                    return i,dict(info,reason='proof',route=[x[2] for x in plan.values()])
        if self.mode=='hybrid' and self.role=='dh' and not self.planned and v['context']['phase']=='action':
            ctx=v['context'];e,p,bd=panels(ctx)
            fatigue=next(x.get('nextFatigue',1) for x in s['players'] if x['entity']==s['current'])
            mode=late(ctx,fatigue)
            if (mode or 2<=(s['turn']+1)//2<=4) and len(v['legal_actions'])>1:
                self.planned=True
                seq,report=compare(b,s,v,preferred,self.m.void(v),mode)
                info['comparison']=report
                if seq:
                    i=match(v,seq[0])
                    if i is not None:
                        self.seq=seq[1:]
                        return i,dict(info,reason=report['stage'])
        return preferred,info
    def record(self,v,i):
        self.m.acted(v,i)
        a=v['legal_actions'][i]
        self.last_offer=(self.mode=='hybrid' and a['kind']=='play' and panels(v['context'])[0].get(a['source'],{}).get('id')=='JAIL_EVENT_100')
