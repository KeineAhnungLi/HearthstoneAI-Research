"""Kindred checks the controller's previous own turn, never current board state."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from fireplace.dsl.lazynum import LazyNum
from hearthstone.enums import SpellSchool,Race,CardType,Zone

from standard_kindred_manifest import ALL,TOKENS
def begin_turn(p):
    p.kindred_previous=getattr(p,'kindred_current',{'races':set(),'schools':set()})
    p.kindred_current={'races':set(),'schools':set()}
def played(card):
    p=card.controller
    if not hasattr(p,'kindred_current'):p.kindred_current={'races':set(),'schools':set()}
    if card.type==CardType.MINION:p.kindred_current['races'].update(r for r in card.races if r not in (Race.INVALID,))
    elif card.type==CardType.SPELL and card.data.tags.get(GameTag.SPELL_SCHOOL,0):p.kindred_current['schools'].add(card.data.tags.get(GameTag.SPELL_SCHOOL,0))
def active(card):
    prev=getattr(card.controller,'kindred_previous',{'races':set(),'schools':set()})
    if card.type==CardType.MINION:
        races=set(card.races)-{Race.INVALID}
        return bool(races and prev['races'] and (races&prev['races'] or Race.ALL in races or Race.ALL in prev['races']))
    return card.type==CardType.SPELL and bool(card.data.tags.get(GameTag.SPELL_SCHOOL,0) and card.data.tags.get(GameTag.SPELL_SCHOOL,0) in prev['schools'])
class Discount(LazyNum):
    def evaluate(self,source):return -2 if active(source) else 0
def run(source,actions):source.game.queue_actions(source,actions)
def draw_matching(source,predicate,discount=0):
    p=source.controller;pool=[c for c in p.deck if predicate(c)]
    if not pool:return
    c=source.game.random.choice(pool);run(source,[Draw(p,c)])
    if c.zone==Zone.HAND and discount:
        if discount=='zero':run(source,[Buff(c,'LOCAL_KINDRED_ZERO')])
        else:run(source,[Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=discount)])
class KindredEffect(TargetedAction):
    def do(self,s,p):
        yes=active(s);enemy=[c for c in p.opponent.field if not c.dormant];cid=s.id
        if cid=='DINO_404':
            if yes:run(s,[Buff(FRIENDLY_MINIONS-SELF,'LOCAL_KINDRED_RUSH')])
        elif cid in {'TLC_226','DINO_435'}:
            if yes:run(s,[Summon(p,ExactCopy(SELF))])
        elif cid=='TLC_519':run(s,[Summon(p,'TLC_519t')*(2 if yes else 1)])
        elif cid=='DINO_413':
            targets=s.game.random.sample(enemy,min(2,len(enemy)))
            for c in targets:
                run(s,[Hit(c,2)])
                if yes:run(s,[Freeze(c)])
        elif cid=='TLC_429':
            if yes:run(s,[Summon(p,'TLC_429t')*2])
        elif cid=='TLC_432':draw_matching(s,lambda c:c.type==CardType.MINION and c.cost<=3 and c.has_deathrattle,'zero' if yes else 0)
        elif cid=='TLC_440':run(s,[Hit(s.target,4),Draw(p)*(2 if yes else 1)])
        elif cid=='TLC_447':
            run(s,[Destroy(s.target)])
            if yes:run(s,[Hit(ALL_MINIONS,2)])
        elif cid=='TLC_463':run(s,[Discard(RANDOM(ENEMY_HAND if yes else FRIENDLY_HAND))])
        elif cid=='TLC_903':
            if yes:run(s,[Buff(p.hero,'LOCAL_KINDRED_HERO5')])
        elif cid=='TLC_454':
            if enemy:
                value=(max if yes else min)(c.atk for c in enemy)
                run(s,[Destroy(s.game.random.choice([c for c in enemy if c.atk==value]))])
        elif cid=='TLC_829':
            if s.target:
                atk,hp=s.target.atk,s.target.health;run(s,[Destroy(s.target)])
                if yes:run(s,[Buff(s,'LOCAL_KINDRED_STATS',atk=atk,max_health=hp)])
        elif cid=='TLC_600':run(s,[Hit(s.target,5),GainArmor(p.hero,5)])
        elif cid=='TLC_243':
            if yes:run(s,[Buff(s,'LOCAL_KINDRED_IMMUNE')])
        elif cid=='TLC_236':
            for cost in range(1,5):draw_matching(s,lambda c:c.type==CardType.MINION and c.cost==cost,1 if yes else 0)
        else:raise ValueError(cid)
class Default:play=KindredEffect(CONTROLLER)
class SpellDraw(TargetedAction):
    def do(self,s,p):draw_matching(s,lambda c:c.type==CardType.SPELL)
class Librarian(Default):deathrattle=SpellDraw(CONTROLLER)
class Ambush(Default):requirements={PlayReq.REQ_NUM_MINION_SLOTS:1}
class Slumber(Default):requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
class Fumes(Default):requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_ENEMY_TARGET:0}
class Devilsaur(Default):requirements={PlayReq.REQ_TARGET_IF_AVAILABLE:0,PlayReq.REQ_MINION_TARGET:0}
class Cloud(Default):
    requirements={PlayReq.REQ_TARGET_IF_AVAILABLE:0}
    cost_mod=Discount()
class Sunbloom:
    play=Draw(CONTROLLER)*2
    cost_mod=Discount()
class Wing:cost_mod=Discount()
class Zero:cost=SET(0)
ENCHANTS={'LOCAL_KINDRED_RUSH':buff(rush=True),'LOCAL_KINDRED_ZERO':Zero,'LOCAL_KINDRED_STATS':buff(0,0),'LOCAL_KINDRED_HERO5':buff(atk=5),'LOCAL_KINDRED_IMMUNE':buff(immune=True)}
# Temporary effects are removed at the end of this turn, including off-turn copies.
ENCHANTS['LOCAL_KINDRED_HERO5'].events=TURN_END.on(Destroy(SELF))
ENCHANTS['LOCAL_KINDRED_IMMUNE'].events=TURN_END.on(Destroy(SELF))
CUSTOM={cid:Default for cid in ALL}
CUSTOM.update({'TLC_226':Librarian,'TLC_519':Ambush,'TLC_440':Slumber,'TLC_447':Fumes,'TLC_829':Devilsaur,'TLC_600':Cloud,'TLC_816':Sunbloom,'TLC_366':Wing})
