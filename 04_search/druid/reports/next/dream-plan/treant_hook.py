"""Opt-in adapter for strategy.Planner's existing treant decision hook."""
import dream_cycle


class TreantHook:
    def __init__(self, baseline):
        self.baseline = baseline

    def choose(self, view, pick):
        return dream_cycle.choose(view, pick) or self.baseline.choose(view, pick)

