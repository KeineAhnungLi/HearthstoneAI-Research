"""Dark Gift enchantments and eligibility, independently of card generation."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,ExtraBattlecry
from standard_darkgift_manifest import GIFTS,ENCHANT_IDS


def run(s,a):return s.game.queue_actions(s,a)
def gifts(c):return [g for b in c.buffs for g,e in ENCHANT_IDS.items() if b.id==e]
def has_gift(c,g=None):return g in gifts(c) if g else bool(gifts(c))


def eligible(c,g):
    if c.type!=CardType.MINION:return False
    if g not in GIFTS:return False
    if g=='EDR_100t':return not c.lifesteal
    if g=='EDR_100t1':return not c.cant_be_targeted_by_abilities
    if g=='EDR_100t2':return c.atk>=3
    if g=='EDR_100t3':return not c.taunt
    if g=='EDR_100t6':return c.atk>0 and not c.charge
    if g=='EDR_100t7':return bool(c.has_battlecry)
    if g=='EDR_100t9':return not c.reborn
    if g=='EDR_100t13':return not c.divine_shield and not c.windfury and not c.mega_windfury
    return True


def grant(s,c,g):
    if g not in GIFTS or c.type!=CardType.MINION:raise ValueError('不合法的黑暗之赐')
    run(s,[Buff(c,ENCHANT_IDS[g])])
    # These two keywords are mutable consumed flags in the pinned engine,
    # so keeping them on an aura would incorrectly refresh them after use.
    if g=='EDR_100t9':run(s,[GiveReborn(c)])
    if g=='EDR_100t13':run(s,[GiveDivineShield(c)])
    return c


def text(c):
    from fireplace import cards
    return ' '.join('<b>黑暗之赐 · '+cards.db[g].name+'：</b>'+cards.db[g].description for g in gifts(c))


def public(c):
    from fireplace import cards
    return [{'id':g,'name':cards.db[g].name,'text':cards.db[g].description} for g in gifts(c)]


def double_battlecry(c):
    return c.has_battlecry and not getattr(c,'silenced',False) and has_gift(c,'EDR_100t7')


def prepare_battlecry(event):
    if isinstance(event,ExtraBattlecry) or getattr(event,'_darkgift_prepared',False):return
    event._darkgift_prepared=True
    original=event.has_extra_battlecries
    event.has_extra_battlecries=lambda player,card:original(player,card) or double_battlecry(card)


def reborn_copy(s,c):
    # 31.6.1: this replacement is consumed, even if ordinary Reborn is
    # granted later. Store it on the enchant so ExactCopy preserves that fact.
    marker=ENCHANT_IDS['EDR_100t9']
    if not any(b.id==marker and getattr(b,'store_card',0)!=1 for b in c.buffs):return None
    clone=ExactCopy(None).copy(s,c)
    for b in clone.buffs:
        if b.id==marker:b.store_card=1
    clone.reborn=False;clone.damage=0
    return clone


class LivingNightmareCopy(TargetedAction):
    def do(self,s,c):
        if c.zone!=Zone.PLAY or c.dead or c.silenced:return
        clone=ExactCopy(None).copy(c,c);clone.damage=0
        run(c,[Buff(clone,'LOCAL_DARKGIFT_22'),Summon(c.controller,clone)])
class LivingNightmare:events=Play(CONTROLLER,OWNER).on(LivingNightmareCopy(OWNER))
class TwoTwo:atk=SET(2);max_health=SET(2)
class ShortClaws:
    atk=lambda self,i:i-2
    cost=lambda self,i:i-2

ENCHANTS={
 'EDR_100te':buff(atk=3,lifesteal=True),
 'EDR_100t1e':buff(atk=2,health=2,cant_be_targeted_by_spells=True,cant_be_targeted_by_hero_powers=True),
 'EDR_100t2e':ShortClaws,'EDR_100t3e':buff(health=4,taunt=True),
 'EDR_100t5e':LivingNightmare,'EDR_100t6e':buff(charge=True),'EDR_100t7e':buff(),
 'EDR_100t8e1':buff(atk=4,health=5),'EDR_100t9e':buff(),
 'EDR_100t13e':buff(windfury=True),'LOCAL_DARKGIFT_22':TwoTwo,
}
