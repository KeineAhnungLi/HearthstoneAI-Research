"""Standard spells sharing generation, immutable death records and choices."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from standard_assemble_generation import RandomPool
from standard_foundations import spend_corpses
from standard_resurrection import records,restore


def run(s,a):return s.game.queue_actions(s,a)


class ForestsGift:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0}
    def play(s):
        n=len(s.controller.field)
        return [Buff(s.target,'LOCAL_FOREST_GIFT',atk=n,max_health=n)]


class SpewFlame:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,4),Buff(FRIENDLY_MINIONS+ELEMENTAL,'LOCAL_ASM_11')


class SilvermoonPortal:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=Buff(TARGET,'LOCAL_ASM_22'),RandomPool(CONTROLLER,'cost_minion',2,summon=True)


class SummonFrozen(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('cost_minion',cost=5,destination='board')
        if ids:run(s,[Summon(p,s.game.random.choice(ids)).then(Freeze(Summon.CARD))])
class ChillingOmen:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_ENEMY_TARGET:0}
    play=Freeze(TARGET),SummonFrozen(CONTROLLER)


class EtherealFire:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,3),RandomPool(CONTROLLER,'cost_minion',3,summon=True)
class BurglarsTools:play=RandomPool(CONTROLLER,'cost_spell',4,discount=2)*2


class HandAttackIfNoMinions(TargetedAction):
    def do(self,s,p):
        if not any(c.type==CardType.MINION for c in p.deck):run(s,[Buff(FRIENDLY_HAND+MINION,'LOCAL_HAND_ATTACK4')])
class LastingLegacy:play=Buff(FRIENDLY_HERO,'LOCAL_HERO_ATTACK4_TURN'),HandAttackIfNoMinions(CONTROLLER)


class Donations(TargetedAction):
    def do(self,s,p):
        for entry in records(p):
            if entry.turn==s.game.turn:
                c=restore(s,entry);run(s,[Buff(c,'LOCAL_C6_33'),Give(p,c)])
class Donation:play=Donations(CONTROLLER)


class CorpseFarm(TargetedAction):
    def do(self,s,p):
        n=min(8,getattr(p,'corpses',0))
        if n:spend_corpses(p,n)
        run(s,[RandomPool(p,'cost_minion',n,summon=True)])
class SicklyGrimewalkerFarm:play=CorpseFarm(CONTROLLER)


class DeadDragonChoice(TargetedAction):
    def do(self,s,p):
        unique={r.identity:r for r in records(p) if Race.DRAGON in r.races or Race.ALL in r.races}
        pool=list(unique.values())
        if not pool:return
        choices=[restore(s,r) for r in s.game.random.sample(pool,min(3,len(pool)))]
        choice=Choice(p,choices).then(Summon(p,Choice.CARD))
        choice.choice_kind='resurrect';choice.title='屈从疯狂：选择复活的龙'
        choice.description='从本局己方死亡的龙中选择一个并重新召唤；保留拼装配方，清除战场附魔。'
        run(s,[choice])
class SuccumbToMadness:play=DeadDragonChoice(CONTROLLER)


class StarSurge:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    def play(s):return [Hit(s.target,1+len(records(s.controller)))]


class CorpseDiscoveryChoice(Choice):
    def choose(self,c):
        offered=list(self.cards)
        super().choose(c)
        if self.keep_all:
            if spend_corpses(self.player,5):run(self.source,[Give(self.player,x) for x in [c]+[x for x in offered if x is not c]])
            else:run(self.source,[Give(self.player,c)])
        else:
            run(self.source,[Give(self.player,c)])
            if spend_corpses(self.player,5):run(self.source,[Summon(self.player,Copy(None).copy(self.source,c))])
class CorpseDiscovery(TargetedAction):
    TARGET=ActionArg();KEEP_ALL=ActionArg()
    def do(self,s,p,keep_all):
        from generation_pools import playable_ids
        ids=playable_ids('undead' if keep_all else 'cost_minion',p.hero.data.card_class.name,cost=None if keep_all else 5)
        if not ids:return
        choices=[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))]
        choice=CorpseDiscoveryChoice(p,choices);choice.keep_all=keep_all
        run(s,[choice])
class BloodClone:play=CorpseDiscovery(CONTROLLER,False)
class Paleomancy:play=CorpseDiscovery(CONTROLLER,True)


class CopyDeckChoice(TargetedAction):
    TARGET=ActionArg();ENEMY=ActionArg()
    def do(self,s,p,enemy):
        owner=p.opponent if enemy else p
        pool=list({(c.id,getattr(c,'assemble_recipe',None)):c for c in owner.deck}.values())
        if not pool:return
        offers=[ExactCopy(None).copy(s,c) for c in s.game.random.sample(pool,min(3,len(pool)))]
        choice=Choice(p,offers).then(Give(p,Choice.CARD))
        choice.choice_kind='deck_copy';choice.title='纠缠宿命：'+('对方' if enemy else '己方')+'牌库'
        choice.description='获取所选卡牌的复制，原牌仍留在牌库中。'+('这是第二次选择。' if enemy else '随后从对方牌库再选一张。')
        run(s,[choice])
class EntangledFate:play=CopyDeckChoice(CONTROLLER,False),CopyDeckChoice(CONTROLLER,True)


CUSTOM={'CATA_138':ForestsGift,'DINO_406':SpewFlame,'CORE_KAR_077':SilvermoonPortal,
 'BE_201':ChillingOmen,'BE_854':EtherealFire,'JAIL_706':BurglarsTools,'TIME_449':LastingLegacy,
 'MEND_805':Donation,'CORE_WW_374':SicklyGrimewalkerFarm,'EDR_455':SuccumbToMadness,
 'EDR_941':StarSurge,'JAIL_451':BloodClone,'TLC_434':Paleomancy,'TIME_432':EntangledFate}
ENCHANTS={'LOCAL_HERO_ATTACK4_TURN':buff(atk=4,tag_one_turn_effect=True),'LOCAL_HAND_ATTACK4':buff(atk=4),'LOCAL_FOREST_GIFT':buff()}
