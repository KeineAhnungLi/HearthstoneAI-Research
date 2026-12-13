"""Concrete spell scripts; generation eligibility remains in the catalogue."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from hearthstone.enums import CardType,Zone,Race,SpellSchool
from standard_autocast import DeathCheckpoint


def run(s,actions):return s.game.queue_actions(s,actions)
def live(c):return c.zone==Zone.PLAY and not c.dead and not getattr(c,'dormant',False)


class SetDrawn(TargetedAction):
    TARGET=ActionArg();ENCHANT=ActionArg()
    def do(self,s,c,enchant):
        if c.type==CardType.MINION and c.zone in (Zone.HAND,Zone.PLAY):run(s,[Buff(c,enchant)])


class HumblingDraw(TargetedAction):
    def do(self,s,p):
        c=p.deck[-1] if p.deck else None
        run(s,[Draw(p)]+([SetDrawn(c,'LOCAL_DRAWN_22')] if c else []))
class HumblingJudgment:play=HumblingDraw(CONTROLLER)*3
class StatsTwo:
    atk=SET(2);max_health=SET(2)


class ColdVoidDamage(TargetedAction):
    def do(self,s,c):
        neighbors=list(c.adjacent_minions)
        run(s,[Hit(c,4)]+[Hit(n,2) for n in neighbors])
class ColdDarkVoid:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=ColdVoidDamage(TARGET)


class SpectralPersistence:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Buff(TARGET,'LOCAL_SPECTRAL_23'),GiveReborn(TARGET)


class HatchAtNextEnd(TargetedAction):
    def do(self,s,p):
        if s.game.turn<=s.store_card:return
        s.remove();run(s,[Buff(FRIENDLY_MINIONS,'LOCAL_ASM_22')])
class HatchMarker:events=OWN_TURN_END.on(HatchAtNextEnd(CONTROLLER))
class HatchingCeremony:
    def play(s):return [Buff(s.controller,'LOCAL_HATCH_NEXT_END',store_card=s.game.turn)]


class WolfIfKilled(TargetedAction):
    def do(self,s,c):
        if c.dead or c.zone==Zone.GRAVEYARD:run(s,[Summon(CONTROLLER,'EDR_850pe')])
class SpiritBond:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,3),WolfIfKilled(TARGET)


class DiscardSchoolBonus(TargetedAction):
    TARGET=ActionArg();SCHOOL=ActionArg()
    def do(self,s,p,school):
        candidates=[c for c in p.hand if c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==school]
        if not candidates:return
        chosen=s.game.random.choice(candidates)
        bonus=Buff(FRIENDLY_MINIONS,'LOCAL_ASM_11') if school==SpellSchool.NATURE else Hit(s.target,3)
        run(s,[Discard(chosen),bonus])
class Overheat:play=Buff(FRIENDLY_MINIONS,'LOCAL_ASM_11'),DiscardSchoolBonus(CONTROLLER,SpellSchool.NATURE)
class ScorchingWinds:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,3),DiscardSchoolBonus(CONTROLLER,SpellSchool.FIRE)


class DrawRecipeMinion(TargetedAction):
    def do(self,s,p):
        candidates=[c for c in p.deck if c.type==CardType.MINION]
        if candidates:
            c=s.game.random.choice(candidates)
            run(s,[Draw(p,c),SetDrawn(c,'LOCAL_C6_33')] if p.max_mana>=10 else [Draw(p,c)])
class LethalRecipe:play=DrawRecipeMinion(CONTROLLER)*2


class AntiMagicShell:play=Buff(FRIENDLY_MINIONS,'LOCAL_ANTIMAGIC_11')
class DrawBottom(TargetedAction):
    def do(self,s,p):run(s,[Draw(p,p.deck[0]) if p.deck else Draw(p)])
class BackupPlan:play=DrawBottom(CONTROLLER)*2


class DrawIfSurvives(TargetedAction):
    def do(self,s,c):
        if live(c):run(s,[Draw(CONTROLLER)*2])
class NewbornLightning:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,5),DrawIfSurvives(TARGET)


class ArcaneBarrageDamage(TargetedAction):
    def do(self,s,c):
        others=[x for x in s.controller.opponent.characters if x is not c and live(x)]
        others=s.game.random.sample(others,min(2,len(others)))
        run(s,[Hit(c,3)]+[Hit(x,2) for x in others])
class ArcaneBarrage:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_ENEMY_TARGET:0}
    play=ArcaneBarrageDamage(TARGET)


class LavaLowest(TargetedAction):
    def do(self,s,p):
        targets=[c for c in p.opponent.characters if live(c)]
        if not targets:return
        lowest=min(c.health for c in targets)
        run(s,[Hit(s.game.random.choice([c for c in targets if c.health==lowest]),2),DeathCheckpoint()])
class LavaFlow:play=LavaLowest(CONTROLLER)*3


class OutfitTribes(TargetedAction):
    def do(self,s,c):
        races=set(c.races)-{Race.INVALID}
        others=[x for x in s.controller.field if x is not c and live(x) and races.intersection(x.races)]
        run(s,[Buff(x,'LOCAL_OUTFIT_12') for x in [c]+others])
class OutfitTheTeam:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0}
    play=OutfitTribes(TARGET)


class Fortify:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_ENEMY_TARGET:0}
    play=GainArmor(FRIENDLY_HERO,3),Hit(TARGET,Attr(FRIENDLY_HERO,GameTag.ARMOR))


class DevouringPlague:
    # The total receives spell power once; each one-damage missile is immune
    # to additional scaling via the original ImmuneToSpellpower card tag.
    def play(s):
        total=s.controller.get_spell_damage(4+s.spellpower)
        return [a for _ in range(total) for a in (Hit(RANDOM_ENEMY_MINION,1),DeathCheckpoint())]


class Wolf:pass
CUSTOM={'BE_154':HumblingJudgment,'BE_284':ColdDarkVoid,'CAP_801':SpectralPersistence,
 'DINO_405':HatchingCeremony,'EDR_262':SpiritBond,'FIR_906':Overheat,'FIR_910':ScorchingWinds,
 'JAIL_866':LethalRecipe,'RLK_048':AntiMagicShell,'TIME_023':BackupPlan,'TIME_216':NewbornLightning,
 'TIME_855':ArcaneBarrage,'TLC_227':LavaFlow,'TLC_441':OutfitTheTeam,'TLC_620':Fortify,
 'CORE_BAR_311':DevouringPlague,'EDR_850pe':Wolf}
ENCHANTS={'LOCAL_DRAWN_22':StatsTwo,'LOCAL_SPECTRAL_23':buff(atk=2,health=3,taunt=True),
 'LOCAL_HATCH_NEXT_END':HatchMarker,'LOCAL_OUTFIT_12':buff(atk=1,health=2),
 'LOCAL_ANTIMAGIC_11':buff(atk=1,health=1,cant_be_targeted_by_spells=True,cant_be_targeted_by_hero_powers=True)}
