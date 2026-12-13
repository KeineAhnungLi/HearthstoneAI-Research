"""Finite, visible search on the frozen SoloStone plan_preview adapter.
No raw game state, future tape or opponent hand enters the policy. No learned weights are changed.
"""
from collections import Counter
from arena import project,digest
from ai_contract import EngineSession
import re
RESOURCE={'CORE_EX1_169','EX1_169','GAME_005'}
CHOICES={'BE_013t1','BE_013t2','BE_013t3','BE_013t4','BE_013t6'}
LIMIT=23
DEPTH=5
def ent(v):
    return {x['ref']:x for x in v['context']['entities']}
def who(e,a):
    return e.get(a.get('source'),{}).get('id')
def selected(e,a):
    return [e[r].get('id','?') for r in a.get('selected',[])]
def describe(v,i):
    a=v['legal_actions'][i];e=ent(v)
    if a['kind']=='choose':return '选择 '+'、'.join(selected(e,a))
    label=who(e,a) or {'end_turn':'结束回合','hero_power':'英雄技能'}.get(a['kind'],a['kind'])
    if a['target']:label+=' → '+e[a['target']]['id']
    return label
def life(h):
    return (h.get('health') or 0)+(h.get('armor') or 0)
def panel(v):
    e=ent(v); me,op=v['context']['players']
    def board(p):return [e[r] for r in p['field'] if e[r].get('type')=='MINION' and (e[r].get('health') or 0)>0 and not e[r].get('dormant')]
    return e,me,op,board(me),board(op)
def mana(v):
    return v['context']['players'][0]['mana']
def sig(v):
    # Player-visible facts and all legal handles. History formatting can differ on a preview.
    return digest([v['context']['turn'],v['context']['phase'],v['context']['players'],v['context']['entities'],v['legal_actions']])
def protect(v,i,w):
    """Preserve actual public changes, draw space, or visible triggers. Unknowns default to BC."""
    e,p,op,b,t=panel(v)
    if p['handCount']>=10:return 'hand_space'
    src=v['legal_actions'][i]['source']
    if (e[src].get('cost') or 0)>0 and any(e[r]['id'] in ('CATA_131','CATA_140') for r in p['hand']):return 'spend_counter'
    if not w or w['context']['phase']!='action':return 'unknown'
    if any(c.get('id') in ('CORE_ULD_133','ULD_133') and not c.get('silenced') for c in b):return 'end_draw'
    for c in e.values():
        if c['zone'] not in ('field','secret','weapon','power','hero') or c.get('silenced') or c.get('dormant'):continue
        text=(c.get('text') or '').lower()
        if re.search('unspent|unused|leftover|mana left|whenever you cast|after you cast|when you cast|if you cast|after you play|whenever you play|for each spell|remaining mana|未使用|未用|剩余法力|每当你施放|每当你使用|施放法术后|使用法术后',text):return 'possible_trigger'
        if p['handCount']>=9 and ('draw' in text or '抽' in text):return 'possible_draw'
    def stable(view,drop):
        ctx=view['context']
        rows=[{k:y for k,y in x.items() if k not in ('ref','position')} for x in ctx['entities'] if x['ref']!=drop]
        sides=[{k:y for k,y in x.items() if k in ('maxMana','deck','overloadPending','overloadLocked','secretCount','corpses')} for x in ctx['players']]
        return rows,sides
    if stable(v,src)!=stable(w,None):return 'visible_change'
    if w['context']['players'][0]['handCount']!=p['handCount']-1:return 'hand_effect'
    return None
