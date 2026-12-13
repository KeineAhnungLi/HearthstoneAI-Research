"""Visible-state burn planning for the SoloStone 37.2.2 policy interface."""
from dataclasses import dataclass, replace
from itertools import chain, combinations
import re
from typing import Callable

RULESET = "37.2.2-standard-260263-candidate1"
FIREBLAST = {"CS2_034", "CS2_034_H2", "HERO_08bp"}
COINS = {"GAME_005"}
MISSILES = {"EX1_277", "CORE_EX1_277"}
FIREBALLS = {"CS2_029", "CORE_CS2_029"}
FROSTBOLTS = {"CS2_024", "CORE_CS2_024"}
RUNED_ORB = "CORE_BAR_541"
FLAMES = {"CORE_SW_108", "SW_108", "SW_108t"}
SHATTER_HALVES = {"CATA_489t", "CATA_489t2"}
SPELLWINGS = {"CORE_DRG_107", "DRG_107"}
THALNOS = {"EX1_012", "CORE_EX1_012"}
DRAW_OR_CHOICE = {"BE_251", "BE_270", "BE_EVENT_101", "FIR_911", "CS2_023", "BE_EVENT_106"}
PRINTED_COST = {
    **dict.fromkeys(COINS, 0), **dict.fromkeys(MISSILES | FLAMES, 1),
    **dict.fromkeys(FIREBALLS | SHATTER_HALVES, 4),
    **dict.fromkeys(SPELLWINGS, 1), **dict.fromkeys(THALNOS | FROSTBOLTS, 2), RUNED_ORB: 2,
    "CATA_458": 4, "CATA_485": 1, "CATA_489": 4, "CATA_EVENT_401": 3,
    "END_022": 1, "FIR_910": 3, "JAIL_312": 2, "TIME_855": 3,
    "TLC_364": 2, "END_025": 3, "CATA_452": 10,
}
MINIONS = SPELLWINGS | THALNOS | {"CATA_458", "CATA_EVENT_401", "END_022"}
FIRE_SPELLS = FIREBALLS | FLAMES | {"FIR_910", "END_025"}
NONFIRE_SPELLS = (set(PRINTED_COST) - FIRE_SPELLS - MINIONS) | {
    "BE_EVENT_101", "FIR_911", "CS2_023", "BE_EVENT_106",
}
SAFE_EFFECTS = {"CATA_458e", "GBL_003e", "JAIL_907e", "JAIL_907e02", "END_022e"}
FACE = "@opponent"
SELF = "@self"
END = "end_turn"


@dataclass(frozen=True)
class Card:
    ref: str
    id: str
    kind: str
    cost: int
    spellpower: int = 0
    attack: int = 0
    health: int = 0
    provenance: str = "unknown"
    preparing: bool = False
    prepared: bool = False
    safe: bool = True
    effects: tuple[str, ...] = ()
    duration_unknown: bool = False
    cost_delta: int = 0


@dataclass(frozen=True)
class Unit:
    ref: str
    id: str
    health: int
    attack: int
    spellpower: int = 0
    ready: int = 0
    taunt: bool = False
    shield: bool = False
    dormant: bool = False
    elusive: bool = False
    silenced: bool = False
    damaged: bool = False
    frozen: bool = False
    safe: bool = True
    minion: bool = True
    max_attacks: int = 1
    thaw_at_end: bool = False


@dataclass(frozen=True)
class State:
    hand: tuple[Card, ...]
    friends: tuple[Unit, ...]
    enemies: tuple[Unit, ...]
    mana: int
    max_mana: int
    hero_health: int
    enemy_health: int
    deck: int
    overload: int
    hero_spellpower: int
    power_ready: bool
    turn: int = 0
    hidden_draws: int = 0
    own_hero_frozen: bool = False
    enemy_hero_frozen: bool = False
    pending_choice: bool = False


@dataclass(frozen=True)
class Move:
    kind: str
    source: str | None = None
    target: str | None = None
    index: int | None = None


@dataclass(frozen=True)
class Step:
    turn: int
    move: Move
    card: str | None
    mana_before: int
    mana_after: int
    face_damage: int
    hand_after: tuple[tuple[str, int], ...]
    frozen_target: str | None = None


@dataclass(frozen=True)
class Witness:
    state: State
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class Bounds:
    lower: Witness
    upper: Witness
    complete: bool = True


def _effects(card):
    return tuple(sorted(e["id"] for e in card.get("effects") or [] if e.get("id")))


