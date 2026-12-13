"""Temporary full crystals, scoped to the controller's next actual turn."""
from fireplace.actions import TargetedAction

class CrystalNextTurn(TargetedAction):
    def do(self,s,p):p.next_turn_crystals=getattr(p,'next_turn_crystals',0)+1

def begin_turn(p):
    pending=getattr(p,'next_turn_crystals',0);p.next_turn_crystals=0
    # Reserve the ordinary turn-start crystal before applying temporary ones.
    # At 9/10 crystals this must not remove a permanent crystal afterwards.
    gained=min(pending,max(0,p.max_resources-min(p.max_resources,p.max_mana+1)))
    p.turn_only_crystals=gained
    p.max_mana+=gained

def end_turn(p):
    p.max_mana-=getattr(p,'turn_only_crystals',0)
    p.turn_only_crystals=0
