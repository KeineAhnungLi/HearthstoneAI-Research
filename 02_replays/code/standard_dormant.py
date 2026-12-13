"""Dormancy effects, reusing Fireplace's turn counter and awakening action."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from hearthstone.enums import Race,Zone


class SleepySprite:
    tags={GameTag.DORMANT:True}
    dormant_events=Activate(CONTROLLER,FRIENDLY_HERO_POWER).after(Awaken(SELF))


class AncientOfYore:
    tags={GameTag.DORMANT:True}
    dormant_turns=2
    dormant_events=OWN_TURN_END.on(GainArmor(FRIENDLY_HERO,3),Draw(CONTROLLER))


class DrowsySheep:
    tags={GameTag.DORMANT:True}
    dormant_turns=2


class ShepherdsCrook:
    events=Attack(FRIENDLY_HERO).after(Summon(CONTROLLER,'EDR_416t'))


DORMANT_MINIONS=IN_PLAY+MINION+DORMANT
class AgelessSerpent:
    cost_mod=Find(DORMANT_MINIONS)&-4


class PetrifyRoll(TargetedAction):
    def do(self,s,c):
        if not c.dormant or c.zone!=Zone.PLAY:return
        action=Awaken(c) if s.game.random.randrange(2)==0 else Buff(c,'LOCAL_ASM_22')
        s.game.queue_actions(s,[action])


class PetrifiedOgre:
    tags={GameTag.DORMANT:True}
    dormant_events=OWN_TURN_BEGIN.on(PetrifyRoll(SELF))


class MaievImprison(TargetedAction):
    def do(self,s,c):
        if c is s or c.zone!=Zone.PLAY or c.dead:return
        # An already dormant minion is untouchable by a new external effect.
        if c.dormant:return
        s.game.queue_actions(s,[Buff(c,'LOCAL_C6_33'),Dormant(c,1)])


class WardenMaiev:
    events=Play(CONTROLLER,MINION).after(MaievImprison(Play.CARD))


class DemonicImprisonment(TargetedAction):
    def do(self,s,c):
        action=Buff(c,'LOCAL_C6_33') if c.controller==s.controller and Race.DEMON in c.races else Dormant(c,2)
        s.game.queue_actions(s,[action])


class Imprisonment:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=DemonicImprisonment(TARGET)


CUSTOM={'EDR_469':SleepySprite,'EDR_979':AncientOfYore,'EDR_416':ShepherdsCrook,
        'EDR_416t':DrowsySheep,'TIME_022':AgelessSerpent,'TLC_253':PetrifiedOgre,
        'JAIL_850':WardenMaiev,'JAIL_997':Imprisonment}