def value(v):
    """Heuristic at an actionable turn end, before opponent draw. Not a reward or win probability."""
    e,p,q,b,t=panel(v)
    us=life(e[p['hero']]);them=life(e[q['hero']])
    def worth(c):
        a,h=c['atk'],c['health']
        return .54+1.02*a+.58*h+.55*bool(c.get('taunt'))+(.84+.25*a)*bool(c.get('shield'))+1.28*bool(c.get('reborn'))+.7*a*bool(c.get('windfury'))+.24*a*bool(c.get('lifesteal'))
    opp_atk=sum(c['atk']*(1+bool(c.get('windfury'))) for c in t if not c.get('frozen'))
    opp_atk+=max(0,(e.get(q.get('weapon'),{}).get('atk') or 0))+int(not e[q['hero']].get('frozen'))
    taunt=sum(c['health']+bool(c.get('shield')) for c in b if c.get('taunt'))
    danger=us-max(0,opp_atk-taunt)
    safe=.48*us-1.2*max(0,10-danger)-2.9*max(0,5-danger)-16*(danger<=0)
    field=sum(worth(x) for x in b)-sum(worth(x)*(.76 if x.get('frozen') else 1.14) for x in t)
    hand=sum(1.52 if e[r]['id'] in RESOURCE else 1.05 for r in p['hand'])
    bonus=1.2*sum(1 for x in e.values() if x['owner']=='self' and x['zone']=='secret' and x['id']=='END_011')
    return field+safe+hand+1.6*p['maxMana']+bonus-.47*them-1.25*max(0,p['handCount']-9)
def ends(v):
    return next((i for i,a in enumerate(v['legal_actions']) if a['kind']=='end_turn'),None)
def urgent(v):
    e,p,q,b,t=panel(v)
    return bool(t) and (sum(i['atk'] for i in t if not i.get('frozen'))>=3 or life(e[p['hero']])<=14)
def rank(v,pref,mode):
    e,p,q,b,t=panel(v)
    rows=[];seen=set()
    for i,a in enumerate(v['legal_actions']):
        k=a['kind'];c=e.get(a.get('source'),{});tar=e.get(a.get('target'),{});id=c.get('id')
        key=(k,id,c.get('cost'),a['target'],a.get('branch'),tuple(a.get('selected',[])),a['source'] if k=='attack' else None)
        if k=='end_turn' or key in seen:continue
        seen.add(key)
        if k=='attack':
            pts=7 if tar['zone']=='field' else 6
            if tar['zone']=='field' and tar.get('health',0)<=c.get('atk',0):pts+=4+min(6,tar.get('atk',0))
            if tar['zone']=='hero' and life(tar)<=c.get('atk',0):pts+=100
        elif k=='hero_power':pts=5
        elif k=='choose':
            ids=selected(e,a)
            pts=12 if ids and ids[0] in ('BE_013t4','BE_013t3') else 4
            if ids and e[a['selected'][0]].get('owner')=='opponent':pts+=e[a['selected'][0]].get('atk') or 0
        elif k=='play':
            if mode=='attack':continue
            if id in RESOURCE:
                if c.get('cost',0)>0 or len(p['hand'])<=1 and p['mana']!=1:continue
                pts=5.5
            elif id in ('BE_EVENT_106','BE_014','BE_204','CATA_131','CATA_139'):pts=11
            elif id=='CORE_UNG_205':
                pts=7+min(6,tar.get('atk') or 0) if tar.get('owner')=='opponent' else -5
            elif c.get('type')=='MINION':pts=5
            else:pts=2
        else:pts=1
        if i==pref:pts+=20
        rows.append((-pts,i))
    return [i for _,i in sorted(rows)]
