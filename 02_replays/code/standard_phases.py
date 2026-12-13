"""Resumable settlement barriers around turn transitions and death batches.

Keep upstream actions/events, but never advance a phase past a pending choice
or let a nested explicit death checkpoint overtake an existing death batch.
"""
from fireplace.actions import GameAction,EndTurn,BeginTurn,EventListener
from fireplace.exceptions import InvalidAction
from hearthstone.enums import Step,CardType
from fireplace.utils import CardList


def trace(game,phase):
    game.resolution_phase=phase
    rows=getattr(game,'resolution_trace',[])
    rows.append({'phase':phase,'turn':game.turn,
                 'player':getattr(game.current_player,'entity_id',None)})
    game.resolution_trace=rows[-256:]


class FinishDeathBatch(GameAction):
    def do(self,s):
        s.game._death_batch_active=False
        trace(s.game,'death_batch_complete')
        s.game.process_deaths()


class FinishEndTriggers(GameAction):
    def do(self,s):
        g=s.game;g.process_deaths()
        if g.pending_choice():g.queue_actions(g,[FinishEndTriggers()]);return
        trace(g,'end_cleanup')
        g.finish_end_triggers()


class AdvanceTurn(GameAction):
    def do(self,s):
        g=s.game;g.process_deaths()
        if g.pending_choice():g.queue_actions(g,[AdvanceTurn()]);return
        trace(g,'turn_handoff')
        for p in g.players:p.minions_killed_this_turn=0
        next_player=g.next_players.pop(0) if g.next_players else g.current_player.opponent
        g.begin_turn(next_player)


def cleanup_turn(game):
    """Original cleanup, with a death/choice barrier before the next turn."""
    game.manager.step(game.next_step,Step.MAIN_NEXT)
    for c in game.current_player.characters.filter(frozen=True):
        if not c.num_attacks and not c.exhausted:c.frozen=False
    for b in game.entities.filter(one_turn_effect=True):b.remove()
    for c in game.hands:
        for b in CardList(c.entities).filter(one_turn_effect=True):b.remove()
    game.refresh_auras()
    game.queue_actions(game,[AdvanceTurn()])


class ReleaseTurnPhase(GameAction):
    def do(self,s):
        s.game._turn_trigger_depth-=1
        s.game.process_deaths()


class InvokeEndListener(GameAction):
    def __init__(self,entity,event,player):
        super().__init__();self.entity=entity;self.event=event;self.player=player
        self.zone=getattr(entity,'zone',None)
        self.owner=getattr(entity,'owner',None)
        self.owner_zone=getattr(self.owner,'zone',None)

    def do(self,s):
        e,event=self.entity,self.event
        if getattr(e,'zone',None)!=self.zone or getattr(self.owner,'zone',None)!=self.owner_zone:return
        if event not in e.events:return
        # Mortally wounded / pending destroy still belongs to this phase.
        actions=[]
        for action in event.actions:
            result=action(e,self.player) if callable(action) else action
            if not result:continue
            actions.extend(result if hasattr(result,'__iter__') else [result])
        # Remove a one-time listener before suspension so it cannot be queued
        # again by an intervening event; evaluate callable factories once.
        if event.once and event in e._events:e._events.remove(event)
        s.game.trigger(e,actions,(self.player,))


class EndPass(GameAction):
    def __init__(self,player,event_type=EndTurn):
        super().__init__();self.player=player;self.event_type=event_type
    def do(self,s):
        g=s.game;entities=list(g.entities)
        for c in list(g.hands)+list(g.decks):entities.extend(list(c.entities))
        # Capture eligible listeners once for this pass. New entities/listeners
        # created by an earlier end trigger do not get a retroactive trigger.
        sequence=[]
        for e in entities:
            for event in list(e.events):
                if event.at==EventListener.ON and isinstance(event.trigger,self.event_type) and event.trigger.matches(e,g,(self.player,)):
                    sequence.append(InvokeEndListener(e,event,self.player))
        g.queue_actions(g,sequence)


class ExtraEndPass(GameAction):
    def __init__(self,player):super().__init__();self.player=player
    def do(self,s):
        if self.player.extra_end_turn_effect:s.game.queue_actions(s.game,[EndPass(self.player)])


def end_turn(event,source):
    player=event.get_args(source)[0];g=source.game
    if player.choice:raise InvalidAction('Cannot end turn with an unresolved choice')
    trace(g,'end_triggers')
    g.manager.game_action(event,source,player)
    g._turn_trigger_depth=getattr(g,"_turn_trigger_depth",0)+1
    g.queue_actions(g,[EndPass(player),ExtraEndPass(player),ReleaseTurnPhase(),FinishEndTriggers()])


def begin_turn(event,source):
    player=event.get_args(source)[0];g=source.game
    g.manager.step(g.next_step,Step.MAIN_READY)
    g.turn+=1;g.current_player=player
    g.manager.step(g.next_step,Step.MAIN_START_TRIGGERS)
    g.manager.step(g.next_step,g.next_step)
    g.manager.game_action(event,source,player)
    trace(g,'begin_triggers')
    g._turn_trigger_depth=getattr(g,'_turn_trigger_depth',0)+1
    from standard_assemble import FinishBeginTurn
    g.queue_actions(g,[EndPass(player,BeginTurn),ReleaseTurnPhase(),FinishBeginTurn(player)])
