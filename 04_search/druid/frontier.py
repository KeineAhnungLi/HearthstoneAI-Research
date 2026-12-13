"""Visible route construction. A route may spend mana only with a legal payoff behind it."""
import improved as v2
COIN='GAME_005'
INN='CORE_EX1_169'
AURA='END_011'
TREE='CATA_131'
SEAL='BE_EVENT_106'
FREEZE='CORE_UNG_205'
EBB='TIME_702'
DRAW='END_007'
WAVE='TIME_701'
def plans(v,preview):
    e,me,foe,b,t=v2.panel(v)
    mana=me['mana']
    out=[]
    cards=[e[k] for k in me['hand']]
    def visit(vv,chain,names):
        ev=v2.ent(vv)
        seen=set()
        for i,act in enumerate(vv['legal_actions']):
            if act['kind']!='play':continue
            c=ev[act['source']];cid=c['id']
            key=(cid,c['cost'],act['target'])
            if key in seen:continue
            seen.add(key)
            if cid in v2.RESOURCE:
                if c['cost'] or len(chain)>=2:continue
                st,w=preview(chain+(i,))
                if w and st=='progress' and v2.mana(w)>v2.mana(vv):
                    visit(w,chain+(i,),names+(cid,))
                continue
            if cid not in (TREE,SEAL,AURA,EBB,FREEZE,DRAW,'BE_014','BE_204','CATA_139'):continue
            if names and c['cost']!=mana+len(chain):continue
            target=ev.get(act.get('target'),{})
            if cid in (FREEZE,EBB,DRAW) and (target.get('owner')!='opponent' or target.get('zone')!='field' or not target.get('atk')):continue
            if cid==FREEZE and target.get('frozen'):continue
            if cid==DRAW and target.get('health',0)>2:continue
            seq=chain+(i,);tags=names+(v2.describe(vv,i),)
            if cid==TREE:
                st,w=preview(seq)
                if not w or st!='progress' or v2.panel(w)[1]['maxMana']<=me['maxMana']:continue
            if cid in (TREE,AURA,SEAL):
                kind='ramp'
                weight={TREE:8,AURA:6,SEAL:10}[cid]
            else:
                kind='defense'
                weight={'BE_014':7,'BE_204':11,'CATA_139':8}.get(cid,0)
                if target:
                    a=target['atk'];hp=target['health']
                    weight=a+(.5 if cid==FREEZE else 2 if cid==DRAW else 3 if hp<=3 else -.5)
                    if cid==EBB and hp>3 and me['mana']<=2:weight-=1
            out.append(dict(kind=kind,score=weight-1.6*len(chain)-.15*(COIN in names),card=cid,seq=seq,labels=tags,target=target.get('id'),cost=c['cost'],targetAtk=target.get('atk')))
    visit(v,(),())
    return sorted(out,key=lambda x:-x['score'])
def choose_route(rows,kind):
    return next((row for row in rows if row['kind']==kind),None)
def safe_coin(v,idx,pick):
    actions=v['legal_actions'];e=v2.ent(v)
    if v2.who(e,actions[idx])!=COIN:return idx
    return next(item['action_index'] for item in pick['ranking'] if v2.who(e,actions[item['action_index']]) not in v2.RESOURCE)
def previewer(b,state,known):
    custom={(p['entity'],x['entity'],x.get('name'),x.get('text')) for p in state['players'] for x in p['field'] if x and x.get('id')=='JAIL_EVENT_100t'}
    return v2.make_preview(b,state['revision'],state['turn'],state['current'],known,custom)
