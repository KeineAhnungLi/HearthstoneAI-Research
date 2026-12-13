"""Repeat a played spell's effects, preserving targets and human choices.

Uses Fireplace's unchanged Play/payment/event path. Project continuation actions
repeat only spell text; no extra hand play, random retarget or automated choice.
Tyrande refreshes to three (user-confirmed). Death timing / cross-provider
stacking remain explicitly provisional pending a matching client trace.
"""
from fireplace.cards.utils import *
from fireplace.actions import GameAction,TargetedAction,Choice,Play
from hearthstone.enums import SpellSchool,CardClass

SCHOOLS={int(x) for x in (SpellSchool.ARCANE,SpellSchool.FIRE,SpellSchool.FROST,
                         SpellSchool.NATURE,SpellSchool.HOLY,SpellSchool.SHADOW,SpellSchool.FEL)}
MARKER='LOCAL_SPELL_CAST_TWICE'


def run(s,a):return s.game.queue_actions(s,a)


class ArmRepeats(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg()
    def do(self,s,p,kind):
        if kind=='tyrande':p.tyrande_remaining=3
        elif kind=='schools':p.repeat_schools=set(SCHOOLS)
        else:raise ValueError(kind)


class ArchitectDiscover(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('big_spell',CardClass(p.hero.card_class).name,source='JAIL_123')
        cs=[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))]
        if not cs:return
        for c in cs:run(s,[Buff(c,MARKER)])
        choice=Choice(p,cs).then(Give(p,Choice.CARD))
        choice.choice_kind='discover';choice.title='越狱构造师：选择一张法术'
        choice.description='仅已实现的当前标准、符合职业的 5 费以上法术；选中的牌使用时施放两次。候选池受限。'
        run(s,[choice])


def effect(s,p,cid):
    if cid=='EDR_464':run(s,[ArmRepeats(p,'tyrande')])
    elif cid=='BE_337':run(s,[ArmRepeats(p,'schools')])
    elif cid=='JAIL_123':run(s,[ArchitectDiscover(p)])
    else:return False
    return True


def prepare_play(game,action):
    """Reserve once before the original Play, including countered plays.

    Context is per invocation/card, never on the shared upstream action script.
    The played spell's mode is captured before Play updates combo/hand edges.
    """
    if not isinstance(action,Play):return None
    card,target,index,choose=action._args
    if card.type!=CardType.SPELL:return None
    p=card.controller;extra=0
    if getattr(p,'tyrande_remaining',0)>0:
        p.tyrande_remaining-=1;extra+=1
    school=int(card.data.spell_school or 0)
    remaining=getattr(p,'repeat_schools',set())
    if school in remaining:
        remaining.remove(school);extra+=1
    if any(b.id==MARKER for b in card.buffs):extra+=1
    if not extra:return None
    variant=choose or card
    mode='combo' if variant.has_combo and p.combo else 'play'
    if card in (p.hand[0],p.hand[-1]) and card.get_actions('outcast'):mode='outcast'
    context={'card':card,'variant':variant,'mode':mode,'extra':extra,'used':False}
    card._repeat_play_context=context
    return context


class ClearPlayContext(GameAction):
    def __init__(self,context):super().__init__();self.context=context
    def do(self,s):
        card=self.context['card']
        if getattr(card,'_repeat_play_context',None) is self.context:
            card._repeat_play_context=None


class SpellPass(GameAction):
    def __init__(self,context,target,first=None):
        super().__init__();self.context=context;self.target=target;self.first=first
    def do(self,s):
        ctx=self.context;card=ctx['card'];variant=ctx['variant']
        # Same entity and remembered target. Dying minions remain until the
        # group's death checkpoint; no fallback to a different enemy.
        card.target=self.target
        actions=self.first if self.first is not None else variant.get_actions(ctx['mode'])
        s.game.main_power(card,actions,self.target)
        if self.first is None:
            if card.twinspell:run(card,[Give(card.controller,card.twinspell_copy)])
            if card.overload:run(card,[Overload(card.controller,card.overload)])


class FinishRepeats(GameAction):
    def do(self,s):
        s.game._repeat_death_holds-=1
        if not s.game._repeat_death_holds:s.game.process_deaths()


def repeat_power(game,source,actions,target,execute,leaf=None):
    ctx=getattr(source,'_repeat_play_context',None)
    if not ctx or ctx['used']:return (leaf or execute)(source,actions,target)
    ctx['used']=True
    game._repeat_death_holds=getattr(game,'_repeat_death_holds',0)+1
    sequence=[SpellPass(ctx,target,actions)]+[SpellPass(ctx,target) for _ in range(ctx['extra'])]+[FinishRepeats()]
    try:return execute(source,sequence,target)
    except Exception:
        # No leaked hold when an action raises (including game completion).
        if getattr(game,'_repeat_death_holds',0):game._repeat_death_holds-=1
        raise


def public(p):
    return {'tyrandeRemaining':getattr(p,'tyrande_remaining',0),
            'schools':[SpellSchool(n).name for n in sorted(getattr(p,'repeat_schools',set()))]}


class RepeatMarker:pass
ENCHANTS={MARKER:RepeatMarker}
