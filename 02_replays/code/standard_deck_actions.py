"""Ordered deck placement without the legacy action's unrelated shuffle."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction


class PutOnTop(TargetedAction):
    TARGET=ActionArg();CARD=CardArg()
    def do(self,s,p,cards):
        # Choice.CARD resolves to a single entity, unlike normal CardArg lists.
        if hasattr(cards,'zone'):cards=[cards]
        for c in cards:
            if c.zone!=Zone.DECK and len(p.deck)>=p.max_deck_size:continue
            if c.controller is not p:
                c.zone=Zone.SETASIDE;c.controller=p
            c.zone=Zone.DECK
            p.deck.remove(c);p.deck.append(c)
