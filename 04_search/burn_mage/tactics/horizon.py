"""Public-information two-turn burn policy for SoloStone 37.2.2."""
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path
import sys

_MATH = str(Path(__file__).resolve().parents[1] / "math")
if _MATH not in sys.path:
    sys.path.append(_MATH)

from burn_planner import (
    Card, END, FACE, SELF, FIRE_SPELLS, FLAMES, MISSILES, MINIONS,
    NONFIRE_SPELLS, PRINTED_COST, RULESET, Search, SHATTER_HALVES, State,
)

SETUPS = {"CATA_458", "CATA_EVENT_401", "JAIL_312", "TLC_364", "GAME_005"}
FIRE = FIRE_SPELLS | {"FIR_911"}
NONFIRE = NONFIRE_SPELLS - FIRE | {
    "BE_250", "BE_257", "CORE_CS2_028", "JAIL_319", "JAIL_735", "TIME_006", "TIME_852t3",
}
PROVEN_GENERATED = {"GAME_005", "SW_108t", *SHATTER_HALVES}
GENERATED_ALIASES = {"EX1_277", "CORE_EX1_277"}
# The supplied deck model needs only one normal draw. All out-of-scope identities
# are pooled into one branch. The placeholder still uses up a hand slot.
DRAW_MINIONS = {
    "CATA_458": (4, 4, 0),
    "CATA_EVENT_401": (2, 3, 1),
    "END_022": (1, 3, 0),
    "EX1_012": (1, 1, 1),
    "CORE_EX1_012": (1, 1, 1),
    "DRG_107": (2, 1, 0),
    "CORE_DRG_107": (2, 1, 0),
}


@dataclass(frozen=True)
class _State(State):
    deck_spellpower: int = 0


@dataclass(frozen=True)
class Projection:
    lethal_now: float
    lethal_by_next: float
    damage_now: float
    damage_total: float
    min_total: int
    max_total: int
    steps: tuple = ()
    complete: bool = True


def _rank(value):
    return (value.lethal_by_next, value.lethal_now, value.damage_total, value.damage_now)


def _average(values):
    if len(values) == 1:
        return values[0][0]
    # Use a likely outcome for the displayed example; the scores use every outcome.
    example = max(values, key=lambda row: row[1])[0]
    return Projection(
        *[sum(getattr(outcome, key) * weight for outcome, weight in values)
          for key in ("lethal_now", "lethal_by_next", "damage_now", "damage_total")],
        min(outcome.min_total for outcome, _ in values),
        max(outcome.max_total for outcome, _ in values),
        example.steps,
        all(outcome.complete for outcome, _ in values),
    )


def _composition(remaining_deck, size):
    if remaining_deck is None:
        return None
    if not isinstance(remaining_deck, Mapping):
        raise ValueError("remaining_deck must be an unordered card-ID-to-count mapping")
    if any(not isinstance(cid, str) or not cid or type(n) is not int or n <= 0
           for cid, n in remaining_deck.items()):
        raise ValueError("remaining_deck contains an invalid card ID or count")
    if sum(remaining_deck.values()) != size:
        raise ValueError("remaining_deck counts do not match the public deck size")
    return tuple(sorted(remaining_deck.items()))