def _public_card(card, provenance):
    card_id = card["id"] or ""
    cost = int(card.get("cost") or 0)
    effects = _effects(card)
    transient = any(e.get("untilEndOfTurn") for e in card.get("effects") or [])
    opaque = bool(set(effects) - SAFE_EFFECTS)
    printed = PRINTED_COST.get(card_id)
    unexplained = printed is not None and cost != printed and card_id != "CATA_452" and not effects
    stats_altered = bool(card.get("assembled") or card.get("illusionStatus") or card.get("darkGifts"))
    simple = not (stats_altered or opaque or unexplained)
    return Card(card["ref"], card_id, card.get("type", ""), cost, int(card.get("spellpower") or 0),
                int(card.get("atk") or 0), int(card.get("health") or 0), provenance,
                bool(card.get("preparing")), bool(card.get("prepared")),
                simple, effects, transient or opaque or unexplained, cost - printed if printed is not None else 0)


def _unit(card, owner, root_attacks):
    cid = card["id"] or ""
    text = re.sub(r"<[^>]*>", " ", card.get("text") or "").replace("@", " ").strip()
    simple_text = not text or bool(re.fullmatch(
        r"(?:Taunt|Divine Shield|Windfury|Mega Windfury|Elusive|Rush|Charge|嘲讽|圣盾|风怒|突袭|冲锋)[!.,。\s]*",
        text, re.IGNORECASE))
    silenced = bool(card.get("silenced"))
    static = cid in {"CATA_458", "CATA_EVENT_401", "END_022"} | SPELLWINGS | THALNOS
    safe = (silenced or simple_text or static) and not (
        card.get("assembled") or card.get("darkGifts") or card.get("reborn") or card.get("poisonous")
        or card.get("lifesteal") or set(_effects(card)) - SAFE_EFFECTS)
    max_attacks = 4 if card.get("megaWindfury") else 2 if card.get("windfury") else 1
    return Unit(card["ref"], cid, int(card.get("health") or 0), int(card.get("atk") or 0),
                int(card.get("spellpower") or 0), max(0, max_attacks - int(card.get("attacksThisTurn") or 0))
                if owner and card["ref"] in root_attacks else 0,
                bool(card.get("taunt")), bool(card.get("shield")), bool(card.get("dormant")),
                bool(card.get("elusive")), silenced, bool(card.get("damage")), bool(card.get("frozen")),
                safe, card.get("type") == "MINION", max_attacks,
                not card.get("exhausted") and not card.get("attacksThisTurn"))


def _active(units):
    return tuple(unit for unit in units if unit.minion and not unit.dormant and unit.health > 0)


