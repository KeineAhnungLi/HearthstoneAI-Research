"""Visible-only early mana plan with revalidation and unchanged search-v2 fallback."""
import improved as policy
from frontier import COIN,INN,AURA,TREE,SEAL,FREEZE,EBB,DRAW,WAVE,plans
import finish,treant

def describe(view,i):
    if view['legal_actions'][i]['kind']=='mulligan':
        return '换走 '+'、'.join(policy.selected(policy.ent(view),view['legal_actions'][i])) if view['legal_actions'][i]['selected'] else '全留'
    return policy.describe(view,i)

def opening(v):
    e,me,op,*_=policy.panel(v)
    hand=[e[k]['id'] for k in me['hand']]
    stay={SEAL,TREE,AURA,WAVE}
    if SEAL in hand or AURA in hand:stay.add(INN)
    if SEAL in hand and (AURA in hand or COIN in hand):stay.add(FREEZE)
    # Keep one of each engine piece. Mulligan actions enumerate only replaceable hand slots.
    possible={r for a in v['legal_actions'] for r in a['selected']}
    keep=set()
    for r in me['hand']:
        if r in possible and e[r]['id'] in stay:
            keep.add(r);stay.remove(e[r]['id'])
    return next((i for i,a in enumerate(v['legal_actions']) if set(a['selected'])==possible-keep),None)

def select_wave(v):
    e,me,op,board,them=policy.panel(v)
    opts={e[r]['id']:i for i,a in enumerate(v['legal_actions']) for r in a.get('selected',[]) if e[r]['zone']=='offer'}
    h=[e[r]['id'] for r in me['hand']]
    if me['maxMana']>5 or not opts:return None
    # Only actual Waveshaping, never opponent offers, legendary effects or a generated choice.
    history=[x for x in v['context']['history'] if x['side']=='self' and x['kind']=='play']
    if not history or history[-1]['card']!=WAVE or history[-1]['turn']!=v['context']['turn']:return None
    danger=sum(x['atk'] for x in them if not x.get('frozen'))
    if danger>=8 or policy.life(e[me['hero']])<=danger+6:
        order=['BE_204','BE_014',SEAL,FREEZE,EBB]
    else:
        order=[SEAL,AURA,TREE] if me['maxMana']<=2 else [SEAL,'BE_204','CATA_139','BE_014',TREE]
    return next((opts[k] for k in order if k in opts and k not in h),None)

def seal_cost(e, me):
    """Forecast from my visible copies. No hidden draw, no fixed cost across hotfixes."""
    return min((e[ref]['cost'] for ref in me['hand']
                if e[ref]['id'] == SEAL and isinstance(e[ref].get('cost'),int)), default=None)

def reserve_for_seal(e, me):
    # Only the single-coin, no-aura case calls this predicate.
    cost=seal_cost(e,me)
    return cost is not None and me['maxMana']+1+1==cost

def rank_next(v,lines):
    e,me,op,b,t=policy.panel(v)
    ids=[e[r]['id'] for r in me['hand']]
    atk=sum(x['atk']*(2 if x.get('windfury') else 1) for x in t if not x.get('frozen'))
    hp=policy.life(e[me['hero']])
    need=hp<=atk+5 or atk>=9
    aura=any(e[k]['id']==AURA and (e[k].get('objectiveRemaining') or 0)>1 for k in me.get('secrets',[]))
    temp=sum(1 for k in me['hand'] if e[k]['id'] in policy.RESOURCE and e[k].get('cost')==0)
    step=me['maxMana']+1+int(aura)
    # Values are payoff weights, not mana prices.
    keyw={'BE_204':5,'CATA_139':5,SEAL:4,'BE_014':3,TREE:1.5}
    prices={'BE_204':6,'CATA_139':6,SEAL:seal_cost(e,me),'BE_014':4,TREE:2}
    def future(budget,spares,hand):
        return max([0]+[reward-(.9*max(0,cost-budget)) for name,cost,reward in
            [(k,prices[k],price) for k,price in keyw.items()]
            if name in hand and cost is not None and budget+spares>=cost])
    scored=[]
    for line in lines:
        c=line['card'];spent=len(line['seq'])-1
        h=ids.copy();h.remove(c)
        # Compare the same next-turn payoff on both sides, without sampling an unknown draw.
        bonus=1 if c in {SEAL,AURA,TREE} else 0
        nxt=step+bonus
        gain=future(nxt,temp-spent,h)-future(step,temp,h)
        kill=any(x['id']==line['target'] and x['atk']>=3 and x['health']<=3 for x in t)
        if c==SEAL:
            score=9.8 if 'BE_013' not in h else 3.8
            if need and 'BE_013' in h:continue
        elif c==AURA:
            if need or me['maxMana']>3 or aura:continue
            score=(6.9 if me['maxMana']<=2 else 4.0)-.55*atk
        elif c==TREE:
            if need:continue
            score=5.3-.24*atk
        elif c=='CATA_139':
            if len(me['field'])>3 or need:continue
            score=9.1 if atk<=5 else 6.3
        elif c=='BE_204':
            score=11.7 if need or atk>=5 else 8.6
        elif c=='BE_014':
            if 'BE_013' in h:continue
            score=7.9 if atk>=5 else 5.7
        else:
            a=line.get('targetAtk')or 0
            if a<3 and not need:continue
            score=min(a,7)+(.7 if c==FREEZE else 2 if kill else .2)
            if line['target']=='JAIL_719':score+=2
        if need and c not in (SEAL,'BE_014','BE_204'):score+=2
        # Prefer not to spend the coin for a low impact tempo play.
        score+=.82*gain-1.05*spent-.25*(COIN in line['labels'])
        if me['maxMana']>=5 and c in (SEAL,TREE) and ('CATA_139' in ids or 'BE_204' in ids):score-=2.8
        scored.append((score,line,nxt,temp-spent,round(gain,2)))
    if not scored:return None
    best=max(scored,key=lambda x:x[0])
    if best[0]<4.4:return None
    return best

