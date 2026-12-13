"""Private enchantment state, original copy semantics, and distinct-type buffs."""
from itertools import combinations
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from standard_combat import living

MARKER='EDR_780e'


def illusion_status(c,viewer):
    marks=[b for b in getattr(c,'buffs',[]) if b.id==MARKER]
    if not marks:return None
    if viewer!=c.controller.entity_id:return 'unknown'
    return 'illusion' if any(getattr(b,'store_card',0)==1 for b in marks) else 'real'


class BreakIllusion(TargetedAction):
    def do(self,s,c):
        if getattr(s,'store_card',0)==1 and c.zone==Zone.PLAY and not c.silenced:
            s.game.queue_actions(s,[Destroy(c)])


class IllusionMarker:events=Damage(OWNER).on(BreakIllusion(OWNER))


class MarkPair(TargetedAction):
    TARGET=ActionArg();COPY=ActionArg()
    def do(self,s,original,clone):
        pair=[c for c in (original,clone) if c is not None and living(c)]
        if not pair:return
        fragile=s.game.random.choice(pair)
        # Both sides get the SAME enchantment ID. Only store_card differs, and
        # it stays server-side. ExactCopy preserves it; silence removes it.
        s.game.queue_actions(s,[Buff(c,MARKER,store_card=int(c is fragile)) for c in pair])


class IllusionCopy(TargetedAction):
    def do(self,s,p):
        if s.type!=CardType.MINION:return
        if len(p.field)>=7:
            s.game.queue_actions(s,[MarkPair(s,None)]);return
        clone=ExactCopy(None).copy(s,s)
        s.game.queue_actions(s,[Summon(p,clone),MarkPair(s,clone)])


def assignable(cards):
    """Bipartite augmenting paths; a dual tribe can move to free a shared one."""
    assigned={}
    def visit(c,seen):
        for race in sorted(set(c.races)-{Race.INVALID,Race.ALL}):
            if race in seen:continue
            seen.add(race)
            if race not in assigned or visit(assigned[race],seen):
                assigned[race]=c;return True
        return False
    return all(visit(c,set()) for c in cards)


def largest_groups(field):
    eligible=[c for c in field if living(c) and set(c.races)-{Race.INVALID,Race.ALL}]
    for count in range(len(eligible),0,-1):
        groups=[group for group in combinations(eligible,count) if assignable(group)]
        if groups:return groups
    return []


class BuffDistinctTypes(TargetedAction):
    def do(self,s,p):
        groups=largest_groups(p.field)
        if groups:
            s.game.queue_actions(s,[Buff(c,'LOCAL_ASM_11') for c in s.game.random.choice(groups)])


def effect(s,p,cid):
    if cid=='EDR_780':action=IllusionCopy(p)
    elif cid=='TLC_254':action=BuffDistinctTypes(p)
    else:return False
    s.game.queue_actions(s,[action]);return True


ENCHANTS={MARKER:IllusionMarker}
