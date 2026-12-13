"""Top-deck effects built on original Fireplace Summon and project auto-cast."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from standard_deck_actions import PutOnTop
from standard_autocast import AutoCastSpell,auto_choices
from standard_combat import living


def replace_hero(card):
    """Adapt Hero.play's transfer without payment, hand events or battlecry."""
    old=card.controller.hero;armor=card.armor
    for attr in ('num_attacks','frozen','damaged_this_turn'):
        setattr(card,attr,getattr(old,attr))
    card._max_health=getattr(old,'_max_health',0)+old.data.health-card.data.health
    for b in old.buffs:
        clone=card.controller.card(b.id);clone.source=b.source
        for attr in ('atk','max_health','_xatk','_xhealth','_xcost','store_card'):
            if hasattr(b,attr):setattr(clone,attr,getattr(b,attr))
        clone.apply(card)
        if b in card.game.active_aura_buffs:
            clone.tick=b.tick;card.game.active_aura_buffs.append(clone)
    card.damage=old.damage;card.armor=old.armor
    card.zone=Zone.PLAY
    if armor:card.game.queue_actions(card,[GainArmor(card,armor)])


class UseTopCard(TargetedAction):
    def do(self,s,p):
        if not p.deck:return  # this is not drawing; an empty deck causes no fatigue
        c=p.deck[-1]
        if not c.is_summonable():return
        if c.type==CardType.SPELL:
            c._topdeck_play=True
            try:s.game.queue_actions(s,[AutoCastSpell(c)])
            finally:c._topdeck_play=False
        elif c.type in (CardType.MINION,CardType.WEAPON):
            s.game.manager.targeted_action(self,s,c)
            s.game.queue_actions(s,[Summon(p,c)])
        elif c.type==CardType.HERO:
            s.game.manager.targeted_action(self,s,c);replace_hero(c)
        else:return  # no unsupported card type is silently discarded
        auto_choices(s.game)
        s.game.process_deaths()
        auto_choices(s.game)


def effect(s,p,cid):
    if cid!='EDR_031':return False
    # Re-evaluate controller AND deck top on each step, after intervening
    # draws/shuffles/deaths/control changes. Keep resolving if the source dies.
    s.game.queue_actions(s,[UseTopCard(CONTROLLER)*3]);return True


class EnemyDeckChoice(TargetedAction):
    TARGET=ActionArg();MINIONS=ActionArg()
    def do(self,s,p,minions):
        owner=p.opponent
        candidates=[c for c in owner.deck if not minions or c.type==CardType.MINION]
        if minions:candidates=list({c.id:c for c in candidates}.values())
        if not candidates:return
        offered=s.game.random.sample(candidates,min(3,len(candidates)))
        choice=Choice(p,offered).then(PutOnTop(owner,Choice.CARD))
        choice.choice_kind='inspect_enemy_deck';choice.title='选择置于对手牌库顶的牌'
        choice.description='仅你可见候选；选中的原卡移至对手牌库顶，其余牌留在牌库，不抽牌。'
        s.game.queue_actions(s,[choice])


class DestroyTwo(TargetedAction):
    def do(self,s,p):
        targets=[c for c in p.opponent.field if living(c)]
        s.game.queue_actions(s,[Destroy(c) for c in s.game.random.sample(targets,min(2,len(targets)))])
        s.game.process_deaths()


class RandomSpellOnTop(TargetedAction):
    def do(self,s,p):
        from generation_pools import playable_ids
        ids=playable_ids('spell')
        if ids:s.game.queue_actions(s,[PutOnTop(p.opponent,s.game.random.choice(ids))])


class DestroyTopFive(TargetedAction):
    def do(self,s,p):
        if p.deck:return
        s.game.queue_actions(s,[Destroy(c) for c in list(reversed(p.opponent.deck[-5:]))])


class HighAltitude:play=EnemyDeckChoice(CONTROLLER,False)
class Frame:play=DestroyTwo(CONTROLLER),EnemyDeckChoice(CONTROLLER,True)
class MerchSeller:events=OWN_TURN_END.on(RandomSpellOnTop(CONTROLLER))
class EndOmen:play=DestroyTopFive(CONTROLLER)
CUSTOM={'TLC_521':HighAltitude,'CAP_403':Frame,'CORE_ETC_111':MerchSeller,'END_035':EndOmen}
