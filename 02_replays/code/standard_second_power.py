"""A second power with independent exhaustion and corpse payment.

Retains Fireplace Activate/PlayHeroPower, targeting, inspire and event identity.
Only zone ownership, payment and public UI integration need project adapters.
"""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from fireplace.card import PlayableCard
from hearthstone.enums import Zone,CardClass
from standard_taunts import StandardHeroPower

POWER='JAIL_446hp'


def secondary(p):
    c=getattr(p,'secondary_hero_power',None)
    return c if c and c.zone==Zone.PLAY else None


def powers(p):return [c for c in (p.hero.power,secondary(p)) if c]


class SecondaryHeroPower(StandardHeroPower):
    def _set_zone(self,zone):
        # HeroPower._set_zone owns the PRIMARY slot and would destroy it.
        # Keep all ordinary card-zone bookkeeping without changing that slot.
        PlayableCard._set_zone(self,zone)


class GrantSecondPower(TargetedAction):
    def do(self,s,p):
        old=secondary(p)
        if old:old.zone=Zone.REMOVEDFROMGAME
        c=p.card(POWER,source=s);c.zone=Zone.PLAY;p.secondary_hero_power=c


class VampyrsKiss:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    activate=Buff(TARGET,'JAIL_446hpe6')


def effect(s,p,cid):
    if cid!='JAIL_446':return False
    s.game.queue_actions(s,[GrantSecondPower(p)]);return True


def reset_turn(p):
    c=secondary(p)
    if c:c.activations_this_turn=c.additional_activations_this_turn=0


def corpse_visible(p,viewer=None):
    """Do not disclose an opponent's hidden Death Knight card via the counter."""
    visible=[p.hero,p.hero.power,secondary(p),p.weapon,*p.field]
    if viewer is None or viewer==p.entity_id:visible.extend([*p.hand,*p.secrets])
    return any(c and CardClass(c.card_class)==CardClass.DEATHKNIGHT for c in visible)


class BloodDrink:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=Hit(TARGET,3),RefreshHeroPower(FRIENDLY_HERO_POWER)


CUSTOM={POWER:VampyrsKiss,'JAIL_446hpe6':buff(atk=3),'JAIL_441':BloodDrink}
