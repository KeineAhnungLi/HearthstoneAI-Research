"""Temporary is a hand enchantment: discard on the holder's turn end."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from hearthstone.enums import Zone

def is_temporary(c):return any(b.id=='LOCAL_TEMPORARY' for b in c.buffs)
def make_temporary(s,c):
    if not is_temporary(c):s.game.queue_actions(s,[Buff(c,'LOCAL_TEMPORARY')])
    s.game.refresh_auras()
    return c

class Expire(TargetedAction):
    def do(self,s,c):
        if c.zone==Zone.HAND and c.controller.current_player:
            c.game.queue_actions(c,[Discard(c)])
class Temporary:
    events=REMOVED_IN_PLAY
    class Hand:events=EndTurn(ALL_PLAYERS).on(Expire(OWNER))

TEMPORARY=FuncSelector(lambda entities,s:[c for c in entities if hasattr(c,'buffs') and is_temporary(c)])
class Consume(TargetedAction):
    def do(self,s,_):s.remove()
class NextTemporary:
    update=Refresh(FRIENDLY_HAND+TEMPORARY,{GameTag.COST:-2})
    events=Play(CONTROLLER,TEMPORARY).on(Consume(CONTROLLER))
CUSTOM={}
ENCHANTS={'LOCAL_TEMPORARY':Temporary,'LOCAL_NEXT_TEMPORARY':NextTemporary}
