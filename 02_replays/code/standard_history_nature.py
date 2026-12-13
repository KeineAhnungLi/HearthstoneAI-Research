"""Current CardDefs effects for explicitly enabled historical Nature resources.

Fireplace supplies actions/keywords; this project adapts changed card text,
death checkpoints and recipe-preserving fresh copies. No deck permissions.
"""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from fireplace.dsl.lazynum import LazyNum
from hearthstone.enums import Zone
from standard_autocast import DeathCheckpoint


class HealingWave:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=JOUST & Heal(TARGET,16) | Heal(TARGET,8)


class LightningBreath:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    def play(s):
        # Snapshot neighbors before the first hit can trigger a board change.
        targets=[s.target]
        if any(c.race==Race.DRAGON or Race.DRAGON in c.races or Race.ALL in c.races for c in s.controller.hand if c.type==CardType.MINION):
            targets+=list(s.target.adjacent_minions)
        return [Hit(c,4) for c in targets]


class Earthquake:play=Hit(ALL_MINIONS,5),DeathCheckpoint(),Hit(ALL_MINIONS,2)
class LightningBloom:play=FillMana(CONTROLLER,2)
class TidalWave:play=Hit(ALL_MINIONS,3)
class TidalSurge:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=Hit(TARGET,5)


def overloaded(p):return bool(p.overloaded or p.overload_locked)


class Landslide:
    def play(s):
        return [Hit(ENEMY_MINIONS,1),DeathCheckpoint(),Hit(ENEMY_MINIONS,1)] if overloaded(s.controller) else [Hit(ENEMY_MINIONS,1)]


class Stormstrike:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=Hit(TARGET,3),Buff(FRIENDLY_HERO,'DMF_702e')


class OverloadDiscount(LazyNum):
    def evaluate(self,s):return -3 if overloaded(s.controller) else 0


class AlteredChord(TidalSurge):
    play=Hit(TARGET,6)
    cost_mod=OverloadDiscount()


class Neptulon:
    requirements={PlayReq.REQ_NUM_MINION_SLOTS:1}
    play=Summon(CONTROLLER,'TID_005t')*2


class PopUpBook:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,2),Summon(CONTROLLER,'hexfrog')*2


class Bioluminescence:play=Buff(FRIENDLY_MINIONS,'TSC_923e')
class TurnTheTides:play=Buff(FRIENDLY_HERO,'DMF_702e'),Summon(CONTROLLER,'TTN_833t')
class Tumbleweed:play=Hit(ALL_MINIONS,6),DeathCheckpoint(),Summon(CONTROLLER,'WW_090t')


def fresh(s,c):
    from standard_resurrection import DeathRecord,restore
    entry=DeathRecord(c.entity_id,c.id,getattr(c,'assemble_recipe',None),c.data.cost,False)
    return restore(s,entry,c.controller)


class ReturnFresh(TargetedAction):
    TARGET=ActionArg();TO_HAND=ActionArg()
    def do(self,s,c,to_hand):
        clone=fresh(s,c)
        s.game.queue_actions(s,[Give(c.controller,clone) if to_hand else Summon(c.controller,clone)])


class ReincarnateAction(TargetedAction):
    def do(self,s,c):
        clone=fresh(s,c)
        s.game.queue_actions(s,[Destroy(c),DeathCheckpoint(),Summon(c.controller,clone)])


class Reincarnate:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0}
    play=ReincarnateAction(TARGET)


class VividSpores:play=Buff(FRIENDLY_MINIONS,'BT_101e')
class SpiritEcho:play=Buff(FRIENDLY_MINIONS,'UNG_956e')
class SporesEnchant:
    tags={GameTag.DEATHRATTLE:True}
    deathrattle=ReturnFresh(OWNER,False)
class EchoEnchant:
    tags={GameTag.DEATHRATTLE:True}
    deathrattle=ReturnFresh(OWNER,True)


hero_attack=buff(atk=3)
hero_attack.events=TURN_END.on(Destroy(SELF))
SCRIPTS={'AT_048':HealingWave,'WON_320':HealingWave,'DRG_219':LightningBreath,
 'ULD_181':Earthquake,'SCH_427':LightningBloom,'SCH_535':TidalWave,'UNG_817':TidalSurge,
 'YOP_023':Landslide,'DMF_702':Stormstrike,'ETC_356':AlteredChord,'TID_005':Neptulon,
 'TOY_508':PopUpBook,'TSC_923':Bioluminescence,'TTN_722':TurnTheTides,
 'WW_090':Tumbleweed,'BT_101':VividSpores,'UNG_956':SpiritEcho,
 'FP1_025':Reincarnate,'WON_335':Reincarnate}
ENCHANTS={'DMF_702e':hero_attack,'TSC_923e':buff(spellpower=1),'BT_101e':SporesEnchant,'UNG_956e':EchoEnchant}