class Search:
    def __init__(self, context, actions, mask, *, turns, max_nodes, max_random_states,
                 known_foreign_refs, known_original_refs, assume_board_survives, opponent_extra_health):
        self.context = context
        self.actions = actions
        self.mask = mask
        self.turns = turns
        self.max_nodes = max_nodes
        self.max_random_states = max_random_states
        self.assume_board_survives = assume_board_survives
        self.extra_health = opponent_extra_health
        self.memo = {}
        self.nodes = 0
        self.limits = set()
        self.start_limits = set()
        sides = {row["side"]: row for row in context["players"]}
        self.own, self.opponent = sides["self"], sides["opponent"]
        self.entities = {card["ref"]: card for card in context["entities"]}
        own_hero = self.entities[self.own["hero"]]
        enemy_hero = self.entities[self.opponent["hero"]]
        self.aliases = {self.own["hero"]: SELF, self.opponent["hero"]: FACE}
        self.power_ref = self.own.get("power")
        power = self.entities.get(self.power_ref, {})
        self.power = power.get("id") in FIREBLAST and not (power.get("passive") or _effects(power))
        self.power_cost = int(power.get("cost") or 0)
        self.can_prepare = set()
        self.root_attacks = set()
        self.root_face_attackers = set()
        self.other_friendly_attacks = False
        self.root_can_play = set()
        for action, allowed in zip(actions, mask):
            if not allowed:
                continue
            if action["kind"] == "attack":
                self.root_attacks.add(action["source"])
                if action.get("target") == self.opponent["hero"]:
                    self.root_face_attackers.add(action["source"])
                if action["source"] == self.own["hero"]:
                    self.other_friendly_attacks = True
            if action["kind"] == "play":
                self.root_can_play.add(action["source"])
            if action["kind"] == "prepare":
                self.can_prepare.add(action["source"])
        self.hero_immune_unknown = bool(set(_effects(own_hero)) - SAFE_EFFECTS)
        if self.own.get("secretCount", 0) or self.opponent.get("secretCount", 0):
            self.start_limits.add("active_secrets_or_objectives")
        if self.own.get("secondaryPower") or self.opponent.get("secondaryPower"):
            self.start_limits.add("secondary_hero_power")
        if self.own.get("weapon") or self.opponent.get("weapon") or self.other_friendly_attacks:
            self.start_limits.add("hero_weapon_or_attack")
        supplied = set(known_foreign_refs) | set(known_original_refs)
        if supplied - set(self.own["hand"]) or set(known_foreign_refs) & set(known_original_refs):
            raise ValueError("Provenance references must name disjoint visible cards in the acting hand")
        hand = tuple(_public_card(self.entities[ref],
                      "foreign" if ref in known_foreign_refs else "original" if ref in known_original_refs else "unknown")
                     for ref in self.own["hand"])
        friends = tuple(_unit(self.entities[ref], True, self.root_attacks) for ref in self.own["field"])
        enemies = tuple(_unit(self.entities[ref], False, self.root_attacks) for ref in self.opponent["field"])
        if any(not unit.safe for unit in friends + enemies):
            self.start_limits.add("visible_unmodeled_board_effect")
        if self.hero_immune_unknown:
            self.start_limits.add("visible_unmodeled_hero_effect")
        self.enemy_start = int(enemy_hero["health"]) + int(enemy_hero.get("armor") or 0)
        self.initial = State(hand, friends, enemies, int(self.own["mana"]), int(self.own["maxMana"]),
                             int(own_hero["health"]) + int(own_hero.get("armor") or 0),
                             self.enemy_start, int(self.own["deck"]), int(self.own.get("overloadPending") or 0),
                             int(own_hero.get("spellpower") or 0),
                             self.power and not power.get("exhausted"),
                             own_hero_frozen=bool(own_hero.get("frozen")),
                             enemy_hero_frozen=bool(enemy_hero.get("frozen")))

    def rank(self, witness):
        state = witness.state
        damage = self.enemy_start - max(0, state.enemy_health)
        lives = len([card for card in state.hand if card.id])
        return (state.hero_health > 0, damage, -state.turn if state.enemy_health <= 0 else 0, lives,
                state.hero_health, -len(witness.steps), state.mana)

    @staticmethod
    def unit(state, ref):
        return next((unit for unit in state.friends + state.enemies if unit.ref == ref), None)

    @staticmethod
    def known_spellpower(state, card):
        return max(0, state.hero_spellpower + card.spellpower + sum(unit.spellpower for unit in _active(state.friends)))

    def _add(self, state, source, card_id, n=1):
        generated = tuple(Card(f"gen:{source}:{i}", card_id, "SPELL", PRINTED_COST[card_id],
                               provenance="foreign") for i in range(min(n, max(0, 10 - len(state.hand)))))
        return replace(state, hand=state.hand + generated)

    def _stabilize(self, state):
        hand = list(state.hand)
        i = 0
        while i + 1 < len(hand):
            left, right = hand[i:i + 2]
            if {left.id, right.id} != SHATTER_HALVES:
                i += 1
                continue
            if (not left.safe or not right.safe or left.prepared or right.prepared or
                    set(left.effects + right.effects) - {"GBL_003e", "CATA_458e"} or
                    left.cost_delta + right.cost_delta < -4):
                self.limits.add("shatter_merge_attachments_unresolved")
                return None
            cost_delta = left.cost_delta + right.cost_delta
            combined = Card(f"merge:{left.ref}:{right.ref}", "CATA_489", "SPELL", 4 + cost_delta,
                            left.spellpower + right.spellpower, provenance="foreign",
                            effects=left.effects + right.effects, cost_delta=cost_delta)
            hand[i:i + 2] = [combined]
            i = max(0, i - 1)
        return replace(state, hand=tuple(hand))

    def _hit(self, state, target, damage):
        if damage <= 0:
            return state
        if target == FACE:
            return replace(state, enemy_health=state.enemy_health - damage)
        if target == SELF:
            return replace(state, hero_health=state.hero_health - damage)
        unit = self.unit(state, target)
        if not unit or not unit.minion or unit.dormant:
            return None
        if not unit.safe:
            self.limits.add("unmodeled_damage_reaction")
            return None
        friendly = unit in state.friends
        group = state.friends if friendly else state.enemies
        next_unit = replace(unit, shield=False) if unit.shield else replace(
            unit, health=unit.health - damage, damaged=True,
            spellpower=unit.spellpower + (2 if unit.id == "END_022" and not unit.silenced and not unit.damaged else 0))
        group = tuple(next_unit if found == unit else found for found in group if found != unit or next_unit.health > 0)
        state = replace(state, **{"friends" if friendly else "enemies": group})
        if next_unit.health <= 0 and not unit.silenced:
            if friendly and unit.id in SPELLWINGS:
                return self._add(state, unit.ref, "EX1_277")
            if unit.id in THALNOS:
                self.limits.add("deathrattle_unknown_draw")
                if friendly:
                    return None
        return state

    def _freeze(self, state, target):
        if target == FACE:
            return replace(state, enemy_hero_frozen=True) if state.enemy_health > 0 else state
        if target == SELF:
            return replace(state, own_hero_frozen=True) if state.hero_health > 0 else state
        unit = self.unit(state, target)
        if unit is None:
            return state
        if unit in state.friends:
            friends = tuple(replace(found, frozen=True, ready=0) if found == unit else found
                            for found in state.friends)
            return replace(state, friends=friends)
        enemies = tuple(replace(found, frozen=True) if found == unit else found for found in state.enemies)
        return replace(state, enemies=enemies)

    def _is_frozen(self, state, target):
        if target == FACE:
            return state.enemy_hero_frozen
        if target == SELF:
            return state.own_hero_frozen
        unit = self.unit(state, target)
        return unit is not None and unit.frozen

    def _wave(self, state, targets, amount):
        for target in targets:
            state = self._hit(state, target, amount)
            if state is None:
                break
        return state

    @staticmethod
    def _turn_window(state):
        return _active(state.enemies)

    def _roll_missiles(self, state, count):
        states = {state}
        for _ in range(count):
            outcomes = set()
            for before in states:
                if before.enemy_health <= 0:
                    outcomes.add(before)
                    continue
                for target in (FACE, *(unit.ref for unit in self._turn_window(before))):
                    outcomes.add(self._hit(before, target, 1))
                    if len(outcomes) > self.max_random_states:
                        self.limits.add("random_state_budget")
                        return None
            if None in outcomes:
                return None
            states = outcomes
        return states

    def _opponent_split(self, state, card, kind, target):
        base = {"CATA_489": 4, "CATA_489t2": 0, "CATA_485": 2, "TIME_855": 3}[kind]
        before = state
        if base:
            state = self._hit(state, target, base + self.known_spellpower(state, card))
        if state is None:
            return None
        if state.enemy_health <= 0:
            return (state,)
        bonus = self.known_spellpower(state, card)
        foes = tuple(unit.ref for unit in self._turn_window(state))
        if kind in {"CATA_489", "CATA_489t2"}:
            after = self._wave(state, (FACE, *foes), 2 + bonus)
            return (after,) if after is not None else None
        if kind == "CATA_485":
            after = {self._hit(state, dst, 1 + bonus) for dst in foes} or {state}
        else:
            # Barrage uses ENEMIES_NOTARGET with no death pass between hits.
            # A dead primary target is still in PLAY during the secondary selection.
            if target != FACE and self.unit(before, target) is not None:
                foes = (FACE, *(ref for ref in foes if ref != target))
            after = {self._wave(state, group, 2 + bonus) for group in combinations(foes, min(2, len(foes)))}
        return None if None in after else after

    def _scorch(self, state, card, target):
        after = self._hit(state, target, 3 + self.known_spellpower(state, card))
        if after is None or after.enemy_health <= 0:
            return None if after is None else (after,)
        known = [held for held in after.hand if held.id in FIRE_SPELLS]
        opaque = [held for held in after.hand if held.kind == "SPELL" and held.id not in FIRE_SPELLS | NONFIRE_SPELLS]
        if opaque:
            self.limits.add("fire_school_unresolved")
        outcomes = []
        if not known:
            outcomes.append(after)
        for discarded in known + opaque:
            remaining = replace(after, hand=tuple(held for held in after.hand if held.ref != discarded.ref))
            outcomes.append(self._hit(remaining, target, 3 + self.known_spellpower(remaining, card))
                            if target in (FACE, SELF) or self.unit(remaining, target) else remaining)
        return None if None in outcomes else outcomes

    def _prepare(self, state, card):
        if card.id != "CATA_EVENT_401" or card.prepared or card.preparing:
            return None
        payment = min(state.mana, max(1, card.cost - 1)) if card.cost else 0
        new_cost = max(0, card.cost - payment - 1)
        prepared = replace(card, cost=new_cost, preparing=True, prepared=True, cost_delta=new_cost - 3)
        return (replace(state, mana=state.mana - payment,
                        hand=tuple(prepared if held == card else held for held in state.hand)),)

    def _play_minion(self, state, card):
        if len(state.friends) >= 7:
            return None
        unit = Unit(card.ref, card.id, card.health, card.attack, card.spellpower)
        if card.id == "CATA_458":
            state = replace(state, hand=tuple(replace(held, spellpower=held.spellpower + 1,
                                                      effects=held.effects + ("CATA_458e",))
                                             if held.kind == "SPELL" else held for held in state.hand))
        return (replace(state, friends=state.friends + (unit,)),)

    def _new_turn(self, state):
        if not state.deck:
            self.limits.add("fatigue_counter_unavailable")
            return None
        max_mana = min(10, state.max_mana + 1)
        if any(held.duration_unknown for held in state.hand):
            self.limits.add("cross_turn_card_modifier_unresolved")
        hand = tuple(replace(held, preparing=False, safe=held.safe and not held.duration_unknown)
                     for held in state.hand)
        # Do not use an unknown draw. Reserve its real hand slot, including the full-hand case.
        if len(state.hand) < 10:
            hand += (Card(f"unknown_draw:{state.turn}", "", "UNKNOWN", 0, safe=False),)
        friends = tuple(
            replace(unit, frozen=unit.frozen and not unit.thaw_at_end,
                    ready=unit.max_attacks if unit.minion and not unit.dormant and (not unit.frozen or unit.thaw_at_end) else 0,
                    thaw_at_end=True)
            for unit in state.friends) if self.assume_board_survives else ()
        enemies = tuple(replace(unit, frozen=False) for unit in state.enemies)
        return (replace(state, hand=hand, friends=friends, enemies=enemies, deck=state.deck - 1, max_mana=max_mana,
                        mana=max(0, max_mana - state.overload), overload=0, turn=state.turn + 1,
                        hero_spellpower=0, power_ready=self.power, own_hero_frozen=False, enemy_hero_frozen=False,
                        hidden_draws=state.hidden_draws + 1, enemy_health=state.enemy_health + self.extra_health),)

    def apply(self, state, move):
        if move.kind == END:
            return self._new_turn(state)
        if move.kind == "attack":
            attacker = self.unit(state, move.source)
            defender = self.unit(state, move.target)
            if not attacker or attacker not in state.friends or not attacker.ready or not attacker.safe:
                return None
            if defender is not None and (defender not in state.enemies or not defender.safe):
                return None
            after = replace(state, friends=tuple(replace(unit, ready=unit.ready - 1, thaw_at_end=False)
                                                 if unit == attacker else unit for unit in state.friends))
            after = self._hit(after, move.target, attacker.attack)
            if after is not None and defender is not None:
                after = self._hit(after, attacker.ref, defender.attack)
            return (after,) if after is not None else None
        if move.kind == "hero_power":
            if not state.power_ready or not self.power or state.mana < self.power_cost:
                return None
            after = self._hit(replace(state, mana=state.mana - self.power_cost, power_ready=False), move.target, 1)
            return (after,) if after is not None else None
        card = next((held for held in state.hand if held.ref == move.source), None)
        if not card:
            return None
        if not card.safe:
            self.limits.add(f"unmodeled_card_modifier:{card.id}")
            return None
        if move.kind == "prepare":
            return self._prepare(state, card)
        if move.kind != "play" or card.preparing or card.cost > state.mana:
            return None
        if card.id not in PRINTED_COST:
            self.limits.add("unknown_draw_or_choice" if card.id in DRAW_OR_CHOICE else f"unmodeled_card:{card.id}")
            return None
        if card.id in {"CATA_452", "END_025"}:
            self.limits.add(f"unmodeled_card:{card.id}")
            return None
        after = replace(state, mana=state.mana - card.cost, hand=tuple(held for held in state.hand if held != card))
        if card.id in MINIONS:
            outcomes = self._play_minion(after, card)
        elif card.id in COINS:
            outcomes = (replace(after, mana=min(10, after.mana + 1)),)
        elif card.id in FROSTBOLTS | {RUNED_ORB}:
            amount = 3 if card.id in FROSTBOLTS else 2
            hit = self._hit(after, move.target, amount + self.known_spellpower(after, card))
            if hit is None:
                return None
            if card.id in FROSTBOLTS:
                hit = self._freeze(hit, move.target)
            elif hit.enemy_health > 0 and hit.hero_health > 0:
                # The spell deals damage before Discover. A lethal first hit ends the game.
                self.limits.add("discover_choice_required")
                hit = replace(hit, pending_choice=True)
            outcomes = (hit,)
        elif card.id in FIREBALLS | FLAMES | {"CATA_489t"}:
            amount = 6 if card.id in FIREBALLS else 4 if card.id == "CATA_489t" else 2
            hit = self._hit(after, move.target, amount + self.known_spellpower(after, card))
            if hit is None:
                return None
            if card.id in FLAMES - {"SW_108t"}:
                hit = self._add(hit, card.ref, "SW_108t")
            outcomes = (hit,)
        elif card.id == "JAIL_312":
            outcomes = (self._add(after, card.ref, "EX1_277", 3),)
        elif card.id in MISSILES:
            outcomes = self._roll_missiles(after, 3 + self.known_spellpower(after, card))
        elif card.id in {"CATA_485", "CATA_489", "CATA_489t2", "TIME_855"}:
            outcomes = self._opponent_split(after, card, card.id, move.target)
        elif card.id == "FIR_910":
            outcomes = self._scorch(after, card, move.target)
        else:  # Story of the Waygate only changes cards currently in hand.
            eligible = [held for held in after.hand if held.cost > 0 or held.id in SHATTER_HALVES]
            proven = tuple(held for held in eligible if held.provenance == "foreign")
            maybe = tuple(held for held in eligible if held.provenance == "unknown")
            if maybe:
                self.limits.add("waygate_membership_unresolved")
            if (1 << len(maybe)) > self.max_random_states:
                self.limits.add("random_state_budget")
                return None
            possibilities = chain.from_iterable(combinations(maybe, n) for n in range(len(maybe) + 1))
            outcomes = tuple(replace(after, hand=tuple(
                replace(held, cost=max(0, held.cost - 1), cost_delta=held.cost_delta - 1,
                        effects=held.effects + ("GBL_003e",)) if held in proven + subset else held
                for held in after.hand)) for subset in possibilities)
        if outcomes is None:
            return None
        stabilized = {self._stabilize(outcome) for outcome in outcomes}
        return None if None in stabilized else stabilized

    def targets(self, state, *, minion_only=False, enemy_only=False):
        friends = () if enemy_only else _active(state.friends)
        foes = self._turn_window(state)
        minions = tuple(unit.ref for unit in friends + foes if not unit.elusive)
        if minion_only:
            return minions
        return ((FACE,) if enemy_only else (FACE, SELF)) + minions

    def generated_moves(self, state):
        for held in state.hand:
            if not held.safe or held.id not in PRINTED_COST or held.id in {"CATA_452", "END_025"}:
                continue
            if (not held.prepared and not held.preparing
                    and (held.ref in self.can_prepare if state.turn == 0
                         else held.id == "CATA_EVENT_401" and state.mana > 0 and held.cost > 0)):
                yield Move("prepare", held.ref)
            if held.preparing or held.cost > state.mana:
                continue
            # Avoid inventing play options currently suppressed by a global rule.
            originally_held = next((card for card in self.initial.hand if card.ref == held.ref), None)
            if (state.turn == 0 and originally_held and originally_held.cost <= self.initial.mana
                    and held.ref not in self.root_can_play
                    and held.id not in MINIONS | FLAMES):
                continue
            if held.id in MINIONS and len(state.friends) >= 7:
                continue
            if held.id in FLAMES:
                targets = self.targets(state, minion_only=True)
            elif held.id == "TIME_855":
                targets = self.targets(state, enemy_only=True)
            elif held.id in FIREBALLS | FROSTBOLTS | {RUNED_ORB, "CATA_485", "CATA_489", "CATA_489t", "FIR_910"}:
                targets = self.targets(state)
            else:
                targets = (None,)
            for target in targets:
                yield Move("play", held.ref, target)
        if self.power and state.power_ready and state.mana >= self.power_cost:
            for target in self.targets(state):
                yield Move("hero_power", self.power_ref, target)
        blockers = tuple(unit.ref for unit in self._turn_window(state) if unit.taunt)
        targets = blockers or (FACE, *(unit.ref for unit in self._turn_window(state)))
        for unit in _active(state.friends):
            if unit.ready and unit.attack > 0:
                for target in targets:
                    # The projection omits Stealth and special attack restrictions.
                    if (state.turn == 0 and target == FACE and unit.ref not in self.root_face_attackers
                            and not any(enemy.taunt for enemy in self.initial.enemies)):
                        continue
                    yield Move("attack", unit.ref, target)
        if state.turn + 1 < self.turns:
            yield Move(END)

    def root_moves(self):
        for index, (action, allowed) in enumerate(zip(self.actions, self.mask)):
            if not allowed or action.get("branch") or action.get("selected"):
                continue
            kind = action["kind"]
            if kind == END and self.turns == 1:
                continue
            if kind not in {"play", "attack", "hero_power", "prepare", END}:
                entity = self.entities.get(action.get("source"), {})
                if entity.get("id") in DRAW_OR_CHOICE:
                    self.limits.add("unknown_draw_or_choice")
                else:
                    self.limits.add(f"unmodeled_action:{kind}")
                continue
            source, target = action.get("source"), action.get("target")
            yield Move(kind, source, self.aliases.get(target, target), index)

    @staticmethod
    def hand_summary(hand):
        return tuple((held.id if held.id else "unknown", held.cost) for held in hand)

    def edge(self, state, move):
        outcomes = self.apply(state, move)
        if not outcomes:
            return None
        witnesses = []
        for outcome in sorted(outcomes, key=repr):
            tail = self.visit(outcome)
            entity = self.unit(state, move.source)
            held = next((held for held in state.hand if held.ref == move.source), None)
            card_id = held.id if held else entity.id if entity else (
                self.entities.get(move.source, {}).get("id") if move.source else None)
            step = Step(state.turn, move, card_id, state.mana, outcome.mana,
                        max(0, state.enemy_health - max(0, outcome.enemy_health)),
                        self.hand_summary(outcome.hand),
                        move.target if card_id in FROSTBOLTS and self._is_frozen(outcome, move.target) else None)
            witnesses.append(Bounds(Witness(tail.lower.state, (step,) + tail.lower.steps),
                                     Witness(tail.upper.state, (step,) + tail.upper.steps), tail.complete))
        return Bounds(min((item.lower for item in witnesses), key=self.rank),
                      max((item.upper for item in witnesses), key=self.rank),
                      all(item.complete for item in witnesses))

    def visit(self, state):
        if state in self.memo:
            return self.memo[state]
        baseline = Witness(state)
        best = Bounds(baseline, baseline)
        if state.enemy_health <= 0 or state.hero_health <= 0 or state.pending_choice:
            return best
        if self.nodes >= self.max_nodes:
            self.limits.add("search_node_budget")
            return replace(best, complete=False)
        self.nodes += 1
        for move in self.generated_moves(state):
            entry = self.edge(state, move)
            if entry is None:
                continue
            lower = entry.lower if self.rank(entry.lower) > self.rank(best.lower) else best.lower
            upper = entry.upper if self.rank(entry.upper) > self.rank(best.upper) else best.upper
            best = Bounds(lower, upper, best.complete and entry.complete)
            if best.lower.state.enemy_health <= 0 and best.lower.state.turn == state.turn:
                break
        self.memo[state] = best
        return best

    def describe(self, witness):
        state = witness.state
        damage = self.enemy_start - max(0, state.enemy_health)
        gross = sum(step.face_damage for step in witness.steps)
        return {
            "net_face_damage": max(0, damage),
            "gross_face_damage": gross,
            "lethal_turn_offset": state.turn if state.enemy_health <= 0 and state.hero_health > 0 else None,
            "enemy_effective_health_left": max(0, state.enemy_health),
            "own_effective_health_left": max(0, state.hero_health),
            "mana_left": state.mana,
            "hand_left": [{"card": card, "cost": cost} for card, cost in self.hand_summary(state.hand)],
            "ignored_hidden_draws": state.hidden_draws,
            "pending_choice": state.pending_choice,
            "steps": [{"turn_offset": step.turn, "kind": step.move.kind,
                       "source": step.move.source, "card": step.card, "target": step.move.target,
                       "root_action_index": step.move.index, "mana_before": step.mana_before,
                       "mana_after": step.mana_after, "face_damage": step.face_damage,
                       **({"frozen_target": step.frozen_target} if step.frozen_target else {})}
                      for step in witness.steps],
        }

    def search(self):
        by_index = {}
        best = Bounds(Witness(self.initial), Witness(self.initial))
        for move in self.root_moves():
            entry = self.edge(self.initial, move)
            if entry is None:
                continue
            by_index[move.index] = {
                "lower": self.describe(entry.lower),
                "upper": self.describe(entry.upper),
                "search_complete": entry.complete,
            }
            lower = entry.lower if self.rank(entry.lower) > self.rank(best.lower) else best.lower
            upper = entry.upper if self.rank(entry.upper) > self.rank(best.upper) else best.upper
            best = Bounds(lower, upper, best.complete and entry.complete)
        return {
            "lower": self.describe(best.lower),
            "upper": self.describe(best.upper),
            "by_root_action": by_index,
            "search_complete": best.complete and "random_state_budget" not in self.limits,
            "nodes": self.nodes,
            "limits": sorted(self.start_limits | self.limits),
        }

