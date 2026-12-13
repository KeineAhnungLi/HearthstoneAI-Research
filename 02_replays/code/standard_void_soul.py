"""Player-bound upgrade, private hand choices, and exact-cost Demon generation."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from standard_void_soul_manifest import HALVES


def run(s,a):return s.game.queue_actions(s,a)
def level(p):return min(10,1+getattr(p,'void_souls_resolved',0))


class ImproveVoidSoul(TargetedAction):
    def do(self,s,p):p.void_souls_resolved=min(9,getattr(p,'void_souls_resolved',0)+1)
class ResolveVoidSoul(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('cost_demon',cost=level(p),destination='board')
        actions=[Summon(p,s.game.random.choice(ids))] if ids else []
        run(s,actions+[ImproveVoidSoul(p)])
class VoidSoul:play=ResolveVoidSoul(CONTROLLER)


class SoulIfDead(TargetedAction):
    def do(self,s,c):
        if c.dead:run(s,[Give(s.controller,'JAIL_732')])
class VoidBlast:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=Hit(TARGET,3),SoulIfDead(TARGET)


def effect(s,p,cid):
    if cid not in HALVES:return False
    run(s,[Give(p,'JAIL_732')]);return True


class HandToCoin(TargetedAction):
    def do(self,s,c):
        if c.zone!=Zone.HAND:return
        p=c.controller;index=p.hand.index(c)
        coin=p.card('GAME_005',source=s)
        c.clear_buffs();c.zone=Zone.SETASIDE
        from standard_hand_entry import suppress
        with suppress(s.game):coin.zone=Zone.HAND
        for attr in ('hand_entry_turn','hand_entry_owner','hand_entry_origin'):
            if hasattr(c,attr):setattr(coin,attr,getattr(c,attr))
        p.hand.remove(coin);p.hand.insert(index,coin)
        c.morphed=coin
class SelectHand(TargetedAction):
    TARGET=ActionArg();COIN=ActionArg()
    def do(self,s,p,coin):
        if not p.hand:return
        choice=Choice(p,list(p.hand)).then(HandToCoin(Choice.CARD) if coin else Discard(Choice.CARD))
        choice.choice_kind='hand_select'
        choice.title='选择一张手牌变成幸运币' if coin else '选择一张手牌弃掉'
        choice.description='选择仅自己可见；'+('变形保留原手牌位置，不算抽牌或弃牌。' if coin else '确认后触发正常弃牌效果。')
        run(s,[choice])
class EyesOfTheOldGods:play=SelectHand(CONTROLLER,True)
class EyeOccultist:play=SelectHand(CONTROLLER,False)


class GrandmotherAtBottom(TargetedAction):
    def do(self,s,p):
        for _ in range(2):
            if len(p.deck)>=p.max_deck_size:break
            c=p.card('JAIL_399t1',source=s);c.zone=Zone.DECK
            p.deck.remove(c);p.deck.insert(0,c)
class ImpHenchman:deathrattle=GrandmotherAtBottom(CONTROLLER)
class GrandmotherImp:pass


from fireplace.cards.uldum.warlock import ULD_165
class Riftcleaver(ULD_165):
    # Preserve the pinned engine's actual health/damage script, but a minion
    # with a targeted Battlecry can be played with no other legal minion.
    requirements={PlayReq.REQ_TARGET_IF_AVAILABLE:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_NONSELF_TARGET:0}


CUSTOM={'JAIL_732':VoidSoul,'JAIL_891':VoidBlast,'CATA_200':EyesOfTheOldGods,
        'CATA_490':EyeOccultist,'CORE_ULD_165':Riftcleaver,'JAIL_399':ImpHenchman,'JAIL_399t1':GrandmotherImp}
