"""Explicit fire spells supporting Vulcanos' standard generation pool."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_combat import living
from standard_autocast import DeathCheckpoint
from standard_assemble_generation import RandomPool


class BombardOnce(TargetedAction):
    def do(self,s,p):
        targets=[c for c in p.opponent.field if living(c)]
        actions=[Destroy(s.game.random.choice(targets))] if targets else []
        s.game.queue_actions(s,actions+[Hit(p.opponent.hero,3),DeathCheckpoint()])
class Bombard:
    def play(s):
        times=2 if any(living(c) and Race.MECHANICAL in c.races for c in s.controller.field) else 1
        return [BombardOnce(CONTROLLER) for _ in range(times)]


class RestoreEnemyIfKilled(TargetedAction):
    def do(self,s,c):
        if c.dead or c.zone==Zone.GRAVEYARD:s.game.queue_actions(s,[Heal(s.controller.opponent.hero,5)])
class CleansingBreath:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,5),RestoreEnemyIfKilled(TARGET)


class SearingFissure:play=Hit(ALL_MINIONS,1),Buff(FRIENDLY_HERO,'LOCAL_GIFT_HERO_ATK3')
class FirstFlame:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,2),Give(CONTROLLER,'SW_108t')
class SecondFlame:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,2)
class IronforgePortal:play=GainArmor(FRIENDLY_HERO,4),RandomPool(CONTROLLER,'cost_minion',4,summon=True)


class BurstShot(TargetedAction):
    def do(self,s,p):
        targets=[c for c in p.opponent.characters if living(c)]
        chosen=s.game.random.sample(targets,min(3,len(targets)))
        s.game.queue_actions(s,[Hit(FuncSelector(lambda entities,source:chosen),2)])
class Burst:play=BurstShot(CONTROLLER)


class DemonfireHit(TargetedAction):
    def do(self,s,p):
        targets=[c for c in p.opponent.field if living(c)]
        damage=8 if any(c.cost>=8 for c in p.hand) else 4
        if targets:s.game.queue_actions(s,[Hit(s.game.random.choice(targets),damage)])
class Demonfire:play=DemonfireHit(CONTROLLER)


CUSTOM={'BE_554':Bombard,'CATA_303':CleansingBreath,'CATA_582':SearingFissure,
        'CORE_SW_108':FirstFlame,'SW_108t':SecondFlame,'CORE_WON_337':IronforgePortal,
        'FIR_909':Burst,'FIR_923':Demonfire}
