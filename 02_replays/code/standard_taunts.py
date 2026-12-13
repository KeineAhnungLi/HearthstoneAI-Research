"""Taunt-pool adapters: lifecycle, draw summons, private guessing, bounded pools."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from fireplace.player import Player
from fireplace.card import Minion,Hero,Spell,Secret,HeroPower,Weapon
from standard_hand_entry import HandEntryMixin
from fireplace.entity import boolean_property,int_property
from hearthstone.enums import Rarity
from standard_choices import StandardDiscover

ENCHANTS={'LOCAL_C6_33':buff(3,3),'LOCAL_C6_HP4':buff(health=4)}
BONUSES=('taunt','windfury','divine_shield','poisonous','elusive','rush','lifesteal','reborn')
BONUS_NAMES={'taunt':'嘲讽','windfury':'风怒','divine_shield':'圣盾','poisonous':'剧毒',
 'elusive':'扰魔','rush':'突袭','lifesteal':'吸血','reborn':'复生'}
class RotateBonuses(TargetedAction):
    def do(self,source,target):
        chosen=source.game.random.sample(BONUSES,2)
        # Replace innate keywords only; separately granted enchantments remain intact.
        for key in BONUSES:
            if key=='elusive':
                target.cant_be_targeted_by_abilities=key in chosen
                target.cant_be_targeted_by_hero_powers=key in chosen
            else:setattr(target,key,key in chosen)
class Monstrosity:
    tags={GameTag.CANT_BE_TARGETED_BY_SPELLS:True,GameTag.CANT_BE_TARGETED_BY_HERO_POWERS:True}
    class Hand:events=BeginTurn(ALL_PLAYERS).on(RotateBonuses(SELF))
class Phantasmal:deathrattle=Shuffle(CONTROLLER,'EDR_260t')*2
class DrawSummon(TargetedAction):
    def do(self,source,player):
        # A full battlefield leaves the drawn minion in hand; still draw its replacement.
        source.game.queue_actions(source,[Summon(player,source),Draw(player)])
class Illusion:draw=DrawSummon(CONTROLLER)
class SurvivorEffect(TargetedAction):
    def do(self,source,target):
        if target.controller.hero.damaged_this_turn:
            source.game.queue_actions(source,[Buff(target,'LOCAL_C6_33')])
class Survivor:play=SurvivorEffect(SELF)

class DamageBoundary:
    def _hit(self,amount):
        # A lethal hit still emits its damage event; a later nested hit cannot
        # damage that same dead entity again or revive a self-damage loop.
        # Check here as well as get_damage: legacy spellpower can turn the
        # latter's immune-target zero back into positive damage.
        if self.dead or self.immune or getattr(self,'dormant',False):return 0
        return super()._hit(amount)

class StandardMinion(HandEntryMixin,DamageBoundary,Minion):
    silenceable_attributes=Minion.silenceable_attributes+('spellpower','mega_windfury')
    @property
    def asleep(self):
        # Start-of-turn events precede Fireplace's turns_in_play increment.
        # A minion awakened by one of those events is still freshly awakened.
        if self.zone==Zone.PLAY and getattr(self,'awakened_turn',None)==self.game.turn and not self.charge and not self.rush:
            return True
        return super().asleep
    @property
    def attack_targets(self):
        targets=super().attack_targets
        if self.rush and not self.charge and getattr(self,'awakened_turn',None)==self.game.turn:
            return [c for c in targets if c.type==CardType.MINION]
        return targets
    def is_summonable(self):
        # Mana-spend triggers run before Play moves its minion onto the field.
        # Its reserved slot must already count toward the seven-minion limit.
        reserved=getattr(self.controller,'paying_minion',None)
        if reserved is not None and reserved is not self and len(self.controller.field)>=6:return False
        return super().is_summonable()
    def requires_target(self):
        if self.id=='CS3_022' and not getattr(self,'assemble_recipe',None) and not self.controller.weapon:return False
        return super().requires_target()
    def get_damage(self,amount,target):
        from standard_candidates12 import pirate_damage
        return pirate_damage(self,super().get_damage(amount,target),target)
    def _set_zone(self,zone):
        was_play=self.zone==Zone.PLAY
        if self.id=='EDR_487' and self.zone==Zone.HAND and zone==Zone.DECK and not getattr(self,'_wallow_sweet_dreams',False):
            from standard_wallow import reset_backwards
            reset_backwards(self)
        if was_play and zone in (Zone.HAND,Zone.DECK) and not self.keep_buff:
            from standard_hand_entry import reset_minion_base
            reset_minion_base(self)
        super()._set_zone(zone)
        if was_play and zone in (Zone.HAND,Zone.DECK):
            self.dormant_turns=self.data.scripts.dormant_turns
            self.dormant=bool(self.data.tags.get(GameTag.DORMANT))
        from standard_assemble_stateful import recruit_entry
        recruit_entry(self)
        if not was_play and zone==Zone.PLAY:
            from standard_colossal import enter
            enter(self)
    @property
    def races(self):
        # Older Fireplace only reads CARDRACE, losing modern dual tribes.
        if self.race==Race.ALL:return [Race.BEAST,Race.DEMON,Race.DRAGON,Race.ELEMENTAL,
            Race.MECHANICAL,Race.MURLOC,Race.PIRATE,Race.TOTEM,Race.QUILBOAR,Race.NAGA,Race.UNDEAD,Race.DRAENEI]
        return list(dict.fromkeys([self.race]+list(self.data.races)))

class StandardHero(HandEntryMixin,DamageBoundary,Hero):
    divine_shield=boolean_property('divine_shield')
    def play(self,target=None,index=None,choose=None):
        old=self.controller.hero
        # Hero cards replace the identity and power, not the character's
        # remaining attacks, freeze or accumulated damage. Hero.play already
        # migrates buffs, health damage and armor before resolving battlecry.
        for attr in ('num_attacks','frozen','damaged_this_turn'):
            setattr(self,attr,getattr(old,attr))
        self._max_health=getattr(old,'_max_health',0)+old.data.health-self.data.health
        return super().play(target,index,choose)
    def _hit(self,amount):
        if self.dead or self.immune:return 0
        if self.divine_shield and amount>0:
            self.game.cheat_action(self,[LosesDivineShield(self)])
            return 0
        return super()._hit(amount)

class HeroElusiveTargets:
    @property
    def play_targets(self):
        flag='cant_be_targeted_by_abilities' if self.type==CardType.SPELL else 'cant_be_targeted_by_hero_powers'
        return [c for c in super().play_targets if c.type!=CardType.HERO or not getattr(c,flag,False)]

class SpellOwnDamage:
    spellpower=int_property('spellpower')
    def get_damage(self,amount,target):
        if not self.immune_to_spellpower:amount+=self.spellpower
        return super().get_damage(amount,target)

class StandardSpell(HandEntryMixin,HeroElusiveTargets,SpellOwnDamage,Spell):pass
class StandardSecret(HandEntryMixin,HeroElusiveTargets,SpellOwnDamage,Secret):pass
class StandardWeapon(HandEntryMixin,Weapon):pass
class StandardHeroPower(HeroElusiveTargets,HeroPower):pass

class StandardPlayer(Player):
    from standard_effects import AddCorpse
    base_events=[Death(FRIENDLY+MINION).on(AddCorpse(CONTROLLER,Death.ENTITY))]

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        # Violet Hold developer Q&A raises the in-match deck cap to 99.
        # This does not change the separate deck-construction validation.
        self.max_deck_size=99

    @property
    def entities(self):
        yield from super().entities
        from standard_second_power import secondary
        c=secondary(self)
        if c:yield from c.entities

    def can_pay_cost(self,card):
        if card.id=='JAIL_446hp':return getattr(self,'corpses',0)>=card.cost
        return super().can_pay_cost(card)

    def pay_cost(self,source,amount):
        source.last_play_cost=amount
        if source.id=='JAIL_446hp':
            if getattr(self,'corpses',0)<amount:raise ValueError('残骸不足')
            self.corpses-=amount
            return amount
        previous=getattr(self,'paying_minion',None)
        if source.type==CardType.MINION and source.zone==Zone.HAND:self.paying_minion=source
        try:return super().pay_cost(source,amount)
        finally:self.paying_minion=previous

    def card(self,*args,**kwargs):
        card=super().card(*args,**kwargs)
        if isinstance(card,Minion):card.__class__=StandardMinion
        elif isinstance(card,Hero):card.__class__=StandardHero
        elif isinstance(card,Weapon):card.__class__=StandardWeapon
        elif type(card) is Secret:card.__class__=StandardSecret
        elif type(card) is Spell:card.__class__=StandardSpell
        elif isinstance(card,HeroPower):card.__class__=StandardHeroPower
        if card.id=='JAIL_446hp':
            from standard_second_power import SecondaryHeroPower
            card.__class__=SecondaryHeroPower
        return card

    def prepare_for_game(self):
        from fireplace import cards
        original=list(self.starting_deck)
        if 'JAIL_384' in original:
            extra=[cid for cid in original if cid!='JAIL_384' and cards.db[cid].rarity==Rarity.LEGENDARY]
            self.starting_deck=original+extra
        # Opening hand must be drawn from the expanded deck, not copy after mulligan.
        super().prepare_for_game()
class Hogger:pass
class PlainTauntDiscover(StandardDiscover):
    pool='taunt'
    grant_taunt_buff=False
class Stonehill:play=PlainTauntDiscover(CONTROLLER)
class DragonResummons(TargetedAction):
    def do(self,source,player):
        from generation_pools import playable_ids
        ids=playable_ids('dragon',destination='board')
        deaths=getattr(player,'c6_ysondre_deaths',0)
        for _ in range(deaths):
            if not ids or len(player.field)>=7:break
            source.game.queue_actions(source,[Summon(player,source.game.random.choice(ids))])
class Ysondre:deathrattle=DragonResummons(CONTROLLER)

class GuessChoice(Choice):
    choice_kind='guess'
    title='检视：猜出对手手牌'
    description='选择你认为在对手手牌中的卡牌；猜中使该随从获得 +4 生命值。不会获取卡牌。'
    def choose(self,card):
        correct=card.id in self.hand_ids
        super().choose(card)
        if correct and self.source.zone==Zone.PLAY and not self.source.dead:
            self.source.game.queue_actions(self.source,[Buff(self.source,'LOCAL_C6_HP4')])
class ForefatherGuess(TargetedAction):
    def do(self,source,player):
        opponent=player.opponent
        if not opponent.hand:return
        hand_ids={c.id for c in opponent.hand}
        correct=source.game.random.choice(list(opponent.hand)).id
        decoys=sorted({c.id for c in opponent.deck if c.id not in hand_ids})
        if len(decoys)<2:
            decoys=sorted({c.id for c in opponent.starting_deck if c.id not in hand_ids})
        ids=[correct]+source.game.random.sample(decoys,min(2,len(decoys)))
        source.game.random.shuffle(ids)
        choice=GuessChoice(player,[player.card(cid,source=source) for cid in ids])
        choice.hand_ids=hand_ids
        source.game.queue_actions(source,[choice])
class Forefather:play=ForefatherGuess(CONTROLLER)
CUSTOM={'CATA_206':Monstrosity,'EDR_260':Phantasmal,'EDR_260t':Illusion,
 'END_019':Survivor,'JAIL_384':Hogger,'Core_UNG_072':Stonehill,'EDR_465':Ysondre,'TIME_041':Forefather}
