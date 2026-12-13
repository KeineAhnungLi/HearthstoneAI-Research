"""Fourth-batch scripts. Random card pools are constrained by the catalogue."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction


class RandomStandard(TargetedAction):
    pool='beast'
    count=1
    summon=False
    cost=None
    def do(self,source,player):
        from generation_pools import playable_ids
        cost=len(player.hand) if self.pool=='hand_cost' else self.cost
        pool='cost_minion' if self.pool=='hand_cost' else self.pool
        ids=playable_ids(pool,cost=cost,destination='board' if self.summon else 'hand')
        for _ in range(self.count):
            if not ids:return
            cid=source.game.random.choice(ids)
            source.game.queue_actions(source,[Summon(player,cid) if self.summon else Give(player,cid)])

class MageSpells(RandomStandard):pool='mage_spell';count=2
class LegendaryMinion(RandomStandard):pool='legendary'
class TwoDrop(RandomStandard):pool='cost_minion';cost=2;summon=True
class HandSizeMinion(RandomStandard):pool='hand_cost';summon=True
class Cabinet:play=MageSpells(CONTROLLER)
class Macaw:play=RandomStandard(CONTROLLER)
class Brightwing:play=LegendaryMinion(CONTROLLER)
class MazeGuide:play=TwoDrop(CONTROLLER)
class Astromancer:play=HandSizeMinion(CONTROLLER)
class Webspinner:deathrattle=RandomStandard(CONTROLLER)
class BallOfSpiders:play=Summon(CONTROLLER,'FP1_011')*3


class RunesDamage(TargetedAction):
    def do(self,source,target):
        if target.zone!=Zone.PLAY:return
        amount=source.get_damage(6,target)
        excess=max(0,amount-target.health)
        source.game.queue_actions(source,[Predamage(target,min(amount,target.health))])
        if excess:source.game.queue_actions(source,[Predamage(target.controller.hero,excess)])

class ExplosiveRunes:
    secret=Play(OPPONENT,MINION).after(Reveal(SELF),RunesDamage(Play.CARD))
class RatTrap:
    # Fireplace increments the play counter after its AFTER listeners.
    secret=Play(OPPONENT).after((Attr(OPPONENT,GameTag.NUM_CARDS_PLAYED_THIS_TURN)>=2) & (FULL_BOARD | (Reveal(SELF),Summon(CONTROLLER,'GIL_577t'))))
class PressurePlate:
    secret=Play(OPPONENT,SPELL).after(Find(ENEMY_MINIONS) & (Reveal(SELF),Destroy(RANDOM_ENEMY_MINION)))
class OasisAlly:
    secret=Attack(ENEMY_CHARACTERS,FRIENDLY_MINIONS).on(
        FULL_BOARD | (Reveal(SELF),Summon(CONTROLLER,'CS2_033')))

class MountainBear:deathrattle=Summon(CONTROLLER,'AV_337t')*2
class Felrattler:deathrattle=Hit(ENEMY_MINIONS,1)
class Lightshower:deathrattle=Heal(FRIENDLY_CHARACTERS,8)
class Vendor:
    play=Draw(ALL_PLAYERS)
    deathrattle=Draw(ALL_PLAYERS)
class Underking:
    play=GainArmor(FRIENDLY_HERO,6)
    deathrattle=GainArmor(FRIENDLY_HERO,6)
class DemonicAssault:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,3),Summon(CONTROLLER,'CS2_065')*2
class Antonidas:
    events=OWN_SPELL_PLAY.on(Give(CONTROLLER,'CORE_CS2_029'))
class HandOfAdal:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Buff(TARGET,'BT_292e'),Draw(CONTROLLER)

CUSTOM={
 'CORE_EDR_001':Cabinet,'CORE_UNG_912':Macaw,'CORE_EX1_189':Brightwing,
 'CORE_REV_308':MazeGuide,'CORE_BOT_256':Astromancer,'CORE_AT_062':BallOfSpiders,
 'FP1_011':Webspinner,'CORE_LOOT_101':ExplosiveRunes,'CORE_BAR_812':OasisAlly,'CORE_ULD_152':PressurePlate,'CORE_GIL_577':RatTrap,
 'CORE_AV_337':MountainBear,'CORE_WC_701':Felrattler,'CORE_BAR_310':Lightshower,
 'CORE_DMF_067':Vendor,'CORE_RLK_657':Underking,'CORE_SW_088':DemonicAssault,
 'CORE_EX1_559':Antonidas,'CORE_BT_292':HandOfAdal,'BT_292e':buff(atk=2,health=1),
}
