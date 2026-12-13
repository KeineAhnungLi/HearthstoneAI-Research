"""Bounded, reactive proof of a lethal this turn from the actor's observation."""
from dataclasses import replace
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sys


# The existing verified card model lives next to (not inside) Python's math module.
_model_name = "_solostone_instant_burn_model"
if _model_name not in sys.modules:
    _spec = spec_from_file_location(
        _model_name, Path(__file__).resolve().parents[1] / "math" / "burn_planner.py"
    )
    _model = module_from_spec(_spec)
    sys.modules[_model_name] = _model
    _spec.loader.exec_module(_model)
else:
    _model = sys.modules[_model_name]

FACE = _model.FACE
DIRECT = _model.FIREBALLS | _model.FROSTBOLTS | {
    _model.RUNED_ORB, "CATA_485", "CATA_489", "CATA_489t", "FIR_910", "TIME_855",
}
SETUP = {"CATA_458", "END_022", "CATA_EVENT_401"} | _model.THALNOS
FACE_TOTAL = {
    **{card: (6, 1) for card in _model.FIREBALLS},
    **{card: (3, 1) for card in _model.FROSTBOLTS | _model.MISSILES},
    _model.RUNED_ORB: (2, 1), "CATA_485": (2, 1), "CATA_489": (6, 2),
    "CATA_489t": (4, 1), "CATA_489t2": (2, 1), "FIR_910": (6, 2),
    "TIME_855": (3, 1), "JAIL_312": (9, 3),
}
STATIC_BOARD = {"CATA_565", "CATA_565t", "TLC_226", "BE_270", "BE_251",
                "CORE_NEW1_018", "CORE_GIL_531"}
INERT_WEAPONS = {"BE_349"}
KEYWORDS = (
    r"taunt|divine shield|windfury|mega windfury|elusive|rush|charge|reborn|"
    r"lifesteal|poisonous|spell damage\s*\+\s*\d+|嘲讽|圣盾|风怒|超级风怒|"
    r"扰魔|突袭|冲锋|复生|吸血|剧毒|法术伤害\s*\+\s*\d+"
)
MARKUP = re.compile(r"<[^>]*>")
ONLY_KEYWORDS = re.compile(rf"(?:\s*(?:{KEYWORDS})[\s.,!，。！]*)*", re.I)
ENTER_OR_DIE = re.compile(
    rf"(?:\s*(?:{KEYWORDS})[\s.,!，。！]*)*(battlecry|deathrattle|战吼|亡语)\s*[:：]\s*(.+)",
    re.I | re.S,
)
LATER_RULE = re.compile(
    r"\b(after|whenever|secret|immune|stealth|until|while|deathrattle|battlecry)\b"
    r"|你的回合|每当|在.*?之后|持续|免疫|潜行|奥秘|亡语|战吼", re.I
)
RANDOM_LIMIT = 40


def _board_rule(card, own):
    """Return whether card can remain present and whether damage can change it."""
    if (not card.get("id") or card.get("immune") or card.get("stealth")
            or card.get("dormant") or card.get("assembled") or card.get("darkGifts")
            or card.get("illusionStatus")
            or set(_model._effects(card)) - _model.SAFE_EFFECTS):
        return False, False
    if card["type"] == "LOCATION":
        return card["id"] in STATIC_BOARD, False
    if card["type"] != "MINION":
        return False, False
    if card.get("silenced"):
        return True, True
    if card["id"] in _model.SPELLWINGS | _model.THALNOS:
        return True, own
    if card["id"] in SETUP | STATIC_BOARD:
        return True, not card.get("reborn")
    text = MARKUP.sub("", card.get("text") or "").replace("[x]", "").replace("@", " ").strip()
    if ONLY_KEYWORDS.fullmatch(text):
        return True, not card.get("reborn")
    effect = ENTER_OR_DIE.fullmatch(text)
    if effect and not LATER_RULE.search(effect[2]):
        return True, effect[1].lower() in {"battlecry", "战吼"} and not card.get("reborn")
    return False, False


