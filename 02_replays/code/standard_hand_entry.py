"""Private hand-entry provenance and nonrecursive, resumable trigger delivery.

No upstream edits. Record actual zone transitions, not Give/Draw names, so swaps
and bounce work while burns, preview cards and same-zone updates do not.
"""
from collections import deque
from contextlib import contextmanager
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction


def watches(c,p):
    if c.type not in (CardType.MINION,CardType.HERO_POWER):return False
    if c.controller is not p or c.zone!=Zone.PLAY:return False
    if getattr(c,'dead',False) or getattr(c,'silenced',False) or getattr(c,'dormant',False):return False
    if c.type==CardType.HERO_POWER and c is not p.hero.power:return False
    return getattr(c,'assemble_recipe',(c.id,c.id,c.id))[1]=='BE_997'


@contextmanager
def resolution(source):
    g=source.game;previous=getattr(g,'_hand_entry_frame',None)
    frame={'source':source,'entries':[]};g._hand_entry_frame=frame
    try:yield
    finally:
        g._hand_entry_frame=previous
        if frame['entries']:
            if not hasattr(g,'_hand_entry_queue'):g._hand_entry_queue=deque()
            g._hand_entry_queue.extend(frame['entries'])
            drain(g)


@contextmanager
def suppress(game):
    previous=getattr(game,'_suppress_hand_entry',False);game._suppress_hand_entry=True
    try:yield
    finally:game._suppress_hand_entry=previous


class HandEntryMixin:
    def _set_zone(self,zone):
        before=self.zone
        super()._set_zone(zone)
        if before in (Zone.HAND,Zone.DECK) and self.zone in (Zone.GRAVEYARD,Zone.REMOVEDFROMGAME):
            from standard_offboard import note_departure
            note_departure(self,before,self.zone)
        if before!=Zone.HAND and self.zone==Zone.HAND:
            entered(self,before)


def reset_minion_base(card):
    """Backward moves restore the intrinsic card (including a compiled recipe)."""
    fresh=Copy(None).copy(card,card)
    card.clear_buffs()
    for attr in card.silenceable_attributes:setattr(card,attr,getattr(fresh,attr))
    card.atk=fresh._atk;card.max_health=fresh._max_health;card.cost=fresh._cost
    card.damage=0;card.silenced=False;card.additional_deathrattles=[]
    card._events=fresh._events[:]


def entered(card,before):
    g=card.game;p=card.controller
    if getattr(g,'_suppress_hand_entry',False):return
    if g.step<=Step.BEGIN_MULLIGAN:return
    frame=getattr(g,'_hand_entry_frame',None)
    source=frame['source'] if frame else None
    origin=getattr(source,'entity_id',None)
    card.hand_entry_turn=g.turn;card.hand_entry_owner=p.entity_id
    card.hand_entry_origin=origin
    # Capture eligible listeners now; a later summon must not see past entries.
    listeners=sorted([c for c in g.entities if watches(c,p)],key=lambda c:c.play_counter)
    if not listeners:return
    entry=(p,origin,listeners)
    if frame:frame['entries'].append(entry)
    else:
        if not hasattr(g,'_hand_entry_queue'):g._hand_entry_queue=deque()
        g._hand_entry_queue.append(entry);drain(g)


def drain(game):
    if getattr(game,'_draining_hand_entries',False):return
    game._draining_hand_entries=True
    try:
        queue=getattr(game,'_hand_entry_queue',())
        while queue and not game.pending_choice():
            p,origin,listeners=queue.popleft()
            for c in listeners:
                game.queue_actions(c,[TriggerEntry(c,p,origin)])
    finally:game._draining_hand_entries=False


class TriggerEntry(TargetedAction):
    TARGET=ActionArg();RECIPIENT=ActionArg();ORIGIN=ActionArg()
    def do(self,s,c,p,origin):
        if not watches(c,p) or c.entity_id==origin:return
        from standard_assemble import Effect
        bottom=getattr(c,'assemble_recipe',(c.id,c.id,c.id))[2]
        c.game.queue_actions(c,[Effect(p,bottom)])


def effect(s,p,cid):
    if cid!='BE_997':return False
    from standard_assemble_generation import RandomPool
    s.game.queue_actions(s,[RandomPool(p,'spell'),RandomPool(p.opponent,'spell')]);return True


class TakeEnteredCard(TargetedAction):
    TARGET=ActionArg();RECIPIENT=ActionArg();OWNER=ActionArg()
    def do(self,s,c,p,owner):
        if c.zone!=Zone.HAND or c.controller is not owner:return
        if len(p.hand)>=p.max_hand_size:
            # No hand entry on overflow. The card is removed from its previous
            # hand; discard attribution remains a documented provisional rule.
            s.game.queue_actions(s,[Discard(c)])
        else:s.game.queue_actions(s,[Steal(c,p)])


class TakeEnteredCards(TargetedAction):
    def do(self,s,p):
        owner=p.opponent
        targets=[c for c in owner.hand if getattr(c,'hand_entry_turn',None)==s.game.turn
                 and getattr(c,'hand_entry_owner',None)==owner.entity_id]
        # Snapshot once: spells generated in response to the theft belong to
        # later triggers, not to this already resolving set of stolen cards.
        s.game.queue_actions(s,[TakeEnteredCard(c,p,owner) for c in targets])


class RatBurglar:events=OWN_TURN_END.on(TakeEnteredCards(CONTROLLER))
CUSTOM={'JAIL_205':RatBurglar}