class _Horizon(Search):
    def __init__(self, context, actions, mask, *, budget, draws, origin, foreign):
        super().__init__(
            context, actions, mask, turns=2, max_nodes=budget, max_random_states=32,
            known_foreign_refs=foreign, known_original_refs=origin,
            assume_board_survives=False, opponent_extra_health=0,
        )
        self.draws = draws
        self.initial = _State(**vars(self.initial))
        if draws and any(entry.get("side") == "self" and entry.get("kind") == "play"
                         and entry.get("card") == "CATA_458" for entry in context.get("history", ())):
            self.start_limits.add("previous_deck_enchantments_unresolved")
        self.memo = {}
        self.weighted = None
        self.random_edges = set()
        self.deadline = budget
        self.random_work = 0
        self.branch_cost = 0

    def _weighted_branch(self, states):
        if len(states) > self.max_random_states:
            self.limits.add("random_state_budget")
            return None
        if not states or None in states:
            return None
        self.weighted = states
        return states

    def _roll_missiles(self, state, count):
        active = self._turn_window(state)
        if active and (any(not unit.safe for unit in active) or count > 12):
            self.limits.add("missile_target_reactions_or_packet_count_unresolved")
            return None
        self.random_edges.add("uniform_missile_target_per_packet")
        if not active:
            return (self._hit(state, FACE, min(count, state.enemy_health)),)
        states = {state: 1.0}
        for _ in range(count):
            outcomes = defaultdict(float)
            for before, mass in states.items():
                if before.enemy_health <= 0:
                    outcomes[before] += mass
                    continue
                targets = (FACE, *(unit.ref for unit in self._turn_window(before)))
                for target in targets:
                    outcomes[self._hit(before, target, 1)] += mass / len(targets)
            self.random_work += len(outcomes)
            if len(outcomes) > self.max_random_states or self.random_work > self.max_nodes * 5:
                self.limits.add("random_state_budget")
                return None
            states = outcomes
        return self._weighted_branch(states)

    def _opponent_split(self, state, card, kind, target):
        if kind not in {"CATA_485", "TIME_855"}:
            return super()._opponent_split(state, card, kind, target)
        base = 2 if kind == "CATA_485" else 3
        state = self._hit(state, target, base + self.known_spellpower(state, card))
        if state is None or state.enemy_health <= 0:
            return None if state is None else (state,)
        bonus = self.known_spellpower(state, card)
        foes = tuple(unit.ref for unit in self._turn_window(state))
        if kind == "CATA_485":
            selections = [(ref,) for ref in foes] or [()]
            effect = "uniform_riptide_minion_splash"
            damage = 1 + bonus
        else:
            if target != FACE:
                foes = (FACE, *(ref for ref in foes if ref != target))
            selections = list(combinations(foes, min(2, len(foes))))
            effect = "uniform_barrage_distinct_secondary_targets"
            damage = 2 + bonus
        if len(selections) > 1:
            self.random_edges.add(effect)
        weights = defaultdict(float)
        for group in selections:
            weights[self._wave(state, group, damage)] += 1 / len(selections)
        return self._weighted_branch(weights)

    def _scorch(self, state, card, target):
        first = self._hit(state, target, 3 + self.known_spellpower(state, card))
        if first is None or first.enemy_health <= 0:
            return None if first is None else (first,)
        if target not in {FACE, SELF} and self.unit(first, target) is None:
            self.limits.add("scorch_dead_target_discard_unresolved")
            return None
        opaque = [held for held in first.hand if held.kind == "SPELL"
                  and held.id not in FIRE | NONFIRE]
        if opaque:
            self.limits.add("fire_school_unresolved")
            # Its first hit is guaranteed in the model. Pause before using a hand
            # whose fire-spell membership or discarded card has not been observed.
            return (replace(first, pending_choice=True),)
        fire = [held for held in first.hand if held.id in FIRE]
        if not fire:
            return (first,)
        self.random_edges.add("uniform_scorch_discard_among_known_fire_spells")
        weights = defaultdict(float)
        for discarded in fire:
            hand = tuple(held for held in first.hand if held.ref != discarded.ref)
            after = replace(first, hand=hand)
            outcome = self._hit(after, target, 3 + self.known_spellpower(after, card))
            weights[outcome] += 1 / len(fire)
        return self._weighted_branch(weights)

    def _play_minion(self, state, card):
        if card.id == "CATA_458" and self.draws is not None:
            state = replace(state, deck_spellpower=state.deck_spellpower + 1)
        return super()._play_minion(state, card)

    def outcomes(self, state, move):
        self.weighted = None
        if move.kind == END:
            results = self._new_turn(state)
            if not results:
                return ()
            after, = results
            if self.draws is None or len(state.hand) >= 10:
                return ((after, 1.0),)
            weights = defaultdict(float)
            for cid, count in self.draws:
                playable = cid in PRINTED_COST and cid not in SHATTER_HALVES | {"CATA_452", "END_025"}
                if not playable and cid not in FIRE:
                    # An unknown card's school is not necessarily known. Mark a
                    # potentially relevant draw as ambiguous for a later Scorch.
                    if cid in NONFIRE or cid.startswith(("CS2_182", "CORE_CS2_182")):
                        weights[after] += count / state.deck
                    else:
                        opaque_draw = Card("known_composition_draw", cid, "SPELL", 0, safe=False)
                        weights[replace(after, hand=(*after.hand[:-1], opaque_draw))] += count / state.deck
                    continue
                atk, hp, spellpower = DRAW_MINIONS.get(cid, (0, 0, state.deck_spellpower))
                card = Card(
                    "known_composition_draw", cid, "MINION" if cid in MINIONS else "SPELL",
                    PRINTED_COST.get(cid, 0), spellpower=spellpower, attack=atk, health=hp,
                    provenance="unknown", safe=playable,
                )
                stable = self._stabilize(replace(after, hand=(*after.hand[:-1], card)))
                weights[stable if stable is not None else after] += count / state.deck
            return tuple(weights.items())
        # Membership uncertainty is epistemic. It is not a coin toss. Model the
        # proved discounts only, and keep the unknown membership in the audit.
        held = next((card for card in state.hand if card.ref == move.source), None)
        if (held is not None and held.id == "TLC_364" and move.kind == "play"
                and any(card.provenance == "unknown" for card in state.hand if card != held)):
            self.limits.add("waygate_only_proven_discounts")
            hand = tuple(replace(card, provenance="original")
                         if card != held and card.provenance == "unknown" else card
                         for card in state.hand)
            original_provenance = {card.ref: card.provenance for card in state.hand}
            outcomes = super().apply(replace(state, hand=hand), move)
            if not outcomes:
                return ()
            return tuple(
                (replace(outcome, hand=tuple(
                    replace(card, provenance=original_provenance.get(card.ref, card.provenance))
                    for card in outcome.hand
                )), 1.0)
                for outcome in outcomes
            )
        outcomes = super().apply(state, move)
        if not outcomes:
            return ()
        if self.weighted is not None:
            weights = defaultdict(float)
            for outcome, probability in self.weighted.items():
                weights[self._stabilize(outcome)] += probability
            return tuple(weights.items())
        if len(outcomes) != 1:
            self.limits.add("unresolved_model_branch")
            return ()
        return ((next(iter(outcomes)), 1.0),)

    def stop(self, state, *, complete=True):
        damage = self.enemy_start - max(0, state.enemy_health)
        lethal = float(state.enemy_health <= 0 and state.hero_health > 0)
        return Projection(lethal if state.turn == 0 else 0.0, lethal,
                          damage if state.turn == 0 else 0, damage, damage, damage,
                          complete=complete)

    def edge_value(self, state, move):
        self.branch_cost += 1
        outcomes = self.outcomes(state, move)
        if not outcomes:
            return None
        if move.kind == "attack":
            cid = self.unit(state, move.source).id
        else:
            cid = next((card.id for card in state.hand if card.ref == move.source),
                       self.entities.get(move.source, {}).get("id"))
        values = []
        now_damage = self.enemy_start - max(0, state.enemy_health)
        for outcome, mass in outcomes:
            value = self.visit_value(outcome)
            if move.kind == END:
                value = replace(value, damage_now=now_damage)
            step = (state.turn, move.kind, cid, move.target, move.index,
                    max(0, state.enemy_health - max(0, outcome.enemy_health)))
            values.append((replace(value, steps=(step, *value.steps)), mass))
        return _average(values)

    def useful(self, state, move):
        if move.target == SELF:
            return False
        held = next((card for card in state.hand if card.ref == move.source), None)
        if held is None or move.kind != "play":
            return True
        if held.id == "TLC_364":
            return any(
                card != held and card.kind == "SPELL" and card.id in PRINTED_COST
                and card.provenance == "foreign" and (card.cost > 0 or card.id in SHATTER_HALVES)
                for card in state.hand
            )
        # Playing a normal minion cannot attack before the projected board loss.
        # The spellpower and deathrattle minions in the existing model can matter.
        if held.id in MINIONS and held.id not in SETUPS and not held.spellpower:
            return held.id in {"END_022", "CORE_DRG_107", "DRG_107"}
        return True

    def order(self, state, moves):
        def rank(move):
            held = next((card for card in state.hand if card.ref == move.source), None)
            if move.kind == END:
                return 0
            if move.target == FACE:
                return 2 if move.kind == "hero_power" else 1
            if move.kind == "prepare" or (held is not None and held.id in SETUPS | MISSILES):
                return 3
            return 4
        return sorted((move for move in moves if self.useful(state, move)), key=rank)

    def visit_value(self, state):
        if state in self.memo:
            return self.memo[state]
        best = self.stop(state)
        if state.enemy_health <= 0 or state.hero_health <= 0 or state.pending_choice:
            return best
        if self.nodes >= self.deadline or self.branch_cost >= self.max_nodes * 5:
            return replace(best, complete=False)
        self.nodes += 1
        complete = True
        for move in self.order(state, self.generated_moves(state)):
            if self.nodes >= self.deadline or self.branch_cost >= self.max_nodes * 5:
                complete = False
                break
            candidate = self.edge_value(state, move)
            if candidate is None:
                continue
            complete &= candidate.complete
            if _rank(candidate) > _rank(best):
                best = candidate
            if best.lethal_now >= 1.0 - 1e-12 or (state.turn == 1 and best.lethal_by_next >= 1.0 - 1e-12):
                break
        if complete:
            self.memo[state] = best
        return replace(best, complete=complete)

    def by_action(self):
        rows, groups = {}, {}
        for move in self.order(self.initial, self.root_moves()):
            # Placements for the covered minions have identical results here.
            key = (move.kind, move.source, move.target)
            groups.setdefault(key, []).append(move)
        pending = len(groups)
        for group in groups.values():
            first = group[0]
            # Leave each root family a share of the expansion budget.
            self.deadline = min(self.max_nodes, self.nodes + max(1, (self.max_nodes - self.nodes) // pending))
            pending -= 1
            value = self.edge_value(self.initial, first)
            if value is not None:
                for move in group:
                    steps = value.steps
                    if move.index != first.index:
                        steps = (steps[0][:4] + (move.index, steps[0][5]), *steps[1:])
                    rows[move.index] = replace(value, steps=steps)
        if any(not value.complete for value in rows.values()):
            self.limits.add("search_node_budget")
        return rows


def _damage_views(value):
    def probability(p):
        return round(min(1.0, max(0.0, p)), 8)

    now = {
        "expected_damage": round(value.damage_now, 6),
        "lethal_probability": probability(value.lethal_now),
    }
    future = {
        "expected_additional_damage": round(value.damage_total - value.damage_now, 6),
        "expected_total_damage": round(value.damage_total, 6),
        "total_damage_range": [value.min_total, value.max_total],
        "lethal_probability": probability(value.lethal_by_next - value.lethal_now),
        "lethal_by_next_probability": probability(value.lethal_by_next),
    }
    return now, future


def _row(value, action):
    now, future = _damage_views(value)
    return {
        "index": value.steps[0][4], "card": value.steps[0][2], "kind": action["kind"],
        "now": now, "next": future, "complete_within_scope": value.complete,
        "example_steps": [
            {"turn_offset": turn, "kind": kind, "card": card, "target": target,
             "root_action_index": index, "face_damage": damage}
            for turn, kind, card, target, index, damage in value.steps
        ],
    }


def forecast(obs, budget=200, *, base_index=None, remaining_deck=None,
             known_original_refs=(), known_foreign_refs=()):
    """Return a conditional comparison of legal first actions, or None.

    Use the live actor's policy observation. Never pass raw engine state. Optional
    remaining_deck is a publicly deducible, complete, unordered map of card IDs and
    counts, under a uniform next-draw assumption. A known starting list alone is
    insufficient. The optional provenance sets name proved visible hand members.
    The probabilities concern the chosen policy under the stated no-response model.
    Recompute after each action or newly revealed result.
    """
    if type(budget) is not int or budget < 1:
        raise ValueError("budget must be a positive integer")
    inp = obs.get("input", obs)
    context = inp.get("context", {})
    if (obs.get("schema_version", 1) != 1 or context.get("ruleset") != RULESET
            or context.get("phase") != "action" or context.get("activeSide") != "self"
            or obs.get("turn_layer", {}).get("context_limitations")):
        return None
    actions = inp.get("legal_actions") or []
    mask = inp.get("legal_mask", [True] * len(actions))
    if not actions or len(mask) != len(actions):
        return None
    # Only role-appropriate public zones enter any lookup.
    entities = [card for card in context["entities"]
                if card.get("zone") not in {"deck", "graveyard", "offer"}
                and not (card.get("owner") == "opponent" and card.get("zone") in {"hand", "secret"})]
    context = dict(context, entities=entities)
    sides = {player["side"]: player for player in context["players"]}
    own = sides["self"]
    visible = {card["ref"]: card for card in entities}
    if not own.get("hero") in visible or not sides["opponent"].get("hero") in visible:
        return None
    if visible[own["hero"]].get("id") not in {"HERO_08", "HERO_08a"}:
        power = visible.get(own.get("power"), {}).get("id")
        if power not in {"CS2_034", "CS2_034_H2", "HERO_08bp"}:
            return None
    foreign, origin = set(known_foreign_refs), set(known_original_refs)
    foreign |= {ref for ref in own["hand"] if ref in visible
                and visible[ref]["id"] in PROVEN_GENERATED and ref not in origin}
    starting = context.get("knownDeck") or ()
    if (starting and all(isinstance(row, dict) and isinstance(row.get("id"), str)
                         and type(row.get("count")) is int and 1 <= row["count"] <= 2
                         for row in starting)
            and sum(row["count"] for row in starting) == 30
            and len({row["id"] for row in starting}) == len(starting)
            and not (GENERATED_ALIASES & {row["id"] for row in starting})):
        # With a complete actor-supplied deck, an Arcane Missiles card outside
        # both printings of that list is a known Waygate recipient.
        foreign |= {ref for ref in own["hand"] if ref in visible and ref not in origin
                    and visible[ref]["id"] in GENERATED_ALIASES}
    draws = _composition(remaining_deck, own["deck"])
    if draws and any(entry.get("side") == "self" and entry.get("kind") == "play"
                     and entry.get("card") == "BE_250" for entry in context.get("history", ())):
        draws = None
        draw_status = "known_deck_reorder_disables_uniform_draw"
    else:
        draw_status = "uniform_public_composition" if draws else "unknown_or_empty"
    config = dict(origin=origin, foreign=foreign)
    known_budget = budget // 2 if draws else budget
    known = _Horizon(context, actions, mask, budget=known_budget, draws=None, **config)
    if known.initial.enemy_health <= 0 or known.initial.hero_health <= 0:
        return None
    if "active_secrets_or_objectives" in known.start_limits:
        return None
    known_rows = known.by_action()
    scenario = known
    rows = known_rows
    if draws:
        scenario = _Horizon(context, actions, mask, budget=budget - known_budget,
                            draws=draws, **config)
        rows = scenario.by_action()
    if not rows:
        return None
    best = max(rows, key=lambda index: (
        tuple(round(component, 9) for component in _rank(rows[index])),
        index == base_index, -index,
    ))
    value, action = rows[best], actions[best]
    now, future = _damage_views(value)
    card = value.steps[0][2]
    if action["kind"] == END:
        reason = "hold_for_next_turn"
    elif value.lethal_now >= 1 - 1e-12:
        reason = "modeled_lethal_now"
    elif card in SETUPS or action["kind"] == "prepare":
        reason = "setup_before_burst"
    elif now["expected_damage"] > 0:
        reason = "spend_damage_now"
    else:
        reason = "improve_burst_route"
    by_action = {index: _row(row, actions[index]) for index, row in rows.items()}
    baseline = rows.get(base_index)
    comparison = None if baseline is None else {
        "lethal_now_probability": round(value.lethal_now - baseline.lethal_now, 8),
        "lethal_by_next_probability": round(value.lethal_by_next - baseline.lethal_by_next, 8),
        "expected_damage_now": round(value.damage_now - baseline.damage_now, 6),
        "expected_total_damage": round(value.damage_total - baseline.damage_total, 6),
    }
    limits = known.start_limits | known.limits | scenario.start_limits | scenario.limits
    if own["deck"] and draws is None:
        limits.add("next_draw_identity_unavailable")
    if draw_status == "known_deck_reorder_disables_uniform_draw":
        limits.add(draw_status)
    return {
        "status": "conditional",
        "index": best, "reason": reason, "now": now, "next": future,
        "base_index": base_index, "base": by_action.get(base_index), "delta_vs_base": comparison,
        "hold": next((by_action[index] for index, candidate in enumerate(actions)
                      if mask[index] and candidate["kind"] == END and index in by_action), None),
        "by_action": by_action, "enemy_effective_health": known.enemy_start,
        "known_hand_only": {index: _row(row, actions[index]) for index, row in known_rows.items()} if draws else None,
        "draw": {"status": draw_status, "normal_draws": int(bool(draws)),
                 "modeled_identities": sum(cid in PRINTED_COST for cid, _ in draws) if draws else 0},
        "chance_models_used": sorted(known.random_edges | scenario.random_edges),
        "complete_within_scope": all(row.complete for row in rows.values()) and "random_state_budget" not in limits,
        "limits": sorted(limits),
        "assumptions": {"opponent_response": "unchanged_board_health_no_actions",
                        "friendly_board": "removed_with_no_triggers_before_next_turn",
                        "unknown_draw": "fills_hand_slot_without_modeled_effect",
                        "damage_capped_at_enemy_effective_health": True,
                        "recompute_after_each_action": True},
        "nodes": known.nodes + (scenario.nodes if draws else 0),
    }