class _Solver(_model.Search):
    def __init__(self, context, actions, mask, damageable, budget):
        super().__init__(
            context, actions, mask, turns=1, max_nodes=budget, max_random_states=RANDOM_LIMIT,
            known_foreign_refs=(), known_original_refs=(), assume_board_survives=False,
            opponent_extra_health=0,
        )
        self.damageable = damageable
        self.initial = replace(
            self.initial,
            enemies=tuple(replace(unit, safe=damageable[unit.ref]) for unit in self.initial.enemies),
            # An opaque deathrattle body can attack face but cannot take damage.
            friends=tuple(replace(unit, safe=True) for unit in self.initial.friends),
        )
        self.root = tuple(self.root_moves())
        self.root_keys = {(move.kind, move.source, move.target) for move in self.root}
        self.initial_hand = {card.ref: card for card in self.initial.hand}

    def _hit(self, state, target, damage):
        if not self.damageable.get(target, True):
            return None
        return super()._hit(state, target, damage)

    def _card(self, state, source):
        return next((card for card in state.hand if card.ref == source), None)

    def _safe_combat(self, move):
        return all(
            not self.entities.get(ref, {}).get(flag)
            for ref in (move.source, move.target) for flag in ("poisonous", "lifesteal")
        )

    def _allowed(self, state, move, root):
        if move.kind == "attack":
            if move.target == FACE:
                if move.source in self.root_face_attackers:
                    return True
                source = self.entities.get(move.source, {})
                return not root and not source.get("rush") and move.source in self.root_attacks
            return bool(self.damageable.get(move.target) and self._safe_combat(move))
        if move.kind == "hero_power":
            if not self.power:
                return False
            if (not root and self.power_cost <= self.initial.mana
                    and (move.kind, move.source, move.target) not in self.root_keys
                    and move.target not in self.initial_hand):
                return False
            if move.target == FACE:
                return not self.entities[self.opponent["hero"]].get("elusive")
            target = self.unit(state, move.target)
            return bool(target and self.damageable.get(move.target, True) and (
                target in state.enemies or target.id == "END_022" and not target.damaged
                and not target.silenced and not target.shield and target.health > 1
            ))
        if move.kind != "play":
            return False
        card = self._card(state, move.source)
        if not card or not card.safe:
            return False
        card_id = card.id
        if card_id in SETUP:
            if card_id != "CATA_458" and card_id != "END_022" and not card.spellpower:
                return False
        elif card_id in _model.FLAMES:
            # An active friendly Seer is the only non-enemy target considered.
            unit = self.unit(state, move.target)
            if not unit or not self.damageable.get(move.target, True):
                return False
            if unit in state.friends and (unit.id != "END_022" or unit.damaged or unit.silenced):
                return False
        elif card_id in DIRECT:
            if move.target == FACE:
                if self.entities[self.opponent["hero"]].get("elusive"):
                    return False
            elif not self.damageable.get(move.target, False) or move.target not in self.opponent["field"]:
                return False
        elif card_id not in _model.COINS | _model.MISSILES | {"CATA_489t2", "JAIL_312"}:
            return False
        original = self.initial_hand.get(card.ref)
        if not root and original and original.cost <= self.initial.mana:
            if (move.kind, move.source, move.target) not in self.root_keys:
                # A newly played Seer is immediately a legal value target for Flames.
                new_target = self.unit(state, move.target)
                new_seer = new_target and new_target.id == "END_022" and new_target.ref in self.initial_hand
                new_slot = card.id in SETUP and len(self.initial.friends) == 7
                if not ((new_seer and card.id in _model.FLAMES) or new_slot):
                    return False
        return True

    def _score(self, state, move):
        if move.kind == "attack":
            target = self.unit(state, move.target)
            return (1, 0) if move.target == FACE else (7 if target.taunt else 12, -target.health)
        if move.kind == "hero_power":
            if move.target == FACE:
                return (0 if state.enemy_health == 1 else 10, 0)
            target = self.unit(state, move.target)
            return (4 if target.id == "END_022" else 8, 0)
        card = self._card(state, move.source)
        bonus = self.known_spellpower(state, card)
        card_id = card.id
        if move.target == FACE:
            base = (6 if card_id in _model.FIREBALLS else 4 if card_id in {"CATA_489", "CATA_489t"}
                    else 3 if card_id in _model.FROSTBOLTS | {"TIME_855", "FIR_910"} else 2)
            return (0 if base + bonus >= state.enemy_health else 6, -base - bonus)
        if card_id in SETUP:
            return (3, -card.spellpower)
        if card_id in _model.COINS:
            return (2 if state.mana < 10 else 14, 0)
        if card_id == "JAIL_312":
            return (5, 0)
        if card_id in _model.FLAMES:
            target = self.unit(state, move.target)
            return (4 if target.id == "END_022" and target in state.friends
                    else 7 if target.taunt else 11, target.health)
        if card_id in _model.MISSILES:
            foes = self._turn_window(state)
            absorption = sum(unit.health + unit.shield for unit in foes)
            return (0 if 3 + bonus - absorption >= state.enemy_health else 9, absorption)
        return (8, 0)

    def _candidates(self, state, root):
        moves = self.root if root else self.generated_moves(state)
        seen = set()
        for move in moves:
            if not self._allowed(state, move, root):
                continue
            card = self._card(state, move.source)
            # Keep hand order around Shatter. Duplicate board placements are
            # equivalent because adjacency-dependent board effects are excluded.
            key = (move.kind, move.source, move.target)
            if move.kind == "play" and card.id in _model.COINS and not any(
                held.id in _model.SHATTER_HALVES for held in state.hand
            ):
                key = (move.kind, replace(card, ref=""), move.target)
            if key not in seen:
                seen.add(key)
                yield move

    def _label(self, state, move):
        held = self._card(state, move.source)
        info = self.entities.get(move.source, {})
        source = info.get("name") or (held.id if held else info.get("id")) or move.source
        target = self.entities.get(move.target, {})
        destination = "敌方英雄" if move.target == FACE else target.get("name") or target.get("id")
        if not destination and move.target:
            unit = self.unit(state, move.target)
            destination = unit.id if unit else None
        verbs = {"play": "打出", "attack": "攻击", "hero_power": "使用"}
        return f"{verbs[move.kind]} {source}" + (f" → {destination}" if destination else "")

    def optimistic_face(self):
        """Cheap rejection test. Ignore costs, targets, wall health and sequencing."""
        state = self.initial
        power = state.hero_spellpower + sum(
            unit.spellpower + (2 if unit.id == "END_022" and not unit.silenced and not unit.damaged else 0)
            for unit in state.friends
        )
        power += sum(
            1 if card.id == "CATA_458" else card.spellpower + (2 if card.id == "END_022" else 0)
            for card in state.hand if card.id in SETUP
        )
        damage = sum(unit.ready * max(0, unit.attack) for unit in state.friends) + int(state.power_ready)
        damage += sum(3 + power for unit in state.friends if unit.id in _model.SPELLWINGS)
        for card in state.hand:
            base, hits = FACE_TOTAL.get(card.id, (0, 0))
            added = (2 if card.id in _model.SHATTER_HALVES else hits) * card.spellpower
            damage += base + hits * power + added
        return damage

    def prove(self, state, root=False):
        if state.hero_health <= 0:
            return None
        if state.enemy_health <= 0:
            return ()
        if state.pending_choice or state in self.memo or self.nodes >= self.max_nodes:
            return None
        for move in sorted(self._candidates(state, root), key=lambda m: self._score(state, m)):
            if self.nodes >= self.max_nodes:
                return None
            self.nodes += 1
            outcomes = self.apply(state, move)
            if not outcomes:
                continue
            # Worst face result first. Any possible surviving branch needs a
            # proof that uses its own revealed board and hand.
            tails = []
            for outcome in sorted(outcomes, key=lambda s: (
                -s.enemy_health, -len(s.enemies),
                tuple((unit.health, unit.shield, unit.ref) for unit in s.enemies),
                tuple((card.ref, card.cost) for card in s.hand),
            )):
                tail = self.prove(outcome)
                if tail is None:
                    break
                tails.append(tail)
            else:
                label = self._label(state, move)
                continuation = tails[0] if all(tail == tails[0] for tail in tails) else (
                    ("结算后按实际结果重算", None),
                )
                return ((label, move), *continuation)
        self.memo[state] = None
        return None


