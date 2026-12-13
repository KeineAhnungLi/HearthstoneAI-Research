"""Intrinsic Colossal entry, independent of Battlecry and summon triggers.

Reuse Fireplace Summon/Heal/Damage and the project's resumable forced attacks.
Do not treat transfer of control as a new summon. Morph vacates its old body
before expanding, so appendages use the correct number of available slots.
"""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,EventListener
from standard_colossal_manifest import APPENDAGES,HALVES
from standard_combat import AttackRandomEnemy,living


def donor(c):
    recipe=getattr(c,'assemble_recipe',None)
    return recipe[1] if recipe else c.id


def enter(c):
    if c.zone!=Zone.PLAY or c.silenced or getattr(c.game,'_suppress_colossal_entry',0):return
    limbs=APPENDAGES.get(donor(c),())
    # Each limb checks the live board again: summon listeners may occupy space.
    for cid,offset in limbs:
        if not living(c) or len(c.controller.field)>=7:break
        index=c.controller.field.index(c)+(offset if offset>0 else 0)
        action=Summon(c.controller,cid)
        # Retain the ORIGINAL Summon event type for Knife Juggler etc.
        action.get_summon_index=lambda source_index,position=index:position
        c.game.queue_actions(c,[action])


def effect(s,p,cid):
    if cid not in HALVES:return False
    action=AttackRandomEnemy(s,True) if cid=='CATA_300' else Hit(ALL_MINIONS-SELF,3)
    s.game.queue_actions(s,[action]);return True


def extend_script(attrs,trigger,action):
    if trigger=='colossal_heal':
        attrs['tags'][GameTag.COLOSSAL]=True
        attrs['events']=Heal(ALL_CHARACTERS,source=FRIENDLY).on(action)
    elif trigger=='end_colossal':
        attrs['tags'][GameTag.COLOSSAL]=True
        attrs['events']=OWN_TURN_END.on(action)


class HealDamagedFriend(TargetedAction):
    def do(self,s,p):
        candidates=[c for c in p.characters if living(c) and c.damage>0]
        if candidates:s.game.queue_actions(s,[Heal(s.game.random.choice(candidates),3)])
class Ichor:events=OWN_TURN_END.on(HealDamagedFriend(CONTROLLER))


class FireFromDamage(TargetedAction):
    def do(self,s,p):
        from standard_assemble_generation import RandomPool
        s.game.queue_actions(s,[RandomPool(p,'fire',discount=3)])
class FireGeyser:events=Damage(SELF).on(FireFromDamage(CONTROLLER))


CUSTOM={**{cid:Ichor for cid in ['CATA_300t1','CATA_300t2','CATA_300t3']},
        **{cid:FireGeyser for cid in ['CATA_488t','CATA_488t2']}}
