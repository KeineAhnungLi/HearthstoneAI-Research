"""Explicit Mech scripts reusing Fireplace's actions, events and exact copies."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,EventListener
from hearthstone.enums import SpellSchool
from standard_assemble_generation import RandomPool
from standard_kindred import draw_matching


class MechBudget(TargetedAction):
    TARGET=ActionArg();BUDGET=ActionArg()
    def do(self,s,p,budget):
        if budget<=0 or len(p.field)>=s.game.MAX_MINIONS_ON_FIELD:return
        from generation_pools import candidates
        from standard_support import SUPPORTED
        pool=[c for c in candidates('budget_mechanical',cost=budget,destination='board') if c['id'] in SUPPORTED]
        if not pool:return
        chosen=s.game.random.choice(pool)
        # Queue the next step AFTER Summon and its listeners/choices. Never
        # preselect against stale remaining space or a mutable source cost.
        s.game.queue_actions(s,[Summon(p,chosen['id']),MechBudget(p,budget-chosen['cost'])])


def effect(s,p,cid):
    if cid!='BE_900':return False
    s.game.queue_actions(s,[MechBudget(p,4)]);return True


class PickPocket:
    def play(s):return [Draw(CONTROLLER)] if len(s.controller.deck)>=25 else []
class Confection:deathrattle=RandomPool(CONTROLLER,'weapon')
class AnnounceSwappedMinion(TargetedAction):
    TARGET=ActionArg();CARD=ActionArg()
    def do(self,s,p,c):
        if c.zone!=Zone.PLAY or c.controller is not p:return
        # Swap has already occupied the vacated slot, even on a full board.
        # Do not call Summon.do: it would reject that board or summon again.
        event=Summon(p,c)
        if Race.TOTEM in c.races:p.times_totem_summoned_this_game+=1
        s.game.manager.targeted_action(event,s,p,c)
        event.queue_broadcast(event,(s,EventListener.ON,p,c))
        event.broadcast(s,EventListener.AFTER,p,c)
        from standard_resolution import FlushBroadcasts
        s.game.queue_actions(s,[FlushBroadcasts(event)])
class EnemyHandSwap(TargetedAction):
    def do(self,s,p):
        pool=[c for c in p.opponent.hand if c.type==CardType.MINION]
        if not pool:return
        other=s.game.random.choice(pool)
        # Capture the original player before Swap changes the source's owner.
        s.game.queue_actions(s,[Swap(s,other),AnnounceSwappedMinion(p,other)])
class Alarm:
    # Reuse the original zone/control/buff reset, add its missing summon event.
    events=OWN_TURN_BEGIN.on(EnemyHandSwap(CONTROLLER))


class CopyDeckSpells(TargetedAction):
    def do(self,s,p):
        spells=[c for c in p.deck if c.type==CardType.SPELL]
        for original in spells:
            if len(p.deck)>=p.max_deck_size:break
            clone=ExactCopy(None).copy(s,original)
            position=s.game.random.randrange(len(p.deck)+1)
            clone.zone=Zone.DECK
            p.deck.remove(clone);p.deck.insert(position,clone)
class DrawSpell(TargetedAction):
    def do(self,s,p):draw_matching(s,lambda c:c.type==CardType.SPELL)
class RatCatcher:
    play=CopyDeckSpells(CONTROLLER)
    deathrattle=DrawSpell(CONTROLLER)
class Hardlight:play=Heal(FRIENDLY_HERO,3),GiveDivineShield(FRIENDLY_HERO)
class Tankgineer:deathrattle=Summon(CONTROLLER,'GVG_079')
class Quantum:
    # Fireplace's Predamage uses 2 ** incoming_damage_multiplier; scripts
    # disappear under silence rather than leaving an unsilenceable base tag.
    incoming_damage_multiplier=lambda s,i:i+1
class MagmaGrowth(TargetedAction):
    def do(self,s,c):
        n=getattr(c,'last_play_cost',c.cost)
        if n>0:s.game.queue_actions(s,[Buff(s,'LOCAL_MECH_MAGMA',atk=n,max_health=n)])
FIRE=FuncSelector(lambda entities,s:[c for c in entities if c.type==CardType.SPELL and c.data.spell_school==SpellSchool.FIRE])
class Magma:events=Play(CONTROLLER,FIRE).on(MagmaGrowth(Play.CARD))


CUSTOM={'JAIL_456':PickPocket,'JAIL_460':Confection,'JAIL_502':Alarm,'JAIL_882':RatCatcher,
        'TIME_015':Hardlight,'TIME_017':Tankgineer,'TIME_060':Quantum,'TLC_224':Magma}
ENCHANTS={'LOCAL_MECH_MAGMA':buff(0,0)}
