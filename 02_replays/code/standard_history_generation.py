"""Historical source spells with strictly Standard downstream generation.

Project adapters reuse Fireplace Morph/Hit/Heal/Buff/Choice and existing pool
actions. Modern evolve tier selection follows official 32.2, not legacy Evolve.
"""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,GameAction,Choice,Play
from hearthstone.enums import Zone
from generation_pools import candidates,playable_ids
from standard_assemble_generation import RandomPool,DiscoverPool
from standard_autocast import DeathCheckpoint


def evolution_cost(cost,delta):
    available={c['cost'] for c in candidates('minion',destination='board')}
    if delta>0:
        desired=cost if cost>10 else min(10,cost+delta)
        if desired in available:return desired
        # No unsupported tier may be silently skipped: availability comes from
        # the complete catalogue, never the executable subset.
        return None
    desired=max(0,cost+delta)
    lower=[n for n in available if n<=desired]
    return max(lower) if lower else None


class StandardEvolve(TargetedAction):
    TARGET=ActionArg();DELTA=ActionArg()
    def do(self,s,c,delta):
        if c.zone!=Zone.PLAY or c.dead or c.dormant:return
        cost=evolution_cost(c.cost,delta)
        ids=playable_ids('cost_minion',cost=cost,destination='board') if cost is not None else []
        if ids:s.game.queue_actions(s,[Morph(c,s.game.random.choice(ids))])


class LegendaryMorph(TargetedAction):
    def do(self,s,c):
        ids=playable_ids('legendary',destination='board')
        if c.zone==Zone.PLAY and not c.dead and not c.dormant and ids:
            s.game.queue_actions(s,[Morph(c,s.game.random.choice(ids))])


class StormBringer:play=LegendaryMorph(FRIENDLY_MINIONS)
class Devolve:play=StandardEvolve(ENEMY_MINIONS,-1)
class Evolve:play=StandardEvolve(FRIENDLY_MINIONS,1)
class PrimordialWave:play=StandardEvolve(ENEMY_MINIONS,-1),StandardEvolve(FRIENDLY_MINIONS,1)
class Mutate:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0}
    play=StandardEvolve(TARGET,1)
class ExplosiveEvolution:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=StandardEvolve(TARGET,3)
class SerpentshrinePortal:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,3),DeathCheckpoint(),RandomPool(CONTROLLER,'cost_minion',3,summon=True)
class MaelstromPortal:play=Hit(ENEMY_MINIONS,1),DeathCheckpoint(),RandomPool(CONTROLLER,'cost_minion',1,summon=True)
class EarthenMight:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=Buff(TARGET,'GIL_586e'),Find(TARGET+ELEMENTAL)&RandomPool(CONTROLLER,'elemental')
class AmphibiousElixir:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Heal(TARGET,5),DiscoverPool(CONTROLLER,'spell')
class NaturalTalent:play=RandomPool(CONTROLLER,'naga',discount=2),RandomPool(CONTROLLER,'spell',discount=2)
class OnceUponATime:
    requirements={PlayReq.REQ_NUM_MINION_SLOTS:1}
    play=tuple(RandomPool(CONTROLLER,pool,3,summon=True) for pool in ('cost_beast','cost_dragon','cost_elemental','cost_murloc'))


MARKER='TTN_317e'
class ReflexChoice(Choice):
    def choose(self,c):
        super().choose(c)
        actions=([Buff(c,MARKER,store_card=self.source.game.turn)] if self.bonus else [])+[Give(self.player,c)]
        self.source.game.queue_actions(self.source,actions)


class ReflexDiscover(TargetedAction):
    TARGET=ActionArg();BONUS=ActionArg()
    def do(self,s,p,bonus):
        ids=playable_ids('nature',p.hero.data.card_class.name,source='TTN_317')
        if not ids:return
        choice=ReflexChoice(p,[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))])
        choice.bonus=bonus;choice.title='发现一张自然法术';choice.result_type='SPELL'
        choice.description='标准候选池受限。'+('本回合使用所选牌后，再发现一次自然法术。' if bonus else '追加发现：这张牌不会再次授予追加发现。')
        s.game.queue_actions(s,[choice])


class Reflexes:play=ReflexDiscover(CONTROLLER,True)
class ReflexMarker:
    class Hand:events=TURN_END.on(Destroy(SELF))


def prepare_reflex(action):
    if not isinstance(action,Play):return None
    card=action._args[0]
    marks=[b for b in card.buffs if b.id==MARKER and b.store_card==card.game.turn]
    return (card.controller,marks) if marks else None


class FinishReflex(GameAction):
    def __init__(self,context):super().__init__();self.player,self.marks=context
    def do(self,s):
        for marker in self.marks:
            source=marker.source
            marker.remove()
            s.game.queue_actions(source,[ReflexDiscover(self.player,False)])


SCRIPTS={'BOT_245':StormBringer,'CFM_696':Devolve,'DAL_071':Mutate,'OG_027':Evolve,
 'REV_924':PrimordialWave,'YOD_020':ExplosiveEvolution,'BT_100':SerpentshrinePortal,
 'KAR_073':MaelstromPortal,'GIL_586':EarthenMight,'WW_080':AmphibiousElixir,
 'VAC_329':NaturalTalent,'TOY_506':OnceUponATime,'TTN_317':Reflexes}
ENCHANTS={'GIL_586e':buff(2,2),MARKER:ReflexMarker}
