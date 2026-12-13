"""Resumable combat using Fireplace's original Attack event identity.

Splitting at action boundaries lets Assemble choices resolve before attack
values are sampled, while preserving redirects, retaliation and attack limits.
"""
from dataclasses import dataclass
from fireplace.actions import Attack,GameAction,TargetedAction,ActionArg,Hit,EventListener
from hearthstone.enums import Zone,Step

@dataclass
class Combat:
    event:object
    initiator:object
    attacker:object
    defender:object
    previous_attacker:object
    previous_defender:object

def begin(event,s):
    a,d=event.get_args(s)
    if not a or not d:return
    g=s.game
    context=Combat(event,s,a,d,getattr(g,'proposed_attacker',None),getattr(g,'proposed_defender',None))
    a.attack_target=d;d.defending=True
    g.proposed_attacker=a;g.proposed_defender=d
    g.manager.step(Step.MAIN_COMBAT,Step.MAIN_ACTION)
    g.refresh_auras();g.manager.game_action(event,s,a,d)
    event.broadcast(s,EventListener.ON,a,d)
    g.queue_actions(s,[ContinueCombat(context)])

class ContinueCombat(GameAction):
    def __init__(self,context):super().__init__();self.context=context
    def do(self,s):
        c=self.context;g=s.game;a=c.attacker;d=g.proposed_defender or c.defender
        g.proposed_attacker=c.previous_attacker;g.proposed_defender=c.previous_defender
        if c.defender is not d:c.defender.defending=False;d.defending=True
        c.defender=d
        if a.should_exit_combat or d.zone!=Zone.PLAY or d.dead:
            a.attack_target=None;d.defending=False;return
        attack,retaliation=a.atk,d.atk
        g.queue_actions(a,[Hit(d,attack)])
        if retaliation:g.queue_actions(d,[Hit(a,retaliation)])
        g.queue_actions(s,[AfterCombat(c)])

class AfterCombat(GameAction):
    def __init__(self,context):super().__init__();self.context=context
    def do(self,s):
        c=self.context
        c.event.broadcast(s,EventListener.AFTER,c.attacker,c.defender)
        c.attacker.attack_target=None;c.defender.defending=False
        if c.initiator is c.attacker:c.attacker.num_attacks+=1

def living(c):return c.zone==Zone.PLAY and not c.dead and not getattr(c,'dormant',False)

class SettleDeaths(GameAction):
    def do(self,s):s.game.process_deaths()

class ForcedAttack(TargetedAction):
    TARGET=ActionArg();VICTIM=ActionArg()
    def do(self,s,attacker,victim):
        if living(attacker) and living(victim) and attacker is not victim:
            # A player is the initiating source, so this attack uses no normal attack.
            s.game.queue_actions(s.controller,[Attack(attacker,victim),SettleDeaths()])

class AttackRandomEnemy(TargetedAction):
    TARGET=ActionArg();MINIONS_ONLY=ActionArg()
    def do(self,s,attacker,minions_only):
        if not living(attacker):return
        pool=attacker.controller.opponent.field if minions_only else attacker.controller.opponent.characters
        targets=[c for c in pool if living(c)]
        if targets:s.game.queue_actions(s,[ForcedAttack(attacker,s.game.random.choice(targets))])
