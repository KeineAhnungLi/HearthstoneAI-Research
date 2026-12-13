"""Current-value adapters and explicitly limited standard Discover pools."""
from fireplace.cards.utils import *
from fireplace.actions import Choice, TargetedAction
from fireplace import cards
from hearthstone.enums import SpellSchool, Race, CardClass, CardType


class StandardDiscover(TargetedAction):
    pool='spell'

    def do(self, source, player):
        from standard_support import SUPPORTED
        if self.pool=='deck':
            candidates=list({c.id:c for c in player.deck}.values())
        else:
            from generation_pools import playable_ids
            candidates=playable_ids(self.pool,player.hero.data.card_class.name,source.id)
        if not candidates:return
        sampled=source.game.random.sample(candidates,min(3,len(candidates)))
        offers=sampled if self.pool=='deck' else [player.card(cid,source=source) for cid in sampled]
        # Unchosen deck cards remain in the deck; generated offers stay set aside.
        resolution=Draw(player,Choice.CARD) if self.pool=='deck' else Give(player,Choice.CARD)
        actions=[resolution]
        if self.pool=='taunt' and getattr(self,'grant_taunt_buff',True):actions.append(Buff(Choice.CARD,'LOCAL_TAUNT_DISCOVERY'))
        source.game.queue_actions(source,[Choice(player,offers).then(*actions)])


class DiscoverHoly(StandardDiscover):pool='holy'
class DiscoverDemon(StandardDiscover):pool='demon'
class DiscoverDragon(StandardDiscover):pool='dragon'
class DiscoverTaunt(StandardDiscover):pool='taunt'
class DiscoverOne(StandardDiscover):pool='one'
class DiscoverDeck(StandardDiscover):pool='deck'


class RunedOrb:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,2),StandardDiscover(CONTROLLER)
class BattleVicar:play=DiscoverHoly(CONTROLLER)
class Netherwalker:play=DiscoverDemon(CONTROLLER)
class Historian:play=Find(FRIENDLY_HAND+DRAGON)&DiscoverDragon(CONTROLLER)
class FrightenedFlunkySpell:play=DiscoverTaunt(CONTROLLER)
class DarkPeddler:play=DiscoverOne(CONTROLLER)
class Tracking:play=DiscoverDeck(CONTROLLER)


class Agent:
    requirements={PlayReq.REQ_TARGET_FOR_COMBO:0}
    combo=Hit(TARGET,3)
HAND_EDGES=FuncSelector(lambda entities,source:source.controller.hand[:1]+source.controller.hand[-1:])

class EyeBeam:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    class Hand:
        update=Find(SELF+HAND_EDGES)&Refresh(SELF,{GameTag.COST:SET(1)})
    play=Hit(TARGET,3)
class Phoenix:
    requirements={PlayReq.REQ_NONSELF_TARGET:0,PlayReq.REQ_TARGET_IF_AVAILABLE:0}
    play=Hit(TARGET,3)
class RavagingGhoul:play=Hit(ALL_MINIONS-SELF,1)
class LightningStorm:play=Hit(ENEMY_MINIONS,3)
class FireElemental:
    requirements={PlayReq.REQ_NONSELF_TARGET:0,PlayReq.REQ_TARGET_IF_AVAILABLE:0}
    play=Hit(TARGET,4)
class Battlefiend:events=Attack(FRIENDLY_HERO).after(Buff(SELF,'BT_351e'))
class FaerieDragon:
    tags={GameTag.CANT_BE_TARGETED_BY_SPELLS:True,GameTag.CANT_BE_TARGETED_BY_HERO_POWERS:True}


CUSTOM={
 'CORE_BAR_541':RunedOrb,'CORE_ONY_022':BattleVicar,'CORE_BT_321':Netherwalker,
 'CORE_KAR_062':Historian,'CORE_WON_350':FrightenedFlunkySpell,'CORE_WON_096':DarkPeddler,
 'CORE_DS1_184':Tracking,'LOCAL_TAUNT_DISCOVERY':buff(atk=1,health=2),
 'CORE_EX1_134':Agent,'CORE_BT_801':EyeBeam,'CORE_UNG_084':Phoenix,
 'CORE_OG_149':RavagingGhoul,'CORE_EX1_259':LightningStorm,'CORE_CS2_042':FireElemental,
 'CORE_BT_351':Battlefiend,'CORE_NEW1_023':FaerieDragon,
}