def plan_burn(observation, *, turns=2, max_nodes=4000, max_random_states=96,
              known_foreign_refs=(), known_original_refs=(), assume_board_survives=False,
              opponent_extra_health=0):
    """Return damage and routes conditional on explicitly modelled public information.

    The optimistic bound is scoped to enumerated burn actions and random support.
    Missing rules and budgets are reported separately. An unknown draw fills a slot
    and provides no playable card. Numeric bounds never certify an engine action.
    """
    if not 1 <= turns <= 3 or max_nodes < 1 or max_random_states < 1 or opponent_extra_health < 0:
        raise ValueError("Invalid burn search horizon, budget or opponent health adjustment")
    inp = observation.get("input", observation)
    context = inp.get("context", {})
    out = {"ruleset": context.get("ruleset"), "status": "fallback", "limits": []}
    if observation.get("schema_version", 1) != 1 or context.get("ruleset") != RULESET:
        out["limits"].append("unsupported_ruleset_or_contract")
        return out
    if (context.get("phase") != "action" or context.get("activeSide") != "self"
            or observation.get("turn_layer", {}).get("context_limitations")):
        out["limits"].append("not_complete_actor_action_phase")
        return out
    actions = inp.get("legal_actions") or []
    mask = inp.get("legal_mask", [True] * len(actions))
    if not actions or len(mask) != len(actions):
        out["limits"].append("missing_or_malformed_legal_actions")
        return out
    try:
        config = dict(max_random_states=max_random_states, known_foreign_refs=known_foreign_refs,
                      known_original_refs=known_original_refs, assume_board_survives=assume_board_survives,
                      opponent_extra_health=opponent_extra_health)
        now = Search(context, actions, mask, turns=1, max_nodes=max_nodes, **config)
        if now.initial.enemy_health <= 0 or now.initial.hero_health <= 0:
            out["limits"].append("terminal_or_invalid_hero_health")
            return out
        out["current_turn"] = now.search()
        if turns > 1:
            future = Search(context, actions, mask, turns=turns, max_nodes=max_nodes, **config)
            out["horizon"] = future.search()
    except (KeyError, TypeError, AttributeError):
        out["limits"].append("missing_or_malformed_public_state")
        return out
    out["status"] = "modeled"
    out["assumptions"] = {
        "turns": turns,
        "max_nodes_per_search": max_nodes,
        "future_deck_cards_used": 0,
        "opponent_extra_effective_health_each_turn": opponent_extra_health,
        "friendly_board_survives": assume_board_survives,
        "adversarial_response_simulated": False,
    }
    out["limits"] = sorted(set(out["current_turn"]["limits"]) | set(out.get("horizon", {}).get("limits", ())))
    return out


