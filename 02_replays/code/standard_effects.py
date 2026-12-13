"""Project adapters on Fireplace's action DSL; modern card data stays in XML."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction


class MarkOfTheWild:
    requirements = {PlayReq.REQ_MINION_TARGET: 0, PlayReq.REQ_TARGET_TO_PLAY: 0}
    play = Buff(TARGET, 'CS2_009e')


class PowerWordShield:
    requirements = {PlayReq.REQ_MINION_TARGET: 0, PlayReq.REQ_TARGET_TO_PLAY: 0}
    play = Buff(TARGET, 'CS2_004e'), Draw(CONTROLLER)


class DrainSoul:
    requirements = {PlayReq.REQ_MINION_TARGET: 0, PlayReq.REQ_TARGET_TO_PLAY: 0}
    play = Hit(TARGET, 3)


class DestroyHighestAttack(TargetedAction):
    def do(self, source, player):
        enemies = list(player.opponent.field)
        if enemies:
            maximum = max(c.atk for c in enemies)
            target = source.game.random.choice([c for c in enemies if c.atk == maximum])
            source.game.queue_actions(source, [Destroy(target)])


class Asphyxiate:
    requirements = {PlayReq.REQ_MINIMUM_ENEMY_MINIONS: 1}
    play = DestroyHighestAttack(CONTROLLER)


class Swarmguard:
    play = Summon(CONTROLLER, ExactCopy(SELF)) * 2


class AddCorpse(TargetedAction):
    TARGET=ActionArg()
    DEAD=ActionArg()
    def do(self, source, player, dead):
        if dead.id in {'RLK_506t','RLK_061t'}:return
        from standard_assemble_stateful import gain_corpses
        gain_corpses(player,1)


class DeathKnight:
    # Since official patch 25.4 corpse accounting belongs to every player,
    # not this particular hero identity. StandardPlayer owns the listener.
    pass


class GhoulCharge:
    requirements = {PlayReq.REQ_NUM_MINION_SLOTS: 1}
    activate = Summon(CONTROLLER, 'HERO_11bpt')


class Ghoul:
    events = OWN_TURN_END.on(Destroy(SELF))


class TotemicCall:
    requirements = {PlayReq.REQ_ENTIRE_ENTOURAGE_NOT_IN_PLAY: 0, PlayReq.REQ_NUM_MINION_SLOTS: 1}
    entourage = ['CS2_050', 'CS2_051', 'CS2_058', 'NEW1_009']
    activate = Summon(CONTROLLER, RandomEntourage(exclude=FRIENDLY_MINIONS))


class StrengthTotem:
    events = OWN_TURN_END.on(Buff(RANDOM(FRIENDLY_MINIONS - SELF), 'CS2_058e'))


CUSTOM = {
    'CORE_CS2_009': MarkOfTheWild,
    'CS2_009e': buff(atk=2, health=3, taunt=True),
    'CORE_CS2_004': PowerWordShield,
    'CORE_ICC_055': DrainSoul,
    'CORE_RLK_087': Asphyxiate,
    'CORE_RLK_062': Swarmguard,
    'HERO_11': DeathKnight,
    'HERO_11bp': GhoulCharge,
    'HERO_11bpt': Ghoul,
    'HERO_02bp': TotemicCall,
    'CS2_058': StrengthTotem,
    'CS2_058e': buff(atk=1),
}