def instant(obs, budget=90):
    """Pick one legal root action only after proving every modeled branch lethal."""
    if budget < 1:
        return None
    try:
        view = obs["input"]
        context, actions, mask = view["context"], view["legal_actions"], view["legal_mask"]
        if (obs.get("schema_version", 1) != 1 or context.get("ruleset") != _model.RULESET
                or context.get("phase") != "action" or context.get("activeSide") != "self"
                or obs.get("turn_layer", {}).get("context_limitations")
                or len(actions) < 2 or len(actions) != len(mask)):
            return None
        entities = {card["ref"]: card for card in context["entities"]}
        players = {player["side"]: player for player in context["players"]}
        own, foe = players["self"], players["opponent"]
        damageable = {}
        for player in (own, foe):
            hero = entities[player["hero"]]
            power = entities.get(player.get("power"), {})
            if (player.get("secretCount") or player.get("secondaryPower")
                    or hero.get("effects") or hero.get("immune") or hero.get("dormant")
                    or hero.get("text") or not hero.get("id", "").startswith("HERO_")
                    or power.get("passive")):
                return None
            weapon = entities.get(player.get("weapon"), {})
            if weapon and (player is own or weapon.get("id") not in INERT_WEAPONS or weapon.get("effects")):
                return None
            for ref in player["field"]:
                valid, can_hit = _board_rule(entities[ref], player is own)
                if not valid:
                    return None
                damageable[ref] = can_hit
        query = _Solver(context, actions, mask, damageable, budget)
        if (query.initial.enemy_health <= 0 or query.initial.hero_health <= 0
                or query.optimistic_face() < query.initial.enemy_health):
            return None
        route = query.prove(query.initial, root=True)
        if not route:
            return None
        index = route[0][1].index
        return dict(index=index, reason="instant_lethal", damage=query.enemy_start,
                    line=[label for label, _ in route], nodes=query.nodes)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None