def choose_burn_action(observation, bc_index, *, certify: Callable[[int], bool] | None = None, **kwargs):
    """Return a legal index and audit. A verifier is required for a BC override."""
    audit = plan_burn(observation, **kwargs)
    audit["selected_index"] = bc_index
    audit["decision_source"] = "bc"
    if audit["status"] != "modeled":
        return bc_index, audit
    projected = audit["current_turn"]["lower"]
    if projected["lethal_turn_offset"] == 0 and projected["steps"]:
        candidate = projected["steps"][0]["root_action_index"]
        audit["projected_lethal_index"] = candidate
        if certify is not None and candidate is not None and candidate != bc_index and certify(candidate):
            audit["selected_index"] = candidate
            audit["decision_source"] = "burn_lethal_certified"
    return audit["selected_index"], audit


def make_solo_stone_certifier(session, observation, *, max_ms=1000, fixed_nodes=None):
    """Reuse live, deterministic engine search with hidden deck expansion disabled."""
    from burn_mage_turn import search_route

    raw = session.raw
    revision = observation["turn_layer"]["revision"]
    root_actions = raw["actions"] if raw and raw.get("revision") == revision else ()
    first_action = None
    checked = False

    def certify(action_index):
        nonlocal first_action, checked
        if not root_actions or not 0 <= action_index < len(root_actions) or session.raw is not raw:
            return False
        if not checked:
            checked = True
            try:
                route, _ = search_route(session.bridge, max_ms=max_ms, card_class="mage", fixed_nodes=fixed_nodes)
                first_action = route[0] if route else None
            except (ValueError, RuntimeError, KeyError):
                return False
        return first_action == root_actions[action_index]

    return certify
