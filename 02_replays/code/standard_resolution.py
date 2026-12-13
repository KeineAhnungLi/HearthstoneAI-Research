"""Per-invocation targeted actions that can pause between targets/repetitions.

Keep original action classes for event matching. Never put continuation state
on shared card-script action objects in Fireplace.
"""
from copy import copy
from fireplace.actions import Action,GameAction,TargetedAction,Choice,Awaken,Battlecry,Morph,Steal
from fireplace.dsl.selector import Selector
from fireplace.dsl.lazynum import LazyValue

class ResumeTarget(GameAction):
    def __init__(self,event,target,index):
        super().__init__();self.event=event;self.target=target;self.index=index
    def do(self,s):apply(self.event,s,self.target,self.index)

class ResumeRepetition(GameAction):
    def __init__(self,event,index):super().__init__();self.event=event;self.index=index
    def do(self,s):repetition(self.event,s,self.index)

class FlushBroadcasts(GameAction):
    def __init__(self,event):super().__init__();self.event=event
    def do(self,s):self.event.resolve_broadcasts()

def apply(event,s,target,index):
    from standard_hand_entry import resolution
    with resolution(s):return apply_body(event,s,target,index)


def apply_body(event,s,target,index):
    event.trigger_index=index
    args=event.get_target_args(s,target)
    from standard_offboard import removal_context
    with removal_context(event,s,target,args):return apply_effect(event,s,target,args)


def apply_effect(event,s,target,args):
    # Early awakening consumes the previous sleep. Otherwise a later Dormant
    # action adds new turns to a stale counter (and ticks while already awake).
    if isinstance(event,Awaken) and getattr(target,'dormant',False):
        target.dormant_turns=0
        target.awakened_turn=s.game.turn
    handled=False
    if isinstance(event,Battlecry):
        from standard_darkgift import prepare_battlecry
        prepare_battlecry(event)
        from standard_autocast import battle_combo
        handled=battle_combo(event,s,target,*args)
    if not handled and isinstance(event,(Morph,Steal)):
        s.game._suppress_colossal_entry=getattr(s.game,'_suppress_colossal_entry',0)+1
        try:result=event.do(s,target,*args)
        finally:s.game._suppress_colossal_entry-=1
        if isinstance(event,Morph) and result is not target:
            from standard_colossal import enter
            enter(result)
    else:result=None if handled else event.do(s,target,*args)
    for callback in event.callback:
        s.game.queue_actions(s,[callback],event_args=[target]+args)
    return result

def repetition(event,s,index):
    event.trigger_index=index
    targets=event.get_targets(s,event.get_args(s)[0]);result=[]
    for target in targets:
        if s.game.pending_choice():
            s.game.queue_actions(s,[ResumeTarget(event,target,index)],event_args=s.event_args)
        else:result.append(apply(event,s,target,index))
    return result

def eligible(action):
    return isinstance(action,TargetedAction) and not isinstance(action,Choice) and type(action).trigger is TargetedAction.trigger

def trigger(action,s):
    event=copy(action);event.event_queue=[];event.choice_callback=[]
    if event.source is not None and isinstance(event.source,Selector):
        sources=event.source.eval(s.game,s);assert len(sources)==1;s=sources[0]
    times=event.times
    if isinstance(times,LazyValue):times=times.evaluate(s)
    elif isinstance(times,Action):times=times.trigger(s)[0]
    elif isinstance(times,Selector):times=times.eval(s.game,s)
    result=[]
    for i in range(times):
        if s.game.pending_choice():
            s.game.queue_actions(s,[ResumeRepetition(event,i)],event_args=s.event_args)
        else:result.extend(repetition(event,s,i))
    s.game.queue_actions(s,[FlushBroadcasts(event)],event_args=s.event_args)
    return result
