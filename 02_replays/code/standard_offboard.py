"""Explicit destructive departures, separate from battlefield death records.

Only specially marked deathrattle actions run outside PLAY. Ordinary transfers,
transformations and removal do not become deaths merely by changing zones.
"""
from contextlib import contextmanager
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,GameAction,Discard,Destroy,Draw


class ImpfernalBlast(TargetedAction):
    offboard_deathrattle=True
    def do(self,s,p):
        body=s.owner if s.type==CardType.ENCHANTMENT else s
        s.game.queue_actions(body,[Hit(ALL_CHARACTERS-SELF,3)])


class Impfernal:deathrattle=ImpfernalBlast(CONTROLLER)


def effects(card):
    if card.type!=CardType.MINION or not card.has_deathrattle or card.silenced:return []
    result=[]
    for entity in card.entities:
        for rattle in getattr(entity,'deathrattles',()):
            # Do not execute an arbitrary callable just to inspect eligibility.
            # Intrinsic and copied Impfernal actions carry the explicit marker.
            if callable(rattle):continue
            selected=tuple(a for a in rattle if getattr(a,'offboard_deathrattle',False))
            if selected:result.append((entity,selected))
    return result


def note_departure(card,before,after):
    frame=getattr(card.game,'_destructive_departure',None)
    if frame and frame['card'] is card and before==frame['zone'] and after in (Zone.GRAVEYARD,Zone.REMOVEDFROMGAME):
        frame['departed']=True


class OffboardDeathrattles(GameAction):
    def __init__(self,frame):super().__init__();self.frame=frame
    def do(self,s):
        frame=self.frame;card=frame['card']
        rows=getattr(card.controller,'offboard_deathrattles',[])
        rows.append({'entity':card.entity_id,'id':card.id,'zone':frame['zone'].name,
                     'reason':frame['reason'],'turn':s.game.turn})
        card.controller.offboard_deathrattles=rows
        s.game.manager.game_action(self,card,card)
        repeats=2 if card.controller.extra_deathrattles else 1
        for entity,actions in frame['effects']:
            for _ in range(repeats):s.game.queue_actions(entity,actions)


@contextmanager
def removal_context(event,s,target,args):
    g=s.game;previous=getattr(g,'_destructive_departure',None)
    previous_overdraw=getattr(g,'_overdraw_card',None)
    if isinstance(event,Draw) and args and args[0] is not None and len(target.hand)>=target.max_hand_size:
        g._overdraw_card=args[0]
    frame=None
    if isinstance(event,(Discard,Destroy)) and getattr(target,'zone',None) in (Zone.HAND,Zone.DECK):
        eligible=effects(target)
        if eligible:
            frame={'card':target,'zone':target.zone,'departed':False,'effects':eligible,
                   'reason':'destroy' if isinstance(event,Destroy) else 'overdraw' if target is previous_overdraw else 'discard'}
            g._destructive_departure=frame
    try:
        yield
    except BaseException:
        raise
    else:
        if frame and frame['departed']:
            # The frame is consumed by this one action, even if its card was
            # returned to hand by another effect before the action finished.
            g.queue_actions(target,[OffboardDeathrattles(frame)])
    finally:
        g._destructive_departure=previous;g._overdraw_card=previous_overdraw


def destroy_offboard(source,card):
    """Explicit immediate removal for a choice whose continuation is still held."""
    action=Destroy(card)
    with removal_context(action,source,card,[]):action.do(source,card)


CUSTOM={'JAIL_398':Impfernal}
