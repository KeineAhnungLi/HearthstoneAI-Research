"""Project card scripts and hand actions; upstream Fireplace is left untouched."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Draw,SpendMana,Deathrattle
from hearthstone.enums import Zone

PREPARED='LOCAL_PREPARED'
class PreparedDiscount:
    cost=lambda self,i:i-self._xcost
    events=REMOVED_IN_PLAY
class Discount:
    cost=lambda self,i:i-self._xcost
    events=REMOVED_IN_PLAY

def prepared_buff(card):return next((b for b in card.buffs if b.id==PREPARED),None)
def locked(card):
    marker=prepared_buff(card)
    return bool(marker and marker.store_card==card.game.turn)

def hand_actions(card):
    from standard_batch8 import PREPARE,TRADE
    p=card.controller
    if card.zone!=Zone.HAND or not p.current_player or p.choice or locked(card):return []
    result=[]
    traits=None
    if getattr(card,'assemble_recipe',None):
        from standard_assemble_manifest import HALVES
        traits=HALVES[card.assemble_recipe[1]][1].split()
    can_trade='trade' in traits if traits is not None else card.id in TRADE
    can_prepare='prepare' in traits if traits is not None else card.id in PREPARE
    if can_trade and p.mana>=1 and p.deck:result.append(('trade','交易（1 法力）'))
    if can_prepare and p.mana>=1 and card.cost>0 and not prepared_buff(card):
        result.append(('prepare',f'预备（投入 {min(p.mana,card.cost-1)} 法力）'))
    return result

def prepare(card):
    if 'prepare' not in dict(hand_actions(card)):raise ValueError('不能预备此卡')
    p=card.controller;spent=min(p.mana,card.cost-1);discount=spent+1
    p.game.queue_actions(card,[SpendMana(p,spent),Buff(card,PREPARED,_xcost=discount,store_card=p.game.turn)])
    for other in list(p.hand):
        if other.id=='JAIL_453':p.game.queue_actions(card,[Buff(other,'LOCAL_HAND_DISCOUNT',_xcost=discount)])
    return spent

def trade(card):
    if 'trade' not in dict(hand_actions(card)):raise ValueError('不能交易此卡')
    p=card.controller;drawn=p.deck[-1]
    p.game.queue_actions(card,[SpendMana(p,1)])
    # Insert without shuffling existing order; the replacement is not this card.
    card.zone=Zone.DECK;p.deck.remove(card)
    p.deck.insert(p.game.random.randrange(len(p.deck)+1),card)
    p.game.queue_actions(card,[Draw(p,drawn)])

class Viper:play=Destroy(ENEMY_WEAPON)
class Librarian:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_IF_AVAILABLE:0}
    play=Silence(TARGET)
class Turtles:
    requirements={PlayReq.REQ_NUM_MINION_SLOTS:1}
    play=Summon(CONTROLLER,'SW_429t')*2
class LegendaryDestroy:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_LEGENDARY_TARGET:0}
    play=Destroy(TARGET)
class CatchUp(TargetedAction):
    def do(self,source,p):source.game.queue_actions(source,[GainEmptyMana(p,max(0,p.opponent.max_mana-p.max_mana))])
class Cultivator:play=CatchUp(CONTROLLER)
class Smuggler:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0,PlayReq.REQ_TARGET_IF_AVAILABLE:0}
    play=Buff(TARGET,'LOCAL_SMUGGLER')
class Swimmer:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0,PlayReq.REQ_TARGET_IF_AVAILABLE:0,PlayReq.REQ_TARGET_WITH_DEATHRATTLE:0}
    play=Deathrattle(TARGET)
class Securitybot:play=Buff(FRIENDLY_MINIONS-SELF,'LOCAL_FOUNDATION_11')
class HoldThem:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Buff(TARGET,'LOCAL_HOLD_THEM')
class Auctioneer:events=OWN_SPELL_PLAY.on(Draw(CONTROLLER))
class Nathrezim:
    tags={GameTag.TAUNT:True}
    update=Refresh(IN_HAND+MINION,{GameTag.COST:2})
class Veteran:pass
class SawbonesAction(TargetedAction):
    def do(self,source,p):
        targets=[c for c in p.field if c is not source and not c.dormant]
        source.game.queue_actions(source,[Destroy(c) for c in targets])
        count=sum(c.dead or c.zone==Zone.GRAVEYARD for c in targets)
        source.game.queue_actions(source,[Draw(p)*count])
        p.used_mana=max(0,p.used_mana-count)
class Sawbones:play=SawbonesAction(CONTROLLER)
class JudgmentAction(TargetedAction):
    def do(self,source,target):
        attack,health=target.atk,target.health
        for c in list(source.game.board):
            if not c.dormant:source.game.queue_actions(source,[Buff(c,'LOCAL_FIXED_STATS',_xatk=attack,_xhealth=health)])
class FixedStats:
    atk=lambda self,i:self._xatk
    max_health=lambda self,i:self._xhealth
class Judgment:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=JudgmentAction(TARGET)
class Nova:play=Hit(ENEMY_MINIONS,2),Heal(FRIENDLY_CHARACTERS,2)
class GreaterHeal:
    requirements={PlayReq.REQ_FRIENDLY_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Heal(TARGET,12),Draw(CONTROLLER)
class VoidShard:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,4)
class Ruin:play=Destroy(ALL_MINIONS+(ATK>=5))
class Hex:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Morph(TARGET,'hexfrog')
class Dragonbane:events=Activate(CONTROLLER,FRIENDLY_HERO_POWER).after(Hit(RANDOM_ENEMY_CHARACTER,5))
class Runaway:events=OWN_TURN_END.on(Hit(RANDOM_ENEMY_MINION,10))
class Mend:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=FullHeal(TARGET),Draw(CONTROLLER)
class Siphon:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Destroy(TARGET),GainArmor(FRIENDLY_HERO,8)
class Mosquito:events=OWN_TURN_END.on(Buff(FRIENDLY_MINIONS-SELF,'LOCAL_FOUNDATION_ATK'))
class CorpseAction(TargetedAction):
    def do(self,source,p):
        from standard_assemble_stateful import gain_corpses
        gain_corpses(p,1)
class Bagger:play=CorpseAction(CONTROLLER)
def spend_corpses(p,n):
    if getattr(p,'corpses',0)<n:return False
    p.corpses-=n;p.corpses_spent=getattr(p,'corpses_spent',0)+n
    return True
class BloodTapAction(TargetedAction):
    def do(self,source,p):
        n=2 if spend_corpses(p,2) else 1
        source.game.queue_actions(source,[Buff(FRIENDLY_HAND+MINION,'LOCAL_FOUNDATION_11')*n])
class BloodTap:play=BloodTapAction(CONTROLLER)
class TombAction(TargetedAction):
    def do(self,source,p):
        reborn=spend_corpses(p,4)
        for _ in range(2):
            token=p.card('RLK_118t3',source)
            if reborn:token.reborn=True
            source.game.queue_actions(source,[Summon(p,token)])
class Tomb:
    requirements={PlayReq.REQ_NUM_MINION_SLOTS:1}
    play=TombAction(CONTROLLER)
class MarrowAction(TargetedAction):
    def do(self,source,p):
        n=min(5,getattr(p,'corpses',0));spend_corpses(p,n)
        source.game.queue_actions(source,[Hit(RANDOM_ENEMY_CHARACTER,2)*n])
class Marrow:play=MarrowAction(CONTROLLER)
class CommanderAction(TargetedAction):
    def do(self,source,p):
        n=min(6,7-len(p.field),getattr(p,'corpses',0));spend_corpses(p,n)
        source.game.queue_actions(source,[Summon(p,'RLK_506t')*n])
class Commander:play=CommanderAction(CONTROLLER)
class Frostwyrm:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,5),Freeze(ENEMY_MINIONS),Summon(CONTROLLER,'RLK_063t')
class Banana:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Buff(TARGET,'EX1_014te')

ENCHANTS={PREPARED:PreparedDiscount,'LOCAL_HAND_DISCOUNT':Discount,'LOCAL_SMUGGLER':buff(atk=2,rush=True),'LOCAL_HOLD_THEM':buff(5,5,lifesteal=True),'LOCAL_FOUNDATION_11':buff(1,1),'LOCAL_FOUNDATION_ATK':buff(atk=1),'LOCAL_FIXED_STATS':FixedStats}
CUSTOM=dict(zip(['CORE_SW_072','CORE_SW_066','CORE_SW_429','CATA_203','TLC_255','JAIL_998','JAIL_395','JAIL_457','JAIL_913','JAIL_718','JAIL_890','JAIL_453','JAIL_444','JAIL_326','CORE_CS1_112','CORE_CFM_604','CORE_SW_442','CORE_EX1_197','CORE_EX1_246','CORE_DRG_256','CORE_YOP_034','BE_228','CATA_302','EDR_531','EDR_816','RLK_503','CORE_RLK_712','CORE_RLK_118','CORE_RLK_505','CORE_RLK_506','CORE_RLK_063'],[Viper,Librarian,Turtles,LegendaryDestroy,Cultivator,Smuggler,Swimmer,Securitybot,HoldThem,Auctioneer,Nathrezim,Veteran,Sawbones,Judgment,Nova,GreaterHeal,VoidShard,Ruin,Hex,Dragonbane,Runaway,Librarian,Mend,Siphon,Mosquito,Bagger,BloodTap,Tomb,Marrow,Commander,Frostwyrm]))
CUSTOM.update({'EX1_014t':Banana,'EX1_014te':buff(1,1)})
