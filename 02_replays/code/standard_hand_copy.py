"""Forward-zone copies retain enchantments (official 12.0 mechanics rules)."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from hearthstone.enums import SpellSchool


def run(s,a):return s.game.queue_actions(s,a)


class CopyPool(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg()
    def do(self,s,p,pool):
        if pool=='enemy_deck':cs=list(p.opponent.deck)
        elif pool=='lowest_enemy_hand':
            cs=list(p.opponent.hand)
            if cs:cs=[c for c in cs if c.cost==min(x.cost for x in cs)]
        elif pool=='own_deathrattle':cs=[c for c in p.hand if c.type==CardType.MINION and c.has_deathrattle and c.id!=s.id]
        else:raise ValueError(pool)
        if cs:run(s,[Give(p,ExactCopy(None).copy(s,s.game.random.choice(cs)))])
class MindConjurer:play=CopyPool(CONTROLLER,'enemy_deck')
class WilySatyr:play=CopyPool(CONTROLLER,'lowest_enemy_hand')
class NothSpy:deathrattle=CopyPool(CONTROLLER,'own_deathrattle')


class SelectCopy(TargetedAction):
    TARGET=ActionArg();ENEMY=ActionArg()
    def do(self,s,p,enemy):
        if enemy:
            # Discover selects unique identities; the original entity stays in
            # its owner's hand. Preview copies cannot mutate that hidden hand.
            pool=list({(c.id,getattr(c,'assemble_recipe',None)):c for c in p.opponent.hand}.values())
            cs=[ExactCopy(None).copy(s,c) for c in s.game.random.sample(pool,min(3,len(pool)))]
        else:cs=[c for c in p.hand if c.type==CardType.SPELL and c.data.spell_school==SpellSchool.FEL]
        if not cs:return
        choice=Choice(p,cs).then(Give(p,Choice.CARD) if enemy else CopyChosen(Choice.CARD))
        choice.choice_kind='hand_copy' if enemy else 'hand_select'
        choice.title='似曾相识：选择一张对手手牌的复制' if enemy else '选择一张邪能法术复制'
        choice.description='保留当前附魔，原牌不移走。候选仅你可见。'
        run(s,[choice])
class CopyChosen(TargetedAction):
    def do(self,s,c):run(s,[Give(s.controller,ExactCopy(None).copy(s,c))])
class DejaVu:play=SelectCopy(CONTROLLER,True)
class MalignantMutant:play=SelectCopy(CONTROLLER,False)


class OneCostDrawCopy(TargetedAction):
    def do(self,s,c):
        clone=ExactCopy(None).copy(s,c)
        run(s,[Buff(clone,'LOCAL_COPY_ONE_COST'),Give(s.controller,clone)])
class Alabaster:events=Draw(OPPONENT).on(OneCostDrawCopy(Draw.CARD))
class OneCost:
    cost=SET(1)
    events=REMOVED_IN_PLAY


CUSTOM={'CORE_EX1_193':MindConjurer,'TIME_039':DejaVu,'BE_541':NothSpy,
        'CATA_697':MalignantMutant,'EDR_521':WilySatyr,'CORE_SCH_717':Alabaster}
ENCHANTS={'LOCAL_COPY_ONE_COST':OneCost}
