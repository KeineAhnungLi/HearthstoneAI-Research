"""Explicit ongoing player effects, hand history and targeted prelude scripts."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from hearthstone.enums import Zone,SpellSchool
from standard_assemble_stateful_manifest import HALVES

def run(s,actions):return s.game.queue_actions(s,actions)
def active_top(c,cid):
    return c.zone==Zone.PLAY and not c.dead and not c.dormant and not c.silenced and (getattr(c,'assemble_recipe',(c.id,c.id,c.id))[1]==cid)

def gain_corpses(p,amount):
    multiplier=2**sum(active_top(c,'CORE_EDR_003') for c in p.field)
    p.corpses=getattr(p,'corpses',0)+amount*multiplier

def is_recruit(c):return c.id=='CS2_101t' or c.id in {f'CS2_101t{i}' for i in range(2,9)}

def recruit_entry(c):
    if not is_recruit(c) or c.zone not in (Zone.HAND,Zone.DECK,Zone.PLAY):return
    p=c.controller;atk,hp=getattr(p,'recruit_bonus',(0,0))
    markers=[b for b in c.buffs if b.id=='LOCAL_RECRUIT_STATS' and b.store_card==p.entity_id]
    atk-=sum(b.atk for b in markers);hp-=sum(b.max_health for b in markers)
    if atk>0 or hp>0:
        b=p.card('LOCAL_RECRUIT_STATS',source=p.hero);b.source=p.hero
        b.atk=max(0,atk);b.max_health=max(0,hp);b.store_card=p.entity_id;b.apply(c)

def recruit_bonus(s,p,atk,hp):
    old_atk,old_hp=getattr(p,'recruit_bonus',(0,0));p.recruit_bonus=(old_atk+atk,old_hp+hp)
    for c in list(p.field)+list(p.hand)+list(p.deck):
        if is_recruit(c):run(s,[Buff(c,'LOCAL_RECRUIT_STATS',atk=atk,max_health=hp,store_card=p.entity_id)])

def effect(s,p,cid):
    if cid not in HALVES:return False
    if cid in {'MEND_800','MEND_801','MEND_803'}:
        recruit_bonus(s,p,int(cid!='MEND_801'),int(cid!='MEND_800'))
    elif cid=='CORE_EDR_003':
        from standard_kindred import draw_matching
        draw_matching(s,lambda c:bool(c.data.tags.get(GameTag.CORPSE_SPENDER)))
    elif cid=='BE_996':
        from standard_taunts import BONUSES
        run(s,[Buff(s,'LOCAL_ASM_22')])
        available=[b for b in BONUSES if not (getattr(s,'cant_be_targeted_by_abilities',False) if b=='elusive' else getattr(s,b,False))]
        if available:
            chosen=s.game.random.choice(available)
            if chosen=='elusive':s.cant_be_targeted_by_abilities=s.cant_be_targeted_by_hero_powers=True
            else:setattr(s,chosen,True)
    elif cid=='CAP_005':run(s,[Buff(RANDOM(FRIENDLY_HAND),'LOCAL_HAND_DISCOUNT',_xcost=3)])
    elif cid=='TIME_213':run(s,[Buff(s,'LOCAL_ASM_11'),Draw(p)])
    elif cid=='BE_994':run(s,[Buff(s,'LOCAL_ASM_HP6'),Taunt(s)])
    elif cid=='TLC_606':run(s,[GainArmor(p.hero,5)])
    elif cid=='JAIL_379':run(s,[Hit(RANDOM_ENEMY_MINION,1)*5])
    return True

class Condition(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg();RESULT=ActionArg();VICTIM=ActionArg()
    def do(self,s,p,kind,result,victim):
        yes=(kind=='battle_hit_survived' and victim and not victim.dead and victim.zone==Zone.PLAY)
        yes|=(kind=='battle_hit_killed' and victim and (victim.dead or victim.zone==Zone.GRAVEYARD))
        yes|=(kind=='battle_nature_in_hand' and any(b.id=='LOCAL_NATURE_SEEN' for b in s.buffs))
        if yes:
            from standard_assemble import Effect
            run(s,[Effect(p,result)])

class TargetPrelude(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg();RESULT=ActionArg()
    def do(self,s,p,kind,result):
        victim=s.target
        if victim:run(s,[Hit(victim,6 if kind=='battle_hit_survived' else 2),Condition(p,kind,result,victim)])

class RevealPrelude(TargetedAction):
    TARGET=ActionArg();RESULT=ActionArg()
    def do(self,s,p,result):
        pool=[c for c in p.deck if c.type==CardType.SPELL]
        if not pool:return
        c=s.game.random.choice(pool)
        s.game.manager.targeted_action(self,s,p,c)
        if c.cost>=5:
            from standard_assemble import Effect
            run(s,[Effect(p,result)])

def extend_script(attrs,trigger,action,second):
    from standard_assemble import Effect
    if trigger=='battle_double_corpses':
        attrs['tags'][GameTag.BATTLECRY]=True;attrs['play']=Effect(CONTROLLER,second)
    elif trigger=='self_shield_lost':attrs['events']=LosesDivineShield(SELF).after(action)
    elif trigger=='enemy_death_own_turn':
        attrs['events']=Death(ENEMY+MINION).on(lambda s,*_:action if s.controller.current_player else [])
    elif trigger=='stealth_friend_attack':attrs['events']=Attack(FRIENDLY_MINIONS+STEALTH).on(action)
    elif trigger=='battle_nature_in_hand':
        nature=FuncSelector(lambda entities,s:[c for c in entities if c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.NATURE])
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=Condition(CONTROLLER,trigger,second,None)
        attrs['Hand']=type('Hand',(),{'events':Play(CONTROLLER,nature).after(Buff(SELF,'LOCAL_NATURE_SEEN'))})
    elif trigger in {'battle_hit_survived','battle_hit_killed'}:
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['requirements']={PlayReq.REQ_TARGET_IF_AVAILABLE:0,PlayReq.REQ_MINION_TARGET:0}
        if trigger=='battle_hit_killed':attrs['requirements'][PlayReq.REQ_ENEMY_TARGET]=0
        attrs['play']=TargetPrelude(CONTROLLER,trigger,second)
    elif trigger=='battle_reveal_big_spell':
        attrs['tags'][GameTag.BATTLECRY]=True;attrs['play']=RevealPrelude(CONTROLLER,second)

ENCHANTS={'LOCAL_RECRUIT_STATS':buff(),'LOCAL_NATURE_SEEN':buff(),'LOCAL_ASM_HP6':buff(health=6)}
