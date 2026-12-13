"""Explicit historical adapters: hand upgrades, repeatable healing and Echo.

Fireplace supplies the action/event/Choose One/Echo primitives. Modern scripts
and copy-safe Scheme state are project adaptations, not upstream card reuse.
"""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_history_generation import StandardEvolve


SCHEME='LOCAL_HISTORY_SCHEME'
BREW='LOCAL_HISTORY_BREW'


def scheme_damage(c):
    return 1+sum(b.store_card for b in c.buffs if b.id==SCHEME)


class GrowScheme(TargetedAction):
    def do(self,s,c):
        marker=next((b for b in c.buffs if b.id==SCHEME),None)
        if marker:marker.store_card+=1
        else:s.game.queue_actions(s,[Buff(c,SCHEME,store_card=1)])


class HagathasScheme:
    class Hand:events=OWN_TURN_BEGIN.on(GrowScheme(SELF))
    def play(s):return [Hit(ALL_MINIONS,scheme_damage(s))]


class RepeatBrew(TargetedAction):
    def do(self,s,p):
        c=p.card('DAL_432',source=s)
        s.game.queue_actions(s,[Buff(c,BREW),Give(p,c)])


class WitchsBrew:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Heal(TARGET,4),RepeatBrew(CONTROLLER)


class BrewExpiry:
    events=REMOVED_IN_PLAY
    class Hand:events=TURN_END.on(Destroy(OWNER))


class RainPoint(TargetedAction):
    def do(self,s,p):
        # Re-evaluate after every point: full-health characters do not waste
        # healing, and a healed target leaves the pool as soon as it is full.
        cs=[c for c in p.characters if not c.dead and not getattr(c,'dormant',False)
            and (c.damage or p.healing_as_damage)]
        if cs:s.game.queue_actions(s,[Heal(s.game.random.choice(cs),1)])


class HealingRain:play=RainPoint(CONTROLLER)*SPELL_HEAL(12)


class UnstableEvolution:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,
                  PlayReq.REQ_FRIENDLY_TARGET:0}
    # The current CardDefs ECHO tag makes Play create exactly one GIL_000 copy.
    # The legacy script also gave a copy itself, incorrectly doubling it now.
    play=StandardEvolve(TARGET,1)


class CarvingsPlain:
    requirements={PlayReq.REQ_NUM_MINION_SLOTS:1}
    play=Summon(CONTROLLER,'SCH_612t')*4


class CarvingsRush(CarvingsPlain):
    play=Summon(CONTROLLER,'SCH_612t').then(Buff(Summon.CARD,'LOCAL_HISTORY_RUSH'))*4


class RunicCarvings(CarvingsPlain):
    choose=('SCH_612a','SCH_612b')
    play=(CarvingsPlain.play,CarvingsRush.play)


class Empty:pass
SCRIPTS={'DAL_009':HagathasScheme,'DAL_432':WitchsBrew,'LOOT_373':HealingRain,
         'LOOT_504':UnstableEvolution,'SCH_612':RunicCarvings,
         'SCH_612a':CarvingsPlain,'SCH_612b':CarvingsRush,'SCH_612t':Empty}
ENCHANTS={SCHEME:Empty,BREW:BrewExpiry,'LOCAL_HISTORY_RUSH':buff(rush=True)}