class Limited:
    def __init__(self,arm):
        self.arm=arm;self.pending=[];self.entries=[];self.count=Counter()
    def decide(self,inp,pick,runner,preview,step):
        idx=pick['action_index'];self.count['decisions']+=1
        if self.arm=='base' or inp['context']['phase']=='mulligan':return idx
        actions=inp['legal_actions'];a=actions[idx];e,p,opp,b,t=panel(inp)
        def note(i,reason,seq,**kw):
            if i!=idx:
                self.count['changed']+=1
                self.entries.append(dict(step=step,reason=reason,original=describe(inp,idx),chosen=describe(inp,i),route=seq,**kw))
            return i
        if self.pending:
            expect,key=self.pending[0]
            if expect==sig(inp):
                hits=[i for i,act in enumerate(actions) if act['key']==key]
                if len(hits)==1:
                    self.pending.pop(0)
                    return note(hits[0],'follow_plan',[describe(inp,hits[0])])
            self.pending=[];self.count['stale_plan']+=1
        if len(actions)<2 or opp.get('secretCount') or inp['context']['activeSide']!='self':return idx
        res=a['kind']=='play' and who(e,a) in RESOURCE
        if not res and self.arm=='guard':return idx
        is_end=a['kind']=='end_turn'
        is_attack=a['kind']=='attack'
        is_choice=a['kind']=='choose' and set(selected(e,a)).intersection(CHOICES)
        # Look for a stronger defensive line before spending the turn on ramp or a power.
        is_setup=(4<=inp['context']['turn']<=11 and urgent(inp) and mana(inp)>=2 and
                  (a['kind']=='hero_power' or a['kind']=='play' and who(e,a) in ('END_011','CATA_131','CORE_UNG_205','BE_014','BE_EVENT_106','BE_204')))
        if not (is_end or res or is_attack or is_choice or is_setup):return idx
        if is_attack and not urgent(inp) and e[a['source']].get('zone')!='hero':return idx
        if is_choice and not urgent(inp):return idx
        cache={}
        def get(path):
            if path in cache:return cache[path]
            if len(cache)>=LIMIT:return 'limit',None
            status,child=preview(path)
            cache[path]=(status,child)
            self.count['nodes']+=1
            if status not in ('progress','win','tie','self_loss'):self.count['cut_'+status]+=1
            return status,child
        default=idx;flat=value(inp);base=flat
        if res:
            self.count['resource']+=1
            st,w=get((idx,))
            why=protect(inp,idx,w) if st=='progress' else 'unknown'
            if why:
                self.count['kept_'+why]+=1
                return idx
            if ends(w) is None:return idx
            nxt=runner.choose(w)['action_index'] if len(w['legal_actions'])>1 else 0
            if nxt!=ends(w):
                # If the second resource will also be thrown away, consider keeping both.
                if who(ent(w),w['legal_actions'][nxt]) not in RESOURCE:return idx
                st,second=get((idx,nxt))
                if st!='progress' or protect(w,nxt,second) or ends(second) is None:return idx
                if runner.choose(second)['action_index']!=ends(second):return idx
                self.count['empty_chain']+=1
            default=ends(inp)
            if default is None:return idx
            self.count['predicted_empty']+=1
            if self.arm=='guard':return note(default,'save_resource',['结束回合'])
        if is_end and all(x['kind']=='end_turn' or who(e,x) in RESOURCE for x in actions) and mana(inp)==0 and not any((e[x].get('cost') or 0)<=2 and e[x]['id'] not in RESOURCE for x in p['hand']) and sum(e[x]['id'] in RESOURCE for x in p['hand'])<2:return idx
        mode='attack' if is_attack else 'choice' if is_choice else 'setup' if is_setup else 'end'
        suicide=False
        if mode!='end':
            st,w=get((idx,))
            if st=='win':return idx
            if st=='self_loss':
                if ends(inp) is None:return idx
                suicide=True;default=ends(inp)
            elif st!='progress':return idx
            elif is_attack and not urgent(inp):return idx
        self.count['searches']+=1
        # Independently price the model's first move, including mandatory follow-up choices.
        first={};front=[(inp,(),[],[],0)];win=None
        for depth in range(DEPTH):
            children=[]
            for v,path,plan,labels,debt in front:
                if len(cache)>=LIMIT:break
                cand=rank(v,idx if not path else None,mode)
                if depth==0 and mode!='end' and idx not in cand:cand.insert(0,idx)
                if mode=='attack' and depth>0:cand=[i for i in cand if v['legal_actions'][i]['kind']=='attack']
                for i in cand[:7 if depth==0 else 4]:
                    if len(cache)>=LIMIT:break
                    pp=path+(i,);op=v['legal_actions'][i];cid=who(ent(v),op)
                    st,w=get(pp)
                    if st not in ('progress','win'):continue
                    todo=plan+[(sig(v),op['key'])];lab=labels+[describe(v,i)]
                    if st=='win':
                        win=(100000.,pp,todo,lab);break
                    if not w or w['context']['phase'] not in ('choice','action'):continue
                    if cid in RESOURCE and op['kind']=='play' and protect(v,i,w):continue
                    new_debt=debt+int(op['kind']=='play' and cid in RESOURCE)
                    potential=value(w)
                    # Resource routes cannot terminate with the granted mana unspent.
                    if ends(w) is not None and (not new_debt or mana(w)==0):
                        record=(potential,pp,todo,lab)
                        if pp[0] not in first or potential>first[pp[0]][0]+1e-7:first[pp[0]]=record
                    if len(w['legal_actions'])>(1 if ends(w) is not None else 0):
                        bonus=7 if w['context']['phase']=='choice' else (3.2 if cid in RESOURCE else 0)
                        children.append((potential+bonus,pp,w,todo,lab,new_debt))
                if win:break
            if win or not children or len(cache)>=LIMIT:break
            front=[];used=set()
            for val,pp,w,todo,lab,db in sorted(children,key=lambda r:-r[0]):
                if pp[0] in used:continue
                used.add(pp[0]);front.append((w,pp,todo,lab,db))
                if len(front)>=3:break
        if len(cache)>=LIMIT:self.count['hit_limit']+=1
        def fallback():
            if suicide:return note(default,'prevent_suicide',['结束回合'])
            if res:return note(default,'save_resource',['结束回合'])
            return idx
        if not win:
            if not first:return fallback()
            if mode!='end' and not suicide:
                if idx not in first:return idx
                base=first[idx][0]
            best=max(first.values(),key=lambda r:(r[0],r[1][0]==idx,-len(r[1])))
            if best[0]<=base+(.01 if suicide else .33 if mode=='end' else 2.4 if mode=='setup' else 1.25):return fallback()
            if is_setup and best[1][0]==idx:return idx
            if mode=='attack' and best[1][0]==idx:return idx
            if is_choice and best[1][0]==idx:return idx
        else:best=win
        rate,pp,todo,lab=best
        # Only queue the actually resolved prefix, not an end-turn instruction.
        self.pending=todo[1:]
        reason='lethal' if win else 'prevent_suicide' if suicide else 'defend' if mode!='end' else 'spend_resource' if res or who(e,actions[pp[0]]) in RESOURCE else 'finish_line'
        self.count['routes_'+reason]+=1
        return note(pp[0],reason,lab,advantage=round(rate-base,3),nodes=len(cache))

def make_preview(b,revision,turn,owner,known,public_custom):
    def preview(path):
        raw=b.send(dict(command='plan_strict',revision=revision,path=list(path),randomChoices=[]))
        if raw['status']!='progress':return raw.get('reason',raw['status']),None
        state=raw['state']
        if state['turn']!=turn or state['current']!=owner or state['faulted']:return 'boundary',None
        # FairBotState redraws Watfin's synthetic ID as its projected base.
        # Restore the visible field ID only for the same entity with unchanged public name and text.
        for p in state['players']:
            for x in p['field']:
                if x and (p['entity'],x['entity'],x.get('name'),x.get('text')) in public_custom:
                    x['id']='JAIL_EVENT_100t'
        obs=EngineSession(b).observe(snapshot=state)
        if obs['turn_layer']['context_limitations']:return 'limitations',None
        return 'progress',project(obs['input'],known)
    return preview