class Planner(policy.Limited):
    def __init__(self,arm):
        super().__init__('search')
        self.which=arm
        self.endgame=finish.Memory()
        self.tried=set()
        self.wave=False
        self.plans=[]
    def observe(self,v,i):
        if self.which=='search':
            self.endgame.observe(v,i)
            a=v['legal_actions'][i]
            self.wave=a['kind']=='play' and policy.who(policy.ent(v),a)==WAVE
    def decide(self,v,pick,runner,preview,step):
        idx=pick['action_index'];ctx=v['context'];acts=v['legal_actions'];turn=ctx['turn']
        def use(i,reason,route=None):
            assert v['legal_mask'][i]
            self.count['decisions']+=1
            self.count['selected_'+reason]+=1
            if i!=idx:
                self.count['changed']+=1
                self.entries.append(dict(step=step,reason=reason,original=describe(v,idx),chosen=describe(v,i),route=route or [describe(v,i)]))
            return i
        if self.which!='base' and ctx['phase']=='mulligan':
            i=opening(v)
            if i is not None:return use(i,'优先保留跳费组件')
        def old():return super(Planner,self).decide(v,pick,runner,preview,step)
        if self.which!='search' or ctx['phase']=='mulligan' or ctx['activeSide']!='self':return old()
        if self.pending:return old()
        e,me,op,b,t=policy.panel(v)
        if op.get('secretCount'):return old()
        if ctx['phase']=='choice' and self.wave:
            i=select_wave(v)
            if i is not None:return use(i,'波涛形塑补曲线')
        pick_end=self.endgame.choose(v,idx)
        if pick_end:return use(*pick_end)
        if ctx['phase']!='action':return old()
        if any(a['kind']=='attack' and a.get('target')==op['hero'] and e[a['source']]['atk']>=policy.life(e[op['hero']]) for a in acts):return old()
        tree=treant.choose(v,idx)
        if tree:return use(*tree)
        # Replan once at the first ordinary action; after discovery re-check only a still-affordable seal.
        h=[e[r]['id'] for r in me['hand']]
        if not (turn<=12 and me['mana']>=1 and turn not in self.tried and set(h)&{AURA,TREE,SEAL,'CATA_139','BE_014','BE_204'}):return old()
        self.tried.add(turn)
        seen={}
        def probe(path):
            if path not in seen:
                if len(seen)>=10:return 'limit',None
                self.count['nodes']+=1
                seen[path]=preview(path)
            return seen[path]
        line=rank_next(v,plans(v,probe))
        if not line:
            # Reserve a coin only if it bridges a specific known payoff next turn
            # and the current proposal would spend it on a low-impact power.
            if (COIN in h and INN not in h and not me.get('secrets') and sum(x['atk'] for x in t)<3
                and me['mana']==1 and policy.life(e[me['hero']])>14 and not any(a['kind']=='attack' for a in acts)
                and (reserve_for_seal(e,me) or (me['maxMana']==4 and set(h)&{'BE_204','CATA_139'}))
                and policy.who(e,acts[idx])==COIN):
                status,w=probe((idx,))
                if status=='progress' and w and policy.protect(v,idx,w) is None and policy.ends(v) is not None:
                    cont=runner.choose(w)['action']
                    if cont['kind']=='hero_power' and not any(x['health']==1 for x in t):
                        return use(policy.ends(v),'保币衔接下一回合')
            return old()
        score,route,budget,stock,gain=line
        cid=route['card']
        if cid in (FREEZE,EBB,DRAW) and len(route['seq'])==1:return old()
        if cid in (FREEZE,EBB,DRAW) and policy.life(e[me['hero']])>12 and route['targetAtk']<5:return old()
        prefix=route['seq']
        # A paid line is an atomic proposal only through its deterministic prefix.
        plan=[]
        for n in range(1,len(prefix)):
            status,w=probe(prefix[:n])
            if status!='progress' or w is None:return old()
            k=prefix[n]
            if k>=len(w['legal_actions']) or policy.describe(w,k)!=route['labels'][n]:return old()
            plan.append((policy.sig(w),w['legal_actions'][k]['key']))
        self.pending=plan
        self.plans.append(dict(turn=turn,step=step,card=cid,labels=route['labels'],nextManaEstimate=budget,spare=stock,nextValueChange=gain,score=round(score,2)))
        return use(prefix[0],{SEAL:'提前奥术封印',TREE:'树人永久跳费',AURA:'光环规划下回合','BE_204':'巨怪护脸','BE_014':'子嗣稳场','CATA_139':'柳牙施压'}.get(cid,'提前防守'),list(route['labels']))
