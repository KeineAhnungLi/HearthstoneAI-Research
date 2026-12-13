"""Project implementations for legal-standard pool candidates, batch five."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction

class CostOne:cost=SET(1)

ENCHANTS={
 'LOCAL_C5_22':buff(2,2),'LOCAL_C5_11':buff(1,1),
 'LOCAL_C5_HEALTH1':buff(health=1),'LOCAL_C5_HEALTH2':buff(health=2),
 'LOCAL_C5_ATK1':buff(atk=1),'LOCAL_C5_COST1':CostOne,
}
class MoltenFiend:deathrattle=GainArmor(FRIENDLY_HERO,8)
class Armagedillo:play=Buff(FRIENDLY_HAND+MINION+TAUNT,'LOCAL_C5_22')
class HighestMinion(TargetedAction):
    def do(self,source,player):
        choices=[c for c in player.deck if c.type==CardType.MINION]
        if choices:
            cost=max(c.cost for c in choices)
            source.game.queue_actions(source,[ForceDraw(source.game.random.choice([c for c in choices if c.cost==cost]))])
class Taelan:deathrattle=HighestMinion(CONTROLLER)
class Vanguard:
    play=GainArmor(FRIENDLY_HERO,3)
    deathrattle=GainArmor(FRIENDLY_HERO,3)
class CrystalGolem:deathrattle=Heal(FRIENDLY_HERO,3)
class Barkshield:events=Activate(CONTROLLER,FRIENDLY_HERO_POWER).after(Buff(SELF,'LOCAL_C5_HEALTH2'))
class BottomCopy(TargetedAction):
    def do(self,source,player):
        if len(player.deck)>=player.max_deck_size:return
        c=player.card('EDR_978',source=source)
        source.game.queue_actions(source,[Buff(c,'LOCAL_C5_COST1')])
        c.zone=Zone.DECK
        player.deck.remove(c);player.deck.insert(0,c)
class Meadowstrider:deathrattle=BottomCopy(CONTROLLER)
class SewerImp:deathrattle=Hit(ENEMY_CHARACTERS,2)
class Stalwart:
    update=(Count(FRIENDLY_DECK)>=25)&Refresh(SELF,{GameTag.ATK:5})
class Cyborg:
    tags={GameTag.DORMANT:True}
    dormant_turns=3
class DoubleHealth(TargetedAction):
    def do(self,source,target):
        # Add current health rather than maximum health (retains existing damage).
        source.game.queue_actions(source,[Buff(target,'LOCAL_C5_HEALTH1')*target.health])
class BronzeSoldier:play=DoubleHealth(SELF)
class Posterity:play=Buff(SELF,'LOCAL_C5_22')*Count(ALL_MINIONS+DAMAGED)
class Cultist:enrage=Refresh(SELF,{GameTag.ATK:3})
class TarTyrant:update=CurrentPlayer(OPPONENT)&Refresh(SELF,{GameTag.ATK:6})
class Stubborn:deathrattle=Mill(CONTROLLER)*3
class ExtraDamage(TargetedAction):
    def do(self,source,target):target.predamage+=1
class Selfless:events=Predamage(SELF).on(ExtraDamage(SELF))
class TarBlob:deathrattle=Summon(CONTROLLER,'TLC_468t1'),Summon(CONTROLLER,'TLC_468t2')
class Tortolla:
    tags={GameTag.CANT_BE_TARGETED_BY_SPELLS:True,GameTag.CANT_BE_TARGETED_BY_HERO_POWERS:True}
    events=Damage(SELF).on(GainArmor(FRIENDLY_HERO,1),Buff(SELF,'LOCAL_C5_ATK1'))
class FrostImp:play=Freeze(SELF)
class Deceptor:events=Draw(CONTROLLER).on(Summon(CONTROLLER,'TTN_843t1'))
class JoinAttack(TargetedAction):
    def do(self,source,target):
        if source.zone==Zone.PLAY and not source.dead and target.zone==Zone.PLAY and not target.dead:
            # Triggered attack ignores normal attack readiness; does not spend a normal attack.
            spent=source.num_attacks
            source.game.queue_actions(source,[Attack(source,target)])
            source.num_attacks=spent
class Inquisitor:events=Attack(FRIENDLY_HERO,ENEMY_CHARACTERS).after(JoinAttack(Attack.DEFENDER))
class Remnant:
    cost_mod=-Attr(GAME,GameTag.NUM_MINIONS_KILLED_THIS_TURN)
    play=Draw(CONTROLLER)*2
class Stone:
    play=Summon(CONTROLLER,'TSC_076t3'),Summon(CONTROLLER,'TSC_076t2'),Summon(CONTROLLER,'TSC_076t')
class SlingDraw(TargetedAction):
    def do(self,source,player):
        c=player.deck[-1] if player.deck else None
        source.game.queue_actions(source,[Draw(player)])
        if c and c.cost<=2:source.game.queue_actions(source,[Draw(player)])
class HolySling:play=SlingDraw(CONTROLLER)
class Prototype:deathrattle=Buff(FRIENDLY_HAND+MINION,'LOCAL_C5_11')
class ProtoWyrm:events=Play(CONTROLLER,MINION).after(Buff(SELF,'LOCAL_C5_HEALTH1'))
class Buccaneer:update=Find(FRIENDLY_WEAPON)&Refresh(SELF,{GameTag.ATK:2})
class Dryad:deathrattle=ForceDraw(RANDOM(FRIENDLY_DECK+MINION+(COST>=7)))
class CritterKeeper:events=OWN_TURN_END.on(Heal(ALL_HEROES,3))
class BurnAndDraw(TargetedAction):
    def do(self,source,target):
        owner=target.controller
        source.game.queue_actions(source,[Hit(target,5),Draw(owner)])
class Incineration:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=BurnAndDraw(TARGET)
class Ember:deathrattle=Hit(RANDOM_ENEMY_CHARACTER,1)*2
class RememberDraw(TargetedAction):
    def do(self,source,player):
        source.c5_drawn=player.deck[-1] if player.deck else None
        source.game.queue_actions(source,[Draw(player)])
class DiscardRemembered(TargetedAction):
    def do(self,source,player):
        c=getattr(source,'c5_drawn',None)
        if c and c.zone==Zone.HAND and c.controller==player:source.game.queue_actions(source,[Discard(c)])
class Hadrosaur:
    play=RememberDraw(CONTROLLER)
    deathrattle=DiscardRemembered(CONTROLLER)
class Grizzly:play=Buff(SELF,'GIL_623e')*Count(ENEMY_HAND)
class Brute:events=Attack(ENEMY_CHARACTERS,SELF).after(Hit(ENEMY_CHARACTERS,1))

CUSTOM={
 'CORE_SW_068':MoltenFiend,'CORE_WW_329':Armagedillo,'CS3_024':Taelan,
 'BE_572':Vanguard,'BE_861':CrystalGolem,'EDR_470':Barkshield,'EDR_978':Meadowstrider,
 'JAIL_007':SewerImp,'JAIL_311':Stalwart,'TIME_046':Cyborg,'TIME_720':BronzeSoldier,
 'TIME_871':Posterity,'TLC_101':Cultist,'TLC_605':TarTyrant,'TLC_621':Stubborn,
 'CATA_208':Selfless,'TLC_468':TarBlob,'EDR_471':Tortolla,'CATA_612':FrostImp,
 'CORE_TTN_843':Deceptor,'CS3_020':Inquisitor,'END_004':Remnant,
 'CORE_TSC_076':Stone,'JAIL_377':HolySling,'BE_207':Prototype,'BE_255':ProtoWyrm,
 'CORE_WON_351':Buccaneer,'EDR_485':Dryad,'EDR_971':CritterKeeper,'FIR_954':Incineration,
 'TLC_249':Ember,'TLC_603':Hadrosaur,'CORE_GIL_623':Grizzly,'CORE_BT_510':Brute,
}
