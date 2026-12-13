"""Morchie's retained outcomes; reuse normal effects without replaying payment.

Only an actual Play arms this context. Extra outcomes use current entities and
RNG, finish deaths and suspend at human choices; no snapshot merge is attempted.
Aura loss during resolution and stacking are explicitly provisional.
"""
from fireplace.actions import GameAction,Play,TargetedAction,Choice,Give
from fireplace.cards.utils import CONTROLLER
from fireplace.game import Game
from standard_rewind_manifest import COUNTS


def active(player):
    return any(c.id=='END_036' and not c.silenced and not c.dead and
               not getattr(c,'dormant',False) for c in player.field)


def prepare_play(game,action):
    if not isinstance(action,Play):return None
    card=action._args[0]
    count=COUNTS.get(card.id,0)
    if not count or getattr(card,'silenced',False) or getattr(card,'assemble_recipe',None) or not active(card.controller):return None
    context={'card':card,'count':count}
    card._morchie_play_context=context
    return context


class ClearContext(GameAction):
    def __init__(self,context):super().__init__();self.context=context
    def do(self,s):
        card=self.context['card']
        if getattr(card,'_morchie_play_context',None) is self.context:
            card._morchie_play_context=None


class Outcome(GameAction):
    def __init__(self,actions,target):
        super().__init__();self.actions=actions;self.target=target
    def do(self,s):
        s.target=self.target
        # Bypass the wrapper, not Fireplace's POWER block or action dispatcher.
        Game.main_power(s.game,s,self.actions,self.target)


class DeathCheckpoint(GameAction):
    def do(self,s):s.game.process_deaths(force=True)


def power(game,source,actions,target,execute):
    ctx=getattr(source,'_morchie_play_context',None)
    if not ctx:return execute(source,actions,target)
    sequence=[]
    for _ in range(ctx['count']+1):
        sequence.extend([Outcome(actions,target),DeathCheckpoint()])
    return execute(source,sequence,target)


class DiscoverRewind(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('class_rewind',source=s.id)
        if not ids:return
        options=[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))]
        choice=Choice(p,options).then(Give(p,Choice.CARD))
        choice.choice_kind='discover';choice.title='米罗克：发现一张职业回溯牌'
        choice.description='可来自任意职业，不包含中立牌。11 张标准候选已接入；部分候选的生成池及规则仍受限。'
        s.game.queue_actions(s,[choice])


class Morchie:play=DiscoverRewind(CONTROLLER)
