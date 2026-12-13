"""Timed player enchantments, ordered with the engine's other event listeners."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_auras_manifest import NEW,PALADIN_AURAS


def run(s,a):return s.game.queue_actions(s,a)
def marker(cid):return 'LOCAL_AURA_'+cid
MARKERS={marker(cid):cid for cid in NEW}


def active(p):return [b for b in p.buffs if b.id in MARKERS]
def has_aura(p):return any(MARKERS[b.id] in PALADIN_AURAS for b in active(p))
def cleanup(game):
    # Expiry follows the entire phase, so the final turn's other effects still
    # see the Aura regardless of its place in the trigger order.
    for p in game.players:
        for b in active(p):
            if b.store_card<=0:b.remove()
def public(p):
    return [{'id':MARKERS[b.id],'name':b.source.data.name,'remaining':max(0,b.store_card),
             'aura':MARKERS[b.id] in PALADIN_AURAS,
             'durationUnit':'enemy_turns' if MARKERS[b.id]=='TTN_851' else 'triggers' if MARKERS[b.id]=='END_011' else 'own_turns'} for b in active(p)]


class StartAura(TargetedAction):
    def do(self,s,p):run(s,[Buff(p,marker(s.id),store_card=s.data.tags.get(GameTag.TAG_SCRIPT_DATA_NUM_1,3))])
class AuraSpell:play=StartAura(CONTROLLER)


class TickAura(TargetedAction):
    def do(self,s,p):s.store_card-=1
class RecruitCheap(TargetedAction):
    def do(self,s,p):
        pool=[c for c in p.deck if c.type==CardType.MINION and c.cost<=2]
        if pool and len(p.field)<7:run(s,[Summon(p,s.game.random.choice(pool))])
class FillWithImps(TargetedAction):
    def do(self,s,p):run(s,[Summon(p,'UNG_829t3') for _ in range(7-len(p.field))])


class Resistance:
    update=Refresh(ENEMY_HAND+SPELL,{GameTag.COST:1})
    events=EndTurn(OPPONENT).on(TickAura(CONTROLLER))
class Reinforcements:events=OWN_TURN_END.on(RecruitCheap(CONTROLLER),TickAura(CONTROLLER))
class Chronological:events=OWN_TURN_END.on(Summon(CONTROLLER,'TIME_700t'),TickAura(CONTROLLER))
class Lakkari:events=OWN_TURN_END.on(Discard(RANDOM(FRIENDLY_HAND)),FillWithImps(CONTROLLER),TickAura(CONTROLLER))
from standard_mana import CrystalNextTurn
class Acceleration:events=OWN_TURN_BEGIN.on(CrystalNextTurn(CONTROLLER),TickAura(CONTROLLER))


def effect(s,p,cid):
    if cid!='TIME_019':return False
    run(s,[Hit(ENEMY_CHARACTERS,3)]);return True
class IfAura(TargetedAction):
    TARGET=ActionArg();RESULT=ActionArg()
    def do(self,s,p,result):
        if has_aura(p):
            from standard_assemble import Effect
            run(s,[Effect(p,result)])
def extend_script(attrs,trigger,action,second):
    if trigger=='battle_if_aura':
        attrs['tags'][GameTag.BATTLECRY]=True;attrs['play']=IfAura(CONTROLLER,second)


CUSTOM={cid:AuraSpell for cid in NEW}
ENCHANTS={marker(cid):cls for cid,cls in {'END_011':Acceleration,'TTN_851':Resistance,
 'JAIL_327':Reinforcements,'TIME_700':Chronological,'TLC_466':Lakkari}.items()}
