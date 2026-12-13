"""Weapon adapters atop original Fireplace combat, damage and action events."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from fireplace.dsl.lazynum import LazyNum
from standard_combat import living


class ConvertHealth(TargetedAction):
    def do(self,s,hero):
        amount=min(5,max(0,hero.health-1))
        # Conversion is neither damage nor loss of max health. It bypasses
        # armor/shield and must not trigger damage or lifesteal events.
        hero.damage+=amount
        if amount:s.game.queue_actions(s,[GainArmor(hero,amount)])
class StoneGauntlet:events=Attack(FRIENDLY_HERO).after(ConvertHealth(FRIENDLY_HERO))
class CommandingClaw:events=Attack(FRIENDLY_HERO).after(Buff(RANDOM_FRIENDLY_MINION,'LOCAL_WEAPON_ATK2'))


class ShuffleLeftmost(TargetedAction):
    def do(self,s,p):
        if p.hand:s.game.queue_actions(s,[Shuffle(p,p.hand[0])])
class PrismaticFangs:
    play=ShuffleLeftmost(CONTROLLER)
    deathrattle=Draw(CONTROLLER)*2


class RuneBonus(TargetedAction):
    def do(self,s,p):
        previous=p.last_card_played
        if not previous:return
        tags=previous.data.tags
        actions=[]
        if tags.get(GameTag.COST_UNHOLY):actions.append(Buff(s,'LOCAL_WEAPON_ATK1'))
        if tags.get(GameTag.COST_BLOOD):actions.append(Buff(s,'LOCAL_WEAPON_DURABILITY1'))
        s.game.queue_actions(s,actions)
class Runesword:play=RuneBonus(CONTROLLER)


class AnotherEnemy(TargetedAction):
    def do(self,s,attacked):
        p=s.controller
        targets=[c for c in p.opponent.characters if c is not attacked and living(c)]
        if targets:s.game.queue_actions(s,[Hit(s.game.random.choice(targets),p.hero.atk)])
class DesecratedSpear:events=Attack(FRIENDLY_HERO,ENEMY_CHARACTERS).after(AnotherEnemy(Attack.DEFENDER))


class DiscardHighest(TargetedAction):
    def do(self,s,p):
        if not p.hand:return
        cost=max(c.cost for c in p.hand)
        s.game.queue_actions(s,[Discard(s.game.random.choice([c for c in p.hand if c.cost==cost]))])
class ChronoClaw:events=Attack(FRIENDLY_HERO).after(DiscardHighest(CONTROLLER))


class PaladinBuff(TargetedAction):
    def do(self,s,p):
        s.game.queue_actions(s,[Buff(c,'LOCAL_WEAPON_22') for c in p.field if living(c) and CardClass.PALADIN in c.data.classes])
class TruthHammer:events=Attack(FRIENDLY_HERO).after(PaladinBuff(CONTROLLER))
class CoinDiscount(LazyNum):
    def evaluate(self,s):return -sum(c.id=='GAME_005' for c in s.controller.hand)
class BlackhandsGlaive:
    cost_mod=CoinDiscount()
    deathrattle=Draw(CONTROLLER)


CUSTOM={'BE_558':StoneGauntlet,'CATA_467':CommandingClaw,'DINO_408':PrismaticFangs,
        'EDR_812':Runesword,'EDR_842':DesecratedSpear,'END_016':ChronoClaw,
        'JAIL_329':TruthHammer,'JAIL_503':BlackhandsGlaive}
ENCHANTS={'LOCAL_WEAPON_ATK2':buff(atk=2),'LOCAL_WEAPON_ATK1':buff(atk=1),
          'LOCAL_WEAPON_DURABILITY1':buff(health=1),'LOCAL_WEAPON_22':buff(2,2)}
