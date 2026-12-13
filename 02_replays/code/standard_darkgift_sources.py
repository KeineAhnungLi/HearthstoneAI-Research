"""Standard generation sources for the official ten-effect Dark Gift pool."""
from fireplace.cards.utils import *
from fireplace.actions import Choice,TargetedAction
from itertools import product
from standard_darkgift import GIFTS,eligible,grant,has_gift
from standard_darkgift_manifest import HALVES
from standard_deck_actions import PutOnTop
from standard_wallow import GiftReceived,Wallow


def run(s,a):return s.game.queue_actions(s,a)
def holding(p):return any(c.type==CardType.MINION and has_gift(c) for c in p.hand)


class GiftChoice(Choice):
    choice_kind='dark_gift'
    title='发现具有黑暗之赐的随从'
    description='每张候选已配有不同的黑暗之赐，效果列在卡文下方。随从池仅包含已实现的标准卡，候选仅你可见。'
    def choose(self,c):
        gift=getattr(c,'offered_dark_gift',None)
        super().choose(c)
        if getattr(self,'corpse_cost',0):
            from standard_foundations import spend_corpses
            spend_corpses(self.player,self.corpse_cost)
        clone=ExactCopy(None).copy(self.source,c) if self.copy_selected else None
        actions=[]
        if self.discount:actions.append(Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=self.discount))
        actions.append(PutOnTop(self.player,c) if gift=='EDR_100t8' else Give(self.player,c))
        if gift:actions.append(GiftReceived(c,gift))
        if clone:actions.append(Give(self.player,clone))
        run(self.source,actions)


def offer_gifts(s,candidates,*,enabled=True,discount=0,copy_selected=False,corpse_cost=0,description=None,choice_class=GiftChoice):
    if not candidates:return
    if enabled:
        options=[[g for g in GIFTS if eligible(c,g)] for c in candidates]
        assignments=[gs for gs in product(*options) if len(set(gs))==len(gs)]
        if not assignments:raise RuntimeError('黑暗之赐候选无法分配不同且合法的效果')
        selected=s.game.random.choice(assignments)
        for c,g in zip(candidates,selected):grant(s,c,g);c.offered_dark_gift=g
    choice=choice_class(s.controller,candidates);choice.discount=discount;choice.copy_selected=copy_selected
    choice.corpse_cost=corpse_cost
    if not enabled:
        choice.choice_kind='discover';choice.title='发现一张随从牌';choice.description='本次未满足黑暗之赐条件；选择一张随从牌。'
    if description:choice.description=description
    run(s,[choice])


class DiscoverGift(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg();COST=ActionArg()
    def __init__(self,p,pool='minion',cost=None,*,discount=0,copy_selected=False,exact_class=False):
        super().__init__(p,pool,cost);self.discount=discount;self.copy_selected=copy_selected;self.exact_class=exact_class
    def do(self,s,p,pool,cost):
        from generation_pools import playable_ids
        ids=playable_ids(pool,None if self.exact_class else p.hero.data.card_class.name,source=s.id,cost=cost)
        if not ids:return
        candidates=[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))]
        offer_gifts(s,candidates,discount=self.discount,copy_selected=self.copy_selected)


def effect(s,p,cid):
    if cid not in HALVES:return False
    actions={'EDR_102':[DiscoverGift(p,'legendary')],
             'END_013':[DiscoverGift(p,'cost_minion',1)],
             'FIR_924':[DiscoverGift(p,'demon',copy_selected=True)],
             'FIR_956':[Buff(p.hero,'LOCAL_GIFT_HERO_ATK3'),GainArmor(p.hero,6)],
             'FIR_901':[Summon(p,'FIR_901t')*2]}
    run(s,actions[cid]);return True


class IfHoldingGift(TargetedAction):
    TARGET=ActionArg();RESULT=ActionArg()
    def do(self,s,p,result):
        if holding(p):
            from standard_assemble import Effect
            run(s,[Effect(p,result)])
def extend_script(attrs,trigger,action,second):
    if trigger=='battle_gift_in_hand':
        attrs['tags'][GameTag.BATTLECRY]=True;attrs['play']=IfHoldingGift(CONTROLLER,second)


class Cremate:play=DiscoverGift(CONTROLLER,discount=2)
class Darkrider:play=Find(FRIENDLY_HAND+DRAGON)&DiscoverGift(CONTROLLER,'dragon')
class AvantGardening:play=DiscoverGift(CONTROLLER,'deathrattle')
class SmokeBomb:play=DiscoverGift(CONTROLLER,'rogue_gift')
class ShadowflameSuffusion:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,2),DiscoverGift(CONTROLLER,'warrior_minion',exact_class=True)
class GiftHandDiscount(TargetedAction):
    def do(self,s,p):run(s,[Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=2) for c in p.hand if c.type==CardType.MINION and has_gift(c)])
class OvergrownHorror:play=GiftHandDiscount(CONTROLLER)
class BurningBlade:
    def play(s):return [Buff(s,'LOCAL_GIFT_WEAPON_ATK3')] if holding(s.controller) else []


class EnemyDeckGift(TargetedAction):
    TARGET=ActionArg();WITH_GIFT=ActionArg()
    def do(self,s,p,with_gift):
        pool=list({(c.id,getattr(c,'assemble_recipe',None)):c for c in p.opponent.deck if c.type==CardType.MINION}.values())
        offers=[ExactCopy(None).copy(s,c) for c in s.game.random.sample(pool,min(3,len(pool)))]
        offer_gifts(s,offers,enabled=with_gift,description='复制对方牌库中的一张随从，原牌不移出牌库。'+('连击已生效：候选具有不同的黑暗之赐。' if with_gift else '连击未生效：本次不附加黑暗之赐。'))
class NightmareFuel:
    play=EnemyDeckGift(CONTROLLER,False)
    combo=EnemyDeckGift(CONTROLLER,True)


class CorpseGift(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('undead',p.hero.data.card_class.name,source=s.id)
        offers=[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))]
        enabled=getattr(p,'corpses',0)>=2
        offer_gifts(s,offers,enabled=enabled,corpse_cost=2 if enabled else 0)
class RiteOfAtrocity:play=CorpseGift(CONTROLLER)

CUSTOM={'FIR_900':Cremate,'EDR_456':Darkrider,'EDR_488':AvantGardening,'FIR_920':SmokeBomb,
 'FIR_939':ShadowflameSuffusion,'EDR_654':OvergrownHorror,'FIR_922':BurningBlade,
 'EDR_528':NightmareFuel,'EDR_811':RiteOfAtrocity,'EDR_487':Wallow}
ENCHANTS={'LOCAL_GIFT_HERO_ATK3':buff(atk=3,tag_one_turn_effect=True),'LOCAL_GIFT_WEAPON_ATK3':buff(atk=3)}
