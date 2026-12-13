"""Grant notifications are distinct from previews and copied enchantments."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_darkgift import grant,ENCHANT_IDS
from standard_deck_actions import PutOnTop


def reset_backwards(c,keep_gifts=False):
    saved=[b for b in c.buffs if b.id in ENCHANT_IDS.values()] if keep_gifts else []
    shield=c.divine_shield and any(b.id==ENCHANT_IDS['EDR_100t13'] for b in saved)
    reborn=c.reborn and any(b.id==ENCHANT_IDS['EDR_100t9'] for b in saved)
    c.clear_buffs()
    fresh=c.controller.card(c.id)
    for name in c.silenceable_attributes:setattr(c,name,getattr(fresh,name))
    c.atk=fresh.atk;c.max_health=fresh.max_health;c.cost=fresh.cost
    c.damage=0;c.silenced=False;c.additional_deathrattles=[]
    for b in saved:b.apply(c)
    c.divine_shield=shield;c.reborn=reborn


class GiftReceived(TargetedAction):
    TARGET=ActionArg();GIFT=ActionArg()
    def do(self,s,c,gift):
        if c.zone not in (Zone.HAND,Zone.DECK,Zone.PLAY):return
        p=c.controller
        watchers=sorted([w for w in list(p.hand)+list(p.deck) if w.id=='EDR_487' and w is not c],key=lambda w:w.entity_id)
        for w in watchers:
            # This is a copy of a gift, not a new grant notification. Multiple
            # Wallows must receive one each, without recursively feeding back.
            grant(s,w,gift)
            if gift=='EDR_100t8':
                if w.zone==Zone.HAND:reset_backwards(w,keep_gifts=True)
                w._wallow_sweet_dreams=True
                try:s.game.queue_actions(s,[PutOnTop(p,w)])
                finally:w._wallow_sweet_dreams=False


class Wallow:pass
