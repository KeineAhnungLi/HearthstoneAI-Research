from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,GameAction
from hearthstone.enums import Zone,Race

def run(s,actions):return s.game.queue_actions(s,actions)

class OutsideEdges(TargetedAction):
    def do(self,s,p):
        field=[c for c in p.opponent.field if not c.dead and not c.dormant]
        selected=field[:1]+(field[-1:] if len(field)>1 else [])
        run(s,[Hit(c,5) for c in selected])
class Torrent:
    play=OutsideEdges(CONTROLLER)
    outcast=OutsideEdges(CONTROLLER),OutsideEdges(CONTROLLER)

class TribeDamage(TargetedAction):
    def do(self,s,target):
        tribes=set(target.races)-{Race.INVALID}
        targets=[c for p in s.game.players for c in p.field if not c.dead and not c.dormant
                 and (c is target or tribes&(set(c.races)-{Race.INVALID}))]
        run(s,[Hit(c,3) for c in targets])
class Fumigate:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=TribeDamage(TARGET)
class Nestmatron:play=Find(FRIENDLY_HAND+DRAGON)&FillMana(CONTROLLER,2)
class SpellTutor(TargetedAction):
    def do(self,s,p):
        from standard_kindred import draw_matching
        draw_matching(s,lambda c:c.type==CardType.SPELL and c.cost>=5)
class Trickster:deathrattle=SpellTutor(CONTROLLER)
class FlowerVendor:events=OWN_TURN_END.on(Buff(RANDOM(FRIENDLY_MINIONS+DRAGON-SELF),'LOCAL_ASM_11'))
class WarpedProphet:
    update=Find(SELF+DAMAGED)&Refresh(SELF,buff='LOCAL_ENRAGE_SPELL2')
class SerpentCopy(TargetedAction):
    def do(self,s,p):
        matches=[c for c in p.hand if c is not s and c.type==CardType.MINION and {Race.ELEMENTAL,Race.DRAGON}&set(c.races)]
        if matches:run(s,[Give(p,ExactCopy(None).copy(s,s.game.random.choice(matches)))])
class CloudSerpent:play=SerpentCopy(CONTROLLER)
class Fogsail:
    requirements={PlayReq.REQ_TARGET_IF_AVAILABLE:0,PlayReq.REQ_NONSELF_TARGET:0}
    play=Find(FRIENDLY_WEAPON)&Hit(TARGET,2)
class Skipper:events=EndTurn(ALL_PLAYERS).on(Give(EndTurn.PLAYER,'GAME_005'))
class OpponentChest(TargetedAction):
    def do(self,s,p):
        # Construct under the recipient: legacy Summon checks the card's
        # current controller's field capacity before changing controllers.
        run(s,[Summon(p,p.card('TIME_713t',source=s))])
class Hooktail:play=OpponentChest(OPPONENT)
class FillCoins(TargetedAction):
    def do(self,s,p):run(s,[Give(p,'GAME_005') for _ in range(p.max_hand_size-len(p.hand))])
class Chest:deathrattle=FillCoins(OPPONENT)
class Engineer:pass
class Crowley:play=Summon(CONTROLLER,'CAP_107t')*2
class Cannonmaster:play=Give(CONTROLLER,'CAP_107t')
class FireCannon(TargetedAction):
    def do(self,s,p):
        shots=1+sum(c.id=='CAP_106' and not c.dead and not c.silenced and not c.dormant for c in p.field)
        run(s,[Hit(RANDOM_ENEMY_CHARACTER,1) for _ in range(shots)])
class Cannoneer:events=OWN_TURN_END.on(FireCannon(CONTROLLER))

class Spellwing:deathrattle=Give(CONTROLLER,'EX1_277')
class Missiles:play=Hit(RANDOM_ENEMY_CHARACTER,1)*3
class Squirrel:deathrattle=Shuffle(CONTROLLER,'SW_439t')*4
class Acorn:
    play=Summon(CONTROLLER,'SW_439t2')
    draw=CastSpell(SELF),Draw(CONTROLLER)
class SkipperDragon:play=Shuffle(CONTROLLER,'TIME_025t')*2
class TimeRift:
    play=Hit(FRIENDLY_HERO,3)
    draw=CastSpell(SELF),Draw(CONTROLLER)
class Ecologist:deathrattle=Give(CONTROLLER,'TLC_813')
class TendrilsAction(TargetedAction):
    def do(self,s,target):run(s,[Buff(target,'LOCAL_ASM_HP2' if target.controller==s.controller else 'LOCAL_HP_MINUS2')])
class Tendrils:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=TendrilsAction(TARGET)

class AwakenSooner(TargetedAction):
    def do(self,s,target):
        if target.dormant and target.dormant_turns>0:
            target.dormant_turns-=1
            if target.dormant_turns==0:run(s,[Awaken(target)])
class Timelord:
    tags={GameTag.DORMANT:True}
    dormant_turns=5
    # Explicitly pinned to the catalogue snapshot, not the newest vendor enum.
    dormant_events=Play(CONTROLLER,FuncSelector(lambda entities,s:[c for c in entities if int(c.data.card_set)==1994])).after(AwakenSooner(SELF))

def pirate_damage(s,amount,target):
    if amount<=0:return amount
    p=s.controller
    if p.current_player and Race.PIRATE in s.races and not target.immune and not getattr(target,'dormant',False):
        amount+=sum(c.id=='CAP_104' and not c.dead and not c.silenced and not c.dormant for c in p.field)
    return amount

CUSTOM={'CATA_533':Torrent,'TLC_901':Fumigate,'CATA_111':Nestmatron,'EDR_571':Trickster,
 'EDR_889':FlowerVendor,'END_022':WarpedProphet,'TLC_888':CloudSerpent,'CS3_022':Fogsail,
 'TIME_054':Skipper,'TIME_713':Hooktail,'TIME_713t':Chest,
 'CAP_104':Engineer,'CAP_106':Crowley,'CAP_107':Cannonmaster,'CAP_107t':Cannoneer,
 'CORE_DRG_107':Spellwing,'EX1_277':Missiles,'CORE_SW_439':Squirrel,'SW_439t':Acorn,
 'TIME_025':SkipperDragon,'TIME_025t':TimeRift,'TLC_820':Ecologist,'TLC_813':Tendrils,'TIME_063':Timelord}
ENCHANTS={'LOCAL_HP_MINUS2':buff(health=-2),'LOCAL_ENRAGE_SPELL2':buff(spellpower=2)}
