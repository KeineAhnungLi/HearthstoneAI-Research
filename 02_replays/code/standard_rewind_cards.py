"""Modern Rewind effects using existing Fireplace actions and standard pools."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_combat import living,AttackRandomEnemy
from standard_autocast import AutoCastSpell
from standard_darkgift_sources import DiscoverGift
from standard_kindred import active


def ids(pool,s,hero=None,cost=None,destination='hand'):
    from generation_pools import playable_ids
    return playable_ids(pool,hero,source=s.id,cost=cost,destination=destination)


class RandomGenerate(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg();DISCOUNT=ActionArg();HEAL=ActionArg();OWN_CLASS=ActionArg()
    def do(self,s,p,pool,discount,heal,own_class):
        options=ids(pool,s,p.hero.data.card_class.name if own_class else None)
        if not options:return
        c=p.card(s.game.random.choice(options),source=s)
        actions=[]
        if discount:actions.append(Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=discount))
        actions.append(Give(p,c))
        if heal:actions.append(Heal(p.hero,c.data.cost))
        s.game.queue_actions(s,actions)


class DrawAndBuff(TargetedAction):
    def do(self,s,p):
        options=[c for c in p.deck if c.type==CardType.MINION]
        if not options:return
        c=s.game.random.choice(options)
        s.game.queue_actions(s,[Draw(p,c),Buff(c,'TIME_003e')])


class SilenceDestroy(TargetedAction):
    def do(self,s,p):
        options=[c for c in p.opponent.field if living(c)]
        if options:
            c=s.game.random.choice(options);s.game.queue_actions(s,[Silence(c),Destroy(c)])


class TwoEnemies(TargetedAction):
    def do(self,s,p):
        options=[c for c in p.opponent.characters if not c.dead and not getattr(c,'dormant',False)]
        s.game.queue_actions(s,[Hit(c,4) for c in s.game.random.sample(options,min(2,len(options)))])


class EquipRandom(TargetedAction):
    TARGET=ActionArg();BUFF=ActionArg()
    def do(self,s,p,bonus):
        options=ids('weapon',s)
        if not options:return
        c=p.card(s.game.random.choice(options),source=s)
        actions=[Summon(p,c)]
        if bonus:actions.append(Buff(c,'LOCAL_ASM_11'))
        s.game.queue_actions(s,actions)


class RandomSummon(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg()
    def do(self,s,p,pool):
        if len(p.field)>=7:return
        options=ids(pool,s,destination='board')
        if options:s.game.queue_actions(s,[Summon(p,s.game.random.choice(options))])


class BudgetSummon(TargetedAction):
    TARGET=ActionArg();BUDGET=ActionArg()
    def do(self,s,p,budget):
        if budget<=0 or len(p.field)>=7:return
        options=ids('budget_minion',s,cost=budget,destination='board')
        if not options:return
        c=p.card(s.game.random.choice(options),source=s)
        s.game.queue_actions(s,[Summon(p,c),BudgetSummon(p,budget-c.data.cost)])


class CastNature(TargetedAction):
    def do(self,s,p):
        options=ids('nature',s)
        if options:s.game.queue_actions(s,[AutoCastSpell(p.card(s.game.random.choice(options),source=s))])


class Shade(TargetedAction):
    def do(self,s,p):
        if len(p.field)>=7:return
        from standard_taunts import BONUSES
        c=p.card('TIME_610t2',source=s)
        for key in s.game.random.sample(BONUSES,2):
            if key=='elusive':c.cant_be_targeted_by_abilities=c.cant_be_targeted_by_hero_powers=True
            else:setattr(c,key,True)
        s.game.queue_actions(s,[Summon(p,c)])


class Wormhole(TargetedAction):
    def do(self,s,p):
        if len(p.field)>=7:return
        options=ids('cost_beast',s,cost=3,destination='board')
        if options:
            c=p.card(s.game.random.choice(options),source=s)
            s.game.queue_actions(s,[Summon(p,c),AttackRandomEnemy(c,False)])


class Portal:play=RandomGenerate(CONTROLLER,'minion',3,False,False)
class Knives:play=Hit(RANDOM_ENEMY_CHARACTER,2)*3
class Vanguard:play=DrawAndBuff(CONTROLLER)
class Doom:play=Discard(RANDOM(FRIENDLY_HAND)),Discard(RANDOM(ENEMY_HAND))
class Mend:play=RandomGenerate(CONTROLLER,'holy',0,True,False)*2
class Cease:play=SilenceDestroy(CONTROLLER)
class Worm:play=Wormhole(CONTROLLER)
class Broadcaster:play=EquipRandom(CONTROLLER,True),EquipRandom(OPPONENT,False)
class Rift:play=TwoEnemies(CONTROLLER)
class Wizard:play=RandomGenerate(CONTROLLER,'spell',0,False,True)*2
class Multiverse:play=BudgetSummon(CONTROLLER,12)
class Regenerator:play=CastNature(CONTROLLER)*2
class Shadows:play=Shade(CONTROLLER)*4
class Sweeper:play=Hit(RANDOM_ENEMY_CHARACTER,7)
class Clocksworth:play=RandomSummon(CONTROLLER,'legendary')*2
class Raptor:
    def play(s):return [DiscoverGift(CONTROLLER,'beast',discount=1 if active(s) else 0)]
class Machine:deathrattle=RandomGenerate(CONTROLLER,'rewind',0,False,False)


def effect(s,p,cid):
    if cid!='TIME_035':return False
    s.game.queue_actions(s,[RandomGenerate(p,'rewind',0,False,False)]);return True


CUSTOM={'TIME_000':Portal,'TIME_001':Knives,'TIME_003':Vanguard,'TIME_008':Doom,'TIME_018':Mend,
 'TIME_433':Cease,'TIME_602':Worm,'TIME_034':Broadcaster,'TIME_441':Rift,'TIME_002':Wizard,
 'TIME_014':Multiverse,'TIME_033':Regenerator,'TIME_610':Shadows,'TIME_004':Sweeper,
 'TIME_038':Clocksworth,'CORE_EDR_004_2026':Raptor,'TIME_035':Machine}
ENCHANTS={'TIME_003e':buff(2,2)}
from standard_morchie import Morchie
CUSTOM['END_036']=Morchie
