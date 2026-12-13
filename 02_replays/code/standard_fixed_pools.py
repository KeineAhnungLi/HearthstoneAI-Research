"""Closed Dreadseed and Fel Beast pools, separate from standard generation."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_fixed_pools_manifest import POOLS


class SummonFixedPool(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg()

    def do(self,s,p,pool):
        # Choose independently for every summon; duplicates are permitted.
        # Let Summon own capacity, summon events, control and reborn behavior.
        token=p.card(s.game.random.choice(POOLS[pool]),source=s)
        s.game.queue_actions(s,[Summon(p,token)])


class HoundDreadseed:
    tags={GameTag.DORMANT:True}
    dormant_turns=2
    awaken=Buff(FRIENDLY_HERO,'EDR_840te')


class CrowDreadseed:
    tags={GameTag.DORMANT:True}
    dormant_turns=1


class SerpentDreadseed:
    tags={GameTag.DORMANT:True}
    dormant_turns=3


class GrimHarvest:
    play=Draw(CONTROLLER),SummonFixedPool(CONTROLLER,'dreadseed')


class WyvernsSlumber:
    choose=('EDR_820a','EDR_820b')
    play=ChooseBoth(CONTROLLER)&(SummonFixedPool(CONTROLLER,'dreadseed')*2,Hit(ALL_MINIONS,2))


class EncroachingFear:
    play=SummonFixedPool(CONTROLLER,'dreadseed')*2


class AwokenDarkness:
    play=Hit(ALL_MINIONS,2)


class FelBeast:pass


CUSTOM={'EDR_840':GrimHarvest,'EDR_820':WyvernsSlumber,
        'EDR_820a':EncroachingFear,'EDR_820b':AwokenDarkness,
        'EDR_840t':HoundDreadseed,'EDR_840t1':CrowDreadseed,'EDR_840t2':SerpentDreadseed,
        'EDR_840te':buff(atk=3),
        'TLC_446t2':FelBeast,'TLC_446t3':FelBeast,'TLC_446t4':FelBeast}
