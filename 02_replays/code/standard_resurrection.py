"""Per-player immutable death identities, separate from buffs and graveyard IDs."""
from dataclasses import dataclass
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Summon
from fireplace.dsl.copy import RebornCopy
from hearthstone.enums import Zone,CardType

from standard_assemble_expansion_manifest import RESURRECTION_CARDS as CARDS

@dataclass(frozen=True)
class DeathRecord:
    entity:int
    base:str
    recipe:tuple|None
    cost:int
    deathrattle:bool
    turn:int=-1
    races:tuple=()
    @property
    def identity(self):return (self.base,self.recipe)

def identity(card):return (card.id,getattr(card,'assemble_recipe',None))

def record(card):
    if card.type!=CardType.MINION:return
    p=card.controller
    if not hasattr(p,'death_records'):p.death_records=[]
    if any(r.entity==card.entity_id for r in p.death_records):return
    # Compiled intrinsic definition survives silence; temporary enchantments do not.
    p.death_records.append(DeathRecord(card.entity_id,card.id,getattr(card,'assemble_recipe',None),
                                     card.data.cost,bool(card.data.tags.get(GameTag.DEATHRATTLE)),card.game.turn,tuple(card.races)))

def records(p):return list(getattr(p,'death_records',[]))

class TrackedRebornCopy(RebornCopy):
    def copy(self,source,entity):
        from standard_darkgift import reborn_copy
        result=reborn_copy(source,entity) or super().copy(source,entity)
        result.reborn_origin=DeathRecord(entity.entity_id,entity.id,getattr(entity,'assemble_recipe',None),
                                        entity.data.cost,bool(entity.data.tags.get(GameTag.DEATHRATTLE)))
        return result

def track_reborn_action(action):
    if isinstance(action,Summon) and len(action._args)>1 and type(action._args[1]) is RebornCopy:
        replacement=Summon(action._args[0],TrackedRebornCopy(action._args[1].selector),**action._kwargs)
        replacement.callback=action.callback;replacement.times=action.times
        return replacement
    return action

def record_reborn(card):
    if card.zone==Zone.PLAY and hasattr(card,'reborn_origin') and not getattr(card,'reborn_recorded',False):
        p=card.controller
        if not hasattr(p,'reborn_records'):p.reborn_records=[]
        p.reborn_records.append(card.reborn_origin);card.reborn_recorded=True

def prepare_deaths(action,source):
    """Vacate the whole death batch before any resurrection uses board slots.

    Keep Fireplace's original Death action type, broadcasts and reborn ordering.
    Its original loop otherwise leaves later dead minions occupying the board.
    """
    dying=sorted([c for c in action.get_args(source)[0] if c.zone==Zone.PLAY and c.dead],key=lambda c:c.play_counter)
    for card in dying:
        record(card)
        card._dead_position=card.zone_position-1
        if card.type==CardType.MINION:card.assemble_dead_neighbors=tuple(card.adjacent_minions)
    for card in dying:card.zone=Zone.GRAVEYARD
    action._args=(dying,)

def restore(source,entry,player=None):
    """Rebuild a specific death occurrence. Never guess a recipe from base ID."""
    p=player or source.controller;c=p.card(entry.base,source=source)
    if entry.recipe:
        from standard_assemble import assemble
        assemble(c,*entry.recipe[1:])
    return c

def resurrect(source,entry,reborn=False):
    p=source.controller
    if len(p.field)>=7:return None
    c=restore(source,entry)
    if reborn:source.game.queue_actions(source,[GiveReborn(c)])
    source.game.queue_actions(source,[Summon(p,c)])
    return c if c.zone==Zone.PLAY else None

class RaiseDead(TargetedAction):
    def do(self,s,p):
        pool=records(p);cid=s.id
        if cid=='CORE_CATA_002':
            if pool:
                highest=max(r.cost for r in pool)
                resurrect(s,s.game.random.choice([r for r in pool if r.cost==highest]))
        elif cid=='EDR_238':
            unique=list({r.identity:r for r in pool if r.cost>=8}.values())
            s.game.random.shuffle(unique)
            for r in unique:resurrect(s,r)
        elif cid=='TLC_818':
            for cost in (1,2,3):
                matching=[r for r in pool if r.cost==cost]
                if matching:resurrect(s,s.game.random.choice(matching),reborn=True)
        elif cid in {'EDR_891','EDR_892'}:
            matching=[r for r in pool if r.deathrattle and (r.cost<=4 if cid=='EDR_891' else r.cost>=5 and r.identity!=identity(s))]
            if matching:
                c=resurrect(s,s.game.random.choice(matching))
                if c and len(p.field)<7:s.game.queue_actions(s,[Summon(p,ExactCopy(None).copy(s,c))])
        elif cid=='CAP_806':
            from standard_combat import AttackRandomEnemy
            eligible=list(getattr(p,'reborn_records',[]));s.game.random.shuffle(eligible)
            chosen=eligible[:max(0,7-len(p.field))]
            revived=[restore(s,r) for r in chosen]
            s.game.queue_actions(s,[Summon(p,c) for c in revived]+[AttackRandomEnemy(c,True) for c in revived])
        else:raise ValueError(cid)

class Battlecry:
    tags={GameTag.BATTLECRY:True}
    play=RaiseDead(CONTROLLER)
class Spell:play=RaiseDead(CONTROLLER)
class Deathrattle:
    tags={GameTag.DEATHRATTLE:True}
    deathrattle=RaiseDead(CONTROLLER)
CUSTOM={'CORE_CATA_002':Battlecry,'EDR_238':Battlecry,'TLC_818':Spell,'EDR_891':Deathrattle,'EDR_892':Deathrattle,'CAP_806':Battlecry}
