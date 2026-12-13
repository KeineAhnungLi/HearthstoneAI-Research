"""Explicit standard adapters; deck discovery preserves the selected entity."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Shuffle,Morph
from standard_darkgift_sources import GiftChoice,offer_gifts
from standard_darkgift import grant


class ShamanSpell(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('shaman_spell')
        if ids:s.game.queue_actions(s,[Give(p,s.game.random.choice(ids))])


class Apprentice:play=ShamanSpell(CONTROLLER)


class DeckGiftChoice(GiftChoice):
    def choose(self,c):
        if c not in self.cards:return super().choose(c)
        original=c.deck_original;gift=c.offered_dark_gift
        # Previews never change cards still in the deck. Only the selected
        # original receives the gift; Give/PutOnTop then moves that same entity.
        grant(self.source,original,gift);original.offered_dark_gift=gift
        if gift!='EDR_100t8' and len(self.player.hand)>=self.player.max_hand_size:
            from standard_offboard import destroy_offboard
            destroy_offboard(self.source,original)
        self.cards[self.cards.index(c)]=original
        return super().choose(original)


class DiscoverDeckGift(TargetedAction):
    def do(self,s,p):
        pool=list({(c.id,getattr(c,'assemble_recipe',None)):c for c in p.deck if c.type==CardType.MINION}.values())
        offers=[]
        for original in s.game.random.sample(pool,min(3,len(pool))):
            c=ExactCopy(None).copy(s,original);c.deck_original=original;offers.append(c)
        offer_gifts(s,offers,choice_class=DeckGiftChoice,
            description='从你的牌库选择一张随从，获得展示的黑暗之赐。移动原牌，不是抽牌；甜美梦境会将其置于牌库顶。')


class Xavius:play=DiscoverDeckGift(CONTROLLER)


def identity(c):
    return c.id,getattr(c,'assemble_recipe',None)


class ShuffleMatchingHandCard(Shuffle):
    TARGET=ActionArg();CARD=CardArg()
    def do(self,s,p,cards):
        for c in cards:
            if c.zone!=Zone.HAND or c.controller is not p:continue
            if len(p.deck)>=p.max_deck_size:continue
            # The pinned engine only clears buffs on leaving PLAY. This move
            # goes backwards from HAND to DECK (official 12.0 zone rules).
            # Copy the base recipe, never ExactCopy its temporary enchantments.
            if c.type==CardType.MINION:
                from standard_hand_entry import reset_minion_base
                reset_minion_base(c)
            else:
                fresh=Copy(None).copy(c,c)
                c.clear_buffs();c.cost=fresh._cost
            super().do(s,p,[c])


class MatchOpponentHand(TargetedAction):
    def do(self,s,p):
        own={identity(c) for c in p.hand}
        eligible=[c for c in p.opponent.hand if identity(c) in own]
        if eligible:
            s.game.queue_actions(s,[ShuffleMatchingHandCard(p.opponent,s.game.random.choice(eligible))])


class Assailant:play=MatchOpponentHand(CONTROLLER)


class DemonForm:
    # These fields are explicitly preserved by the upstream ExactCopy helper.
    atk=lambda self,i:self._xatk
    max_health=lambda self,i:self._xhealth
    cost=lambda self,i:self._xcost


class TransformHandDemon(TargetedAction):
    def do(self,s,c):
        if c.zone!=Zone.HAND or c.controller is not s.controller:return
        from generation_pools import playable_ids
        from standard_hand_entry import suppress
        pool=playable_ids('demon')
        if not pool:return
        p=c.controller;index=p.hand.index(c)
        stats=(c.atk,c.max_health,c.cost)
        demon=p.card(s.game.random.choice(pool),source=s)
        marker=p.card('LOCAL_ALARASHI_FORM',source=s)
        marker.source=s
        marker._xatk,marker._xhealth,marker._xcost=stats
        marker.apply(demon)
        # A replacement is not a newly acquired hand card. Morph's legacy
        # one-based position also needs correcting after it removes the old card.
        with suppress(s.game):Morph(c,demon).do(s,c,demon)
        p.hand.remove(demon);p.hand.insert(index,demon);demon._summon_index=None
        # Preserve arrival provenance for effects observing this turn's hand,
        # while dropping the old card's keywords, recipe and non-stat buffs.
        for attr in ('hand_entry_turn','hand_entry_owner','hand_entry_origin'):
            if hasattr(c,attr):setattr(demon,attr,getattr(c,attr))


class TransformHand(TargetedAction):
    def do(self,s,p):
        s.game.queue_actions(s,[TransformHandDemon(c) for c in list(p.hand) if c.type==CardType.MINION])


class Alarashi:play=TransformHand(CONTROLLER)


CUSTOM={'CORE_GIL_531':Apprentice,'EDR_856':Xavius,'EDR_524':Assailant,'EDR_493':Alarashi}
ENCHANTS={'LOCAL_ALARASHI_FORM':DemonForm}
