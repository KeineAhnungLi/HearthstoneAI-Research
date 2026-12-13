"""Project spell execution from effects, including deathrattle sources.

Reuse Fireplace targeting/actions without paying mana or broadcasting a hand
Play. Automated choices are resolved only inside this cast, never by hiding a
pre-existing human choice.
"""
from fireplace.cards.utils import *
from fireplace.actions import CastSpell,TargetedAction,GameAction,ExtraBattlecry
from hearthstone.enums import Zone,CardType


def auto_choices(game):
    while game.pending_choice():
        choice=game.pending_choice()
        if not choice.cards:raise RuntimeError('自动施法遇到空选择')
        selected=game.random.choice(choice.cards)
        choice.choose(selected)
        game.resume_choice(choice)


class AutoCastSpell(CastSpell):
    SPELL=CardArg();SPELL_TARGET=CardArg()
    def do(self,source,card,targets):
        if card.type!=CardType.SPELL:raise ValueError('自动施法仅接受法术')
        game=source.game;p=card.controller
        if game.pending_choice():raise RuntimeError('自动施法不能覆盖待完成选择')
        if not card.is_summonable():return
        if card.data.choose_cards and not card.choose_cards:
            card.choose_cards.extend(p.card(cid,source=card,parent=card) for cid in card.data.choose_cards)
        variant=game.random.choice(card.choose_cards) if card.must_choose_one else card
        # No hand / mana / own-turn validation: effects cast for free, including
        # on the opponent's turn. A genuinely missing required target fizzles.
        legal=list(variant.targets)
        for target in targets:
            if variant.requires_target():
                if not legal:return
                if target not in legal:target=game.random.choice(legal)
            else:target=None
            card.target=target;card.zone=Zone.PLAY
            game.manager.targeted_action(self,source,card,target)
            if card.twinspell:game.queue_actions(card,[Give(p,card.twinspell_copy)])
            game.queue_actions(card,[Battlecry(variant,target)])
            auto_choices(game)
            game.process_deaths()
            auto_choices(game)


class CastFixed(TargetedAction):
    TARGET=ActionArg();CARD=ActionArg()
    def do(self,s,p,cid):s.game.queue_actions(s,[AutoCastSpell(p.card(cid,source=s))])


class CastRandomStandard(TargetedAction):
    TARGET=ActionArg();COST=ActionArg()
    def do(self,s,p,cost):
        from generation_pools import playable_ids
        ids=playable_ids('cost_spell',cost=cost)
        if ids:s.game.queue_actions(s,[AutoCastSpell(p.card(s.game.random.choice(ids),source=s))])


class DeathCheckpoint(GameAction):
    def do(self,s):s.game.process_deaths(force=True)


def battle_combo(action,source,card,target):
    """Opu's battlecry and combo are distinct triggers, each with its own repeat.

    Official 34.0 fix: resolve minion deaths between those triggers. A Brann
    effect doubles only the battlecry; Shark-style combo effects are separate.
    """
    recipe=getattr(card,'assemble_recipe',None)
    top=recipe[1] if recipe else card.id
    if top!='TLC_522':return False
    p=source.controller
    source.game.manager.targeted_action(action,source,card,target)
    source.target=target
    battle=card.get_actions('play')
    extra=not isinstance(action,ExtraBattlecry)
    from standard_darkgift import double_battlecry
    battle_count=2 if extra and (p.extra_battlecries or p.minion_extra_battlecries or double_battlecry(card)) else 1
    combo_count=(2 if p.minion_extra_combos else 1) if extra and p.combo else 0
    actions=[]
    for _ in range(battle_count):actions.extend([*battle,DeathCheckpoint()])
    for _ in range(combo_count):actions.extend([*card.get_actions('combo'),DeathCheckpoint()])
    source.game.main_power(source,actions,target)
    if card.overload:source.game.queue_actions(card,[Overload(p,card.overload)])
    return True
