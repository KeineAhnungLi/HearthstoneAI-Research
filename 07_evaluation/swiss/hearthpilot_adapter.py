"""Cross-repository adapter letting HearthPilot play inside Bridge.dll matches.

Strict visibility contract:
- Only actor-relative `ai_contract` observations (after `arena.project`) cross
  into state conversion. Raw engine snapshots, opponent hand/deck/secrets, and
  future RNG never enter HearthPilot.
- Every mismatch or fallback between HearthPilot's recommended step and
  Bridge.dll's legal action list is explicitly recorded and reported.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any


SWISS_DIR = Path(__file__).resolve().parent
ROOT = SWISS_DIR.parents[1]

DEFAULT_HP_ROOT = Path(os.getenv("HEARTHPILOT_ROOT", "/tmp/HearthPilot"))
DEFAULT_HP_CKPT = Path(
    os.getenv(
        "HEARTHPILOT_CKPT",
        "/tmp/hearthpilot-weights/hearthpilot-r12a-eotv3-mild-18k.pt",
    )
)

HERO_PREFIX_TO_CLASS = {
    "HERO_01": "WARRIOR",
    "HERO_02": "SHAMAN",
    "HERO_03": "ROGUE",
    "HERO_04": "PALADIN",
    "HERO_05": "HUNTER",
    "HERO_06": "DRUID",
    "HERO_07": "WARLOCK",
    "HERO_08": "MAGE",
    "HERO_09": "PRIEST",
    "HERO_10": "DEMONHUNTER",
    "HERO_11": "DEATHKNIGHT",
}

CLASS_TO_HERO_CARD = {v: k for k, v in HERO_PREFIX_TO_CLASS.items()}

HERO_POWER_TO_ENGINE_ID = {
    "HERO_01bp": "CS2_102",
    "HERO_02bp": "CS2_049",
    "HERO_03bp": "CS2_083b",
    "HERO_04bp": "CS2_101",
    "HERO_05bp": "DS1h_292",
    "HERO_06bp": "CS2_017",
    "HERO_07bp": "CS2_056",
    "HERO_08bp": "CS2_034",
    "HERO_09bp": "CS1h_001",
    "HERO_10bp": "HERO_10bp",
    "HERO_11bp": "HERO_11bp",
}

ADVISOR_TYPE_TO_KIND = {
    "PLAY_CARD": "play",
    "MINION_ATTACK": "attack",
    "HERO_ATTACK": "attack",
    "HERO_POWER": "hero_power",
    "END_TURN": "end_turn",
    "TRADE_CARD": "trade",
    "PREPARE_CARD": "prepare",
    "USE_LOCATION": "activate",
    "ACTIVATE_LOCATION": "activate",
    "ACTIVATE_OLD_GOD": "activate",
    "ACTIVATE_TITAN": "activate",
    "ACTIVATE": "activate",
    "CHOOSE": "choose",
}

CTHUN_ABILITY_IDS = frozenset({"BE_013t1", "BE_013t2", "BE_013t3", "BE_013t4", "BE_013t6"})

HAND_LOCK_ENCHANTMENT_IDS = (
    "EDR_234e2",
    "EDR_526e",
    "JAIL_987e",
)

KNOWN_DORMANT_TURNS = {
    "EDR_840t1": 1,
    "EDR_840t": 2,
    "EDR_840t2": 3,
    "TIME_046": 3,
    "EDR_469": 2,
    "CORE_BT_156": 2,
    "JAIL_850": 1,
}

_DORMANT_TEXT_RE = re.compile(
    r"(?:Dormant\s+for\s+|休眠\s*)(\d+)\s*(?:turns?|回合)",
    re.IGNORECASE,
)


def _infer_initial_dormant_turns(entity: dict[str, Any]) -> int:
    explicit = entity.get("dormantTurns")
    if isinstance(explicit, int) and not isinstance(explicit, bool) and explicit > 0:
        return explicit
    raw_dormant = entity.get("dormant")
    if isinstance(raw_dormant, int) and not isinstance(raw_dormant, bool) and raw_dormant > 1:
        return raw_dormant
    cid = normalize_card_id(entity.get("id"))
    if cid in KNOWN_DORMANT_TURNS:
        return KNOWN_DORMANT_TURNS[cid]
    text = str(entity.get("text") or "")
    match = _DORMANT_TEXT_RE.search(text)
    if match:
        return max(1, int(match.group(1)))
    return 1


def _resolve_fatigue(side_info: dict[str, Any], fallback: int = 0) -> int:
    if side_info.get("fatigue") is not None:
        return max(0, int(side_info["fatigue"]))
    if side_info.get("nextFatigue") is not None:
        return max(0, int(side_info["nextFatigue"]) - 1)
    return max(0, int(fallback))


def normalize_card_id(card_id: str | None) -> str:
    if not card_id:
        return ""
    upper = card_id.upper()
    if upper == "GAME_005" or "_COIN" in upper or upper.startswith("COIN_"):
        return "GAME_005"
    return card_id


_HERO_POWER_SKIN_RE = re.compile(r"^(HERO_(?:0[1-9]|1[01]))(?:[a-z][a-z0-9]*)?(bp2?)$")


def normalize_hero_power_id(card_id: str | None) -> str:
    if not card_id:
        return ""
    direct = HERO_POWER_TO_ENGINE_ID.get(card_id)
    if direct is not None:
        return direct
    match = _HERO_POWER_SKIN_RE.match(card_id)
    if match:
        base_id = f"{match.group(1)}{match.group(2)}"
        return HERO_POWER_TO_ENGINE_ID.get(base_id, base_id)
    return card_id


def infer_class_from_hero_card(card_id: str | None, fallback: str = "WARRIOR") -> str:
    if card_id and len(card_id) >= 7:
        prefix = card_id[:7]
        if prefix in HERO_PREFIX_TO_CLASS:
            return HERO_PREFIX_TO_CLASS[prefix]
    return fallback.upper()


def encode_deckstring_from_cards(hero_name: str, card_ids: list[str], catalog_path: Path | None = None) -> str:
    """Build a standard Hearthstone deckstring from 30 card IDs via catalog.sqlite."""
    db_path = catalog_path or (ROOT / "01_engine/data/catalog.sqlite")
    hero_card = CLASS_TO_HERO_CARD.get(hero_name.upper())
    if not hero_card or not db_path.is_file():
        return ""
    try:
        from hearthstone.deckstrings import Deck
        from hearthstone.enums import FormatType
    except Exception:
        return ""
    wanted = set(card_ids) | {hero_card}
    dbf_by_id: dict[str, int] = {}
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        for (blob,) in con.execute("select data from cards"):
            row = json.loads(blob)
            cid = row.get("id")
            if cid in wanted and row.get("dbfId"):
                dbf_by_id[cid] = int(row["dbfId"])
    finally:
        con.close()
    if hero_card not in dbf_by_id or any(cid not in dbf_by_id for cid in card_ids):
        return ""
    counts = Counter(dbf_by_id[cid] for cid in card_ids)
    deck = Deck()
    deck.heroes = [dbf_by_id[hero_card]]
    deck.format = FormatType.FT_STANDARD
    deck.cards = sorted(counts.items())
    return deck.as_deckstring


def find_deckstring_for_cards(hero_name: str, card_ids: list[str]) -> str:
    """Prefer frozen deck.json deckstring when cards match; otherwise encode locally."""
    target = sorted(card_ids)
    decks_root = ROOT / "05_decks"
    if decks_root.is_dir():
        for path in decks_root.glob("*/deck.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            if (
                data.get("deckstring")
                and str(data.get("hero", "")).lower() == hero_name.lower()
                and sorted(data.get("card_ids") or []) == target
            ):
                return str(data["deckstring"])
    return encode_deckstring_from_cards(hero_name, card_ids)


@dataclass(frozen=True)
class HearthPilotConfig:
    hp_root: Path = DEFAULT_HP_ROOT
    ckpt: Path = DEFAULT_HP_CKPT
    worker: Path | None = None
    decks: Path | None = None
    python_exe: str = sys.executable
    dotnet_exe: str | None = None
    device: str = "auto"  # auto | cpu | cuda | mps
    bf16: bool | None = None
    label: str = "HearthPilot"
    rollout_k: int | None = None
    gumbel_m: int | None = None
    lethal_k: int | None = None
    lethal_ms: int = 15
    mull_draws: int | None = None
    eot_eval: str = "delta"
    q_agg: str = "world2max"
    q_norm: str = "minmax"
    delta_v_beta: float = 0.0
    ev_rerank_top: int | None = None
    ev_prior_lambda: float | None = None
    request_timeout_s: float = 120.0
    startup_timeout_s: float = 120.0

    def resolved_worker(self) -> Path:
        if self.worker is not None:
            return self.worker.resolve()
        env_worker = os.getenv("HEARTHPILOT_WORKER")
        if env_worker:
            return Path(env_worker).resolve()
        return (self.hp_root / "exp/bin/Release/net10.0/Experiment.dll").resolve()

    def resolved_decks(self) -> Path:
        if self.decks is not None:
            return self.decks.resolve()
        env_decks = os.getenv("HEARTHPILOT_DECKS")
        if env_decks:
            return Path(env_decks).resolve()
        return (self.hp_root / "exp/standard-decks-v3722.json").resolve()

    def resolved_bridge_script(self) -> Path:
        return (self.hp_root / "exp/autostone_advisor_bridge.py").resolve()

    def effective_device(self) -> str:
        if self.device != "auto":
            return self.device
        try:
            import torch

            if torch.cuda.is_available():
                return "cuda"
        except Exception:
            pass
        return "cpu"

    def bridge_command(self) -> list[str]:
        dev = self.effective_device()
        is_cpu = dev == "cpu"
        rollout_k = self.rollout_k if self.rollout_k is not None else (4 if is_cpu else 16)
        gumbel_m = self.gumbel_m if self.gumbel_m is not None else (min(4, rollout_k) if is_cpu else 8)
        lethal_k = self.lethal_k if self.lethal_k is not None else (16 if is_cpu else 64)
        mull_draws = self.mull_draws if self.mull_draws is not None else (8 if is_cpu else 16)
        cmd = [
            self.python_exe,
            "-u",
            str(self.resolved_bridge_script()),
            "--ckpt",
            str(self.ckpt.resolve()),
            "--worker",
            str(self.resolved_worker()),
            "--decks",
            str(self.resolved_decks()),
            "--label",
            self.label,
            "--device",
            dev,
            "--rollout-k",
            str(rollout_k),
            "--gumbel-m",
            str(gumbel_m),
            "--lethal-k",
            str(lethal_k),
            "--q-agg",
            self.q_agg,
            "--eot-eval",
            self.eot_eval,
            "--q-norm",
            self.q_norm,
            "--delta-v-beta",
            str(self.delta_v_beta),
            "--lethal-ms",
            str(self.lethal_ms),
            "--mull-draws",
            str(mull_draws),
        ]
        if self.bf16 is True:
            cmd.append("--bf16")
        elif self.bf16 is False:
            cmd.append("--no-bf16")
        if self.ev_rerank_top is not None:
            cmd.extend(["--ev-rerank-top", str(self.ev_rerank_top)])
        if self.ev_prior_lambda is not None:
            cmd.extend(["--ev-prior-lambda", str(self.ev_prior_lambda)])
        return cmd


@dataclass
class MappingResult:
    index: int
    reason: str
    mismatch_kind: str | None = None
    detail: str = ""
    warnings: list[str] = field(default_factory=list)
    folded_followup: dict[str, Any] | None = None


@dataclass
class AdapterStats:
    calls: int = 0
    auto_single_action: int = 0
    folded_followup_hits: int = 0
    exact_matches: int = 0
    placement_relaxed: int = 0
    card_id_fallbacks: int = 0
    candidate_fallbacks: int = 0
    hard_fallbacks: int = 0
    advisor_errors: int = 0
    warnings_count: int = 0
    total_advisor_s: float = 0.0
    step_times_s: list[float] = field(default_factory=list)
    mismatches: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        avg_ms = (
            round(1000.0 * self.total_advisor_s / self.calls, 1)
            if self.calls
            else 0.0
        )
        max_ms = (
            round(1000.0 * max(self.step_times_s), 1)
            if self.step_times_s
            else 0.0
        )
        return {
            "calls": self.calls,
            "auto_single_action": self.auto_single_action,
            "folded_followup_hits": self.folded_followup_hits,
            "exact_matches": self.exact_matches,
            "placement_relaxed": self.placement_relaxed,
            "card_id_fallbacks": self.card_id_fallbacks,
            "candidate_fallbacks": self.candidate_fallbacks,
            "hard_fallbacks": self.hard_fallbacks,
            "advisor_errors": self.advisor_errors,
            "warnings_count": self.warnings_count,
            "total_advisor_s": round(self.total_advisor_s, 3),
            "avg_call_ms": avg_ms,
            "max_call_ms": max_ms,
            "mismatch_total": len(self.mismatches),
            "mismatches": self.mismatches,
        }


def assert_actor_visible_only(view: dict[str, Any]) -> None:
    """Enforce zero private opponent information before state conversion."""
    ctx = view.get("context") or {}
    for entity in ctx.get("entities") or ():
        if entity.get("owner") == "opponent" and entity.get("zone") in (
            "hand",
            "deck",
            "secret",
            "offer",
        ):
            raise ValueError(
                f"Private opponent entity leaked into observation: {entity.get('zone')}:{entity.get('ref')}"
            )


class PublicMatchTracker:
    """Tracks only actor-visible public progression across turns for one game."""

    def __init__(self, deck_name: str, hero_class: str, known_deck: list[dict[str, Any]], deck_code: str = ""):
        self.deck_name = deck_name
        self.hero_class = hero_class.upper()
        self.deck_code = deck_code
        self.starting_deck = Counter(
            {entry["id"]: int(entry.get("count", 1)) for entry in known_deck if entry.get("id")}
        )
        self.started_with_cthun = "BE_013" in self.starting_deck
        self.we_went_first: bool | None = None
        self.current_turn: int = 0
        self.own_cards_played_this_turn: int = 0
        self.own_gained_armor_this_turn: bool = False
        self.last_own_armor: int = 0
        self.own_played_cards: list[str] = []
        self.own_last_turn_played_cards: list[str] = []
        self.own_this_turn_played_cards: list[str] = []
        self.opp_played_cards: list[str] = []
        self.opp_last_turn_played_cards: list[str] = []
        self.own_cthun_used_abilities: list[str] = []
        self.own_cthun_board_used_abilities: list[str] = []
        self.own_cthun_activations_this_turn: int = 0
        self.pending_cthun_board_activation: bool = False
        self.own_dead_minions: list[str] = []
        self.enemy_dead_minions: list[str] = []
        self.own_spells_played: int = 0
        self.last_history_tail: list[tuple[Any, ...]] = []
        self.prev_own_field_ids: list[str] = []
        self.prev_enemy_field_ids: list[str] = []
        self.folded_followup: dict[str, Any] | None = None
        self.own_fatigue: int = 0
        self.enemy_fatigue: int = 0
        self.dormant_turns_by_side: dict[str, list[tuple[str, int]]] = {
            "self": [],
            "opponent": [],
        }
        self.current_dormant_turns: dict[str, int] = {}
        self.inferred_enemy_stealth_refs: set[str] = set()

    def observe_public_fatigue(
        self,
        own_next_fatigue: int | None,
        opp_next_fatigue: int | None,
    ) -> None:
        if own_next_fatigue is not None:
            self.own_fatigue = max(0, int(own_next_fatigue) - 1)
        if opp_next_fatigue is not None:
            self.enemy_fatigue = max(0, int(opp_next_fatigue) - 1)

    def _sync_history(self, history: list[dict[str, Any]]) -> None:
        """Consume newly appended public history entries without double counting."""
        entries = [
            (h.get("turn"), h.get("side"), h.get("kind"), normalize_card_id(h.get("card")))
            for h in history
        ]
        overlap = 0
        max_k = min(len(self.last_history_tail), len(entries))
        for k in range(max_k, 0, -1):
            if self.last_history_tail[-k:] == entries[:k]:
                overlap = k
                break
        new_items = entries[overlap:]
        for turn, side, kind, cid in new_items:
            if not cid or kind != "play":
                continue
            if side == "self":
                self.own_played_cards.append(cid)
            elif side == "opponent":
                self.opp_played_cards.append(cid)
                if self.current_turn and turn == self.current_turn - 1:
                    self.opp_last_turn_played_cards.append(cid)
        self.last_history_tail = entries

    def observe_view(self, view: dict[str, Any]) -> None:
        assert_actor_visible_only(view)
        ctx = view["context"]
        entities = {e["ref"]: e for e in ctx["entities"]}
        own_side = next(p for p in ctx["players"] if p["side"] == "self")
        own_hero = entities.get(own_side.get("hero"), {})
        phase = ctx.get("phase")
        turn = int(ctx.get("turn") or 0)

        if self.we_went_first is None:
            if phase == "mulligan":
                offers = ctx.get("offers") or own_side.get("hand") or []
                if len(offers) in (3, 4):
                    self.we_went_first = len(offers) == 3
            elif turn > 0:
                self.we_went_first = (turn % 2) == 1

        prev_turn = self.current_turn
        is_new_turn = turn != prev_turn
        if is_new_turn:
            if prev_turn > 0 and phase != "mulligan":
                self.own_last_turn_played_cards = list(self.own_this_turn_played_cards)
                self.own_this_turn_played_cards = []
                self.opp_last_turn_played_cards = []
            self.current_turn = turn
            self.own_cards_played_this_turn = 0
            self.own_cthun_activations_this_turn = 0
            self.pending_cthun_board_activation = False
            self.own_gained_armor_this_turn = False
            self.last_own_armor = int(own_hero.get("armor") or 0)
            self.folded_followup = None
            self.inferred_enemy_stealth_refs = set()
        else:
            armor_now = int(own_hero.get("armor") or 0)
            if armor_now > self.last_own_armor:
                self.own_gained_armor_this_turn = True
            self.last_own_armor = armor_now

        self._sync_history(ctx.get("history") or [])

        # Track minions that left the board since the previous observation as public dead-minion approximation.
        own_field_ids = [
            normalize_card_id(entities[r].get("id"))
            for r in own_side.get("field") or ()
            if r in entities and entities[r].get("type") == "MINION"
        ]
        opp_side = next(p for p in ctx["players"] if p["side"] == "opponent")
        self.own_fatigue = _resolve_fatigue(own_side, self.own_fatigue)
        self.enemy_fatigue = _resolve_fatigue(opp_side, self.enemy_fatigue)

        ticks_elapsed = (
            max(1, (turn - prev_turn) // 2)
            if is_new_turn and prev_turn > 0 and phase != "mulligan" and turn > prev_turn
            else 0
        )
        new_dormant_by_ref: dict[str, int] = {}
        for side_name, side_obj in (("self", own_side), ("opponent", opp_side)):
            prev_pool: dict[str, list[int]] = {}
            for cid, rem in self.dormant_turns_by_side[side_name]:
                ticked = max(1, rem - ticks_elapsed) if ticks_elapsed > 0 else rem
                prev_pool.setdefault(cid, []).append(ticked)
            updated_list: list[tuple[str, int]] = []
            for r in side_obj.get("field") or ():
                ent = entities.get(r)
                if not ent or not ent.get("dormant"):
                    continue
                cid = normalize_card_id(ent.get("id"))
                explicit_turns = ent.get("dormantTurns")
                raw_dormant = ent.get("dormant")
                if isinstance(explicit_turns, int) and not isinstance(explicit_turns, bool) and explicit_turns > 0:
                    rem = explicit_turns
                    if prev_pool.get(cid):
                        prev_pool[cid].pop(0)
                elif isinstance(raw_dormant, int) and not isinstance(raw_dormant, bool) and raw_dormant > 1:
                    rem = raw_dormant
                    if prev_pool.get(cid):
                        prev_pool[cid].pop(0)
                elif prev_pool.get(cid):
                    rem = prev_pool[cid].pop(0)
                else:
                    rem = _infer_initial_dormant_turns(ent)
                updated_list.append((cid, rem))
                new_dormant_by_ref[r] = rem
            self.dormant_turns_by_side[side_name] = updated_list
        self.current_dormant_turns = new_dormant_by_ref
        enemy_field_ids = [
            normalize_card_id(entities[r].get("id"))
            for r in opp_side.get("field") or ()
            if r in entities and entities[r].get("type") == "MINION"
        ]
        if self.prev_own_field_ids:
            removed = Counter(self.prev_own_field_ids) - Counter(own_field_ids)
            for cid, cnt in removed.items():
                if cid:
                    self.own_dead_minions.extend([cid] * cnt)
        if self.prev_enemy_field_ids:
            removed = Counter(self.prev_enemy_field_ids) - Counter(enemy_field_ids)
            for cid, cnt in removed.items():
                if cid:
                    self.enemy_dead_minions.extend([cid] * cnt)
        self.prev_own_field_ids = own_field_ids
        self.prev_enemy_field_ids = enemy_field_ids

    def record_chosen_action(self, view: dict[str, Any], action_index: int) -> None:
        ctx = view["context"]
        entities = {e["ref"]: e for e in ctx["entities"]}
        action = view["legal_actions"][action_index]
        kind = action.get("kind")
        src = entities.get(action.get("source"), {})
        cid = normalize_card_id(src.get("id"))
        if kind == "play" and cid:
            self.own_cards_played_this_turn += 1
            self.own_this_turn_played_cards.append(cid)
            if cid == "BE_013":
                self.own_cthun_board_used_abilities = []
                self.own_cthun_activations_this_turn = 0
            self.pending_cthun_board_activation = False
            if src.get("type") == "SPELL":
                self.own_spells_played += 1
        elif kind == "activate" and cid == "BE_013":
            self.own_cthun_activations_this_turn += 1
            self.pending_cthun_board_activation = True
        elif kind == "choose":
            for ref in action.get("selected") or ():
                sel_cid = normalize_card_id(entities.get(ref, {}).get("id"))
                if sel_cid in CTHUN_ABILITY_IDS:
                    if sel_cid not in self.own_cthun_used_abilities:
                        self.own_cthun_used_abilities.append(sel_cid)
                    if self.pending_cthun_board_activation:
                        if sel_cid not in self.own_cthun_board_used_abilities:
                            self.own_cthun_board_used_abilities.append(sel_cid)
                        self.pending_cthun_board_activation = False
        else:
            self.pending_cthun_board_activation = False

    def estimate_own_deck_remaining(self, view: dict[str, Any]) -> list[str]:
        ctx = view["context"]
        entities = {e["ref"]: e for e in ctx["entities"]}
        own_side = next(p for p in ctx["players"] if p["side"] == "self")
        deck_count = int(own_side.get("deck") or 0)
        if deck_count <= 0:
            return []
        hand_counts = Counter(
            normalize_card_id(entities[r].get("id"))
            for r in own_side.get("hand") or ()
            if r in entities and entities[r].get("id")
        )
        played_counts = Counter(cid for cid in self.own_played_cards if cid != "GAME_005")
        remaining = Counter(self.starting_deck)
        for cid, cnt in (hand_counts + played_counts).items():
            if cid in remaining:
                remaining[cid] = max(0, remaining[cid] - cnt)
        cards: list[str] = []
        for cid in sorted(remaining):
            cards.extend([cid] * remaining[cid])
        if len(cards) > deck_count:
            cards = cards[:deck_count]
        elif len(cards) < deck_count:
            # Pad with starting-deck cards if extra cards were shuffled into deck.
            pool = sorted(self.starting_deck) or ["CS2_182"]
            i = 0
            while len(cards) < deck_count:
                cards.append(pool[i % len(pool)])
                i += 1
        return cards


def _entity_int_id(ref: str, ref_to_id: dict[str, int], id_to_ref: dict[int, str]) -> int:
    if ref not in ref_to_id:
        eid = len(ref_to_id) + 1
        ref_to_id[ref] = eid
        id_to_ref[eid] = ref
    return ref_to_id[ref]


def _hero_dto(
    side_info: dict[str, Any],
    entities: dict[str, dict[str, Any]],
    ref_to_id: dict[str, int],
    id_to_ref: dict[int, str],
    fallback_class: str,
    spells_played: int = 0,
    *,
    is_own: bool = False,
    attack_targets_by_ref: dict[str, set[str | None]] | None = None,
    hero_power_legal: bool | None = None,
    fatigue: int = 0,
) -> dict[str, Any]:
    hero_ref = side_info.get("hero")
    power_ref = side_info.get("power")
    weapon_ref = side_info.get("weapon")
    hero = entities.get(hero_ref, {})
    power = entities.get(power_ref, {})
    weapon = entities.get(weapon_ref) if weapon_ref else None

    hero_card_id = hero.get("id") or CLASS_TO_HERO_CARD.get(fallback_class, "HERO_01")
    cls = infer_class_from_hero_card(hero_card_id, fallback_class)

    mana_rem = int(side_info.get("mana") or 0)
    base_mana = int(side_info.get("maxMana") or 0)
    overload_owed = int(side_info.get("overloadPending") or 0)
    overload_locked = int(side_info.get("overloadLocked") or 0)
    max_mana = max(10, base_mana)
    available_base = base_mana - overload_locked
    if mana_rem >= available_base:
        used_mana = 0
        temp_mana = mana_rem - available_base
    else:
        used_mana = available_base - mana_rem
        temp_mana = 0

    cur_health = int(hero.get("health") if hero.get("health") is not None else 30)
    damage = int(hero.get("damage") or 0)
    base_health = int(hero.get("maxHealth") or (cur_health + damage) or 30)
    if base_health < cur_health + damage:
        base_health = cur_health + damage

    weapon_dto = None
    if weapon and int(weapon.get("durability") or 0) > 0:
        weapon_dto = {
            "CardId": normalize_card_id(weapon.get("id")),
            "Attack": int(weapon.get("atk") or 0),
            "Durability": max(1, int(weapon.get("durability") or 1)),
            "Damage": 0,
        }

    hero_atk = max(0, int(hero.get("atk") or 0))
    weapon_atk = int(weapon_dto["Attack"]) if weapon_dto else 0
    hero_windfury = bool(hero.get("windfury") or hero.get("megaWindfury"))
    hero_exhausted = bool(hero.get("exhausted"))
    hero_attacks = max(0, int(hero.get("attacksThisTurn") or 0))
    hero_cant_attack = bool(hero.get("cantAttack"))
    if (
        is_own
        and attack_targets_by_ref is not None
        and (hero_atk > 0 or weapon_atk > 0)
        and hero_ref not in attack_targets_by_ref
    ):
        hero_exhausted = True
        hero_attacks = max(hero_attacks, 2 if hero_windfury else 1)

    hp_cost = max(0, int(power.get("cost") if power.get("cost") is not None else 2))
    hp_exhausted = bool(power.get("exhausted") or power.get("passive"))
    if is_own and hero_power_legal is False and mana_rem >= hp_cost:
        hp_exhausted = True

    return {
        "EntityId": _entity_int_id(hero_ref, ref_to_id, id_to_ref) if hero_ref else 0,
        "HeroPowerEntityId": _entity_int_id(power_ref, ref_to_id, id_to_ref) if power_ref else 0,
        "Class": cls,
        "CardId": hero_card_id,
        "BaseHealth": max(1, base_health),
        "Damage": max(0, damage),
        "Armor": max(0, int(hero.get("armor") or 0)),
        "Attack": hero_atk,
        "Frozen": bool(hero.get("frozen")),
        "CantAttack": hero_cant_attack,
        "Exhausted": hero_exhausted,
        "AttacksThisTurn": hero_attacks,
        "Immune": bool(hero.get("immune")),
        "Windfury": hero_windfury,
        "BaseMana": max(0, base_mana),
        "UsedMana": max(0, used_mana),
        "TempMana": max(0, temp_mana),
        "MaxMana": max_mana,
        "OverloadOwed": max(0, overload_owed),
        "OverloadLocked": max(0, overload_locked),
        "HeroPowerId": normalize_hero_power_id(power.get("id")),
        "HeroPowerCost": hp_cost,
        "HeroPowerExhausted": hp_exhausted,
        "Fatigue": _resolve_fatigue(side_info, fatigue),
        "Corpses": max(0, int(side_info.get("corpses") or 0)),
        "SpellsPlayedThisGame": max(0, spells_played),
        "Weapon": weapon_dto,
    }


def _hand_card_dto(
    entity: dict[str, Any],
    ref_to_id: dict[str, int],
    id_to_ref: dict[int, str],
    *,
    playable_hand_refs: set[str] | None = None,
    available_mana: int | None = None,
    own_board_count: int | None = None,
) -> dict[str, Any]:
    cid = normalize_card_id(entity.get("id"))
    ref = entity["ref"]
    card_type = str(entity.get("type") or "")
    health = entity.get("durability") if card_type == "WEAPON" else entity.get("health")
    cost = max(0, int(entity.get("cost") or 0))
    preparing = bool(entity.get("preparing"))
    lock_enchant = next(
        (
            str(e.get("id"))
            for e in (entity.get("effects") or ())
            if isinstance(e, dict) and str(e.get("id") or "") in HAND_LOCK_ENCHANTMENT_IDS
        ),
        None,
    )
    cant_play = bool(entity.get("cantPlay")) or (lock_enchant is not None)
    if (
        not cant_play
        and not preparing
        and playable_hand_refs is not None
        and available_mana is not None
        and cost <= available_mana
        and ref not in playable_hand_refs
    ):
        board_has_space = own_board_count is None or own_board_count < 7
        if card_type == "WEAPON" or (card_type in ("MINION", "LOCATION") and board_has_space):
            cant_play = True

    dto: dict[str, Any] = {
        "EntityId": _entity_int_id(ref, ref_to_id, id_to_ref),
        "CardId": cid,
        "CardType": card_type,
        "Cost": cost,
        "Attack": max(0, int(entity.get("atk") or 0)),
        "Health": max(0, int(health or 0)),
        "Taunt": bool(entity.get("taunt")),
        "DivineShield": bool(entity.get("shield")),
        "Rush": bool(entity.get("rush")),
        "Charge": bool(entity.get("charge")),
        "Lifesteal": bool(entity.get("lifesteal")),
        "Reborn": bool(entity.get("reborn")),
        "Windfury": bool(entity.get("windfury") or entity.get("megaWindfury")),
        "Stealth": bool(entity.get("stealth")),
        "Poisonous": bool(entity.get("poisonous")),
        "Elusive": bool(entity.get("elusive")),
        "Preparing": preparing,
        "Prepared": bool(entity.get("prepared")),
        "CantPlay": cant_play,
    }
    if lock_enchant:
        dto["LockEnchantment"] = lock_enchant
    recipe = entity.get("assembleRecipe")
    if isinstance(recipe, list) and len(recipe) >= 3 and (recipe[1] or recipe[2]):
        dto["ModularPart1"] = int(recipe[1] or 0)
        dto["ModularPart2"] = int(recipe[2] or 0)
    return dto


def _board_entity_dto(
    entity: dict[str, Any],
    ref_to_id: dict[str, int],
    id_to_ref: dict[int, str],
    *,
    is_own: bool = False,
    activatable_refs: set[str] | None = None,
    attack_targets_by_ref: dict[str, set[str | None]] | None = None,
    opp_hero_ref: str | None = None,
    opp_has_taunt: bool = False,
    opp_has_attackable_minions: bool = False,
    inferred_stealth: bool = False,
    tracker: PublicMatchTracker | None = None,
) -> dict[str, Any]:
    cid = normalize_card_id(entity.get("id"))
    ref = entity["ref"]
    is_location = str(entity.get("type") or "") == "LOCATION" or (
        entity.get("durability") is not None and entity.get("health") is None
    )
    if is_location:
        max_hp = max(1, int(entity.get("durability") or 1))
        damage = 0
    else:
        cur_hp = int(entity.get("health") if entity.get("health") is not None else 1)
        damage = max(0, int(entity.get("damage") or 0))
        max_hp = max(1, int(entity.get("maxHealth") or (cur_hp + damage) or 1))
    enchants = [
        str(e.get("id"))
        for e in (entity.get("effects") or ())
        if isinstance(e, dict) and e.get("id")
    ]
    can_activate = activatable_refs is None or ref in activatable_refs
    location_cooldown = 0
    if is_location and (entity.get("exhausted") or (is_own and not can_activate)):
        location_cooldown = 1

    is_rush = bool(entity.get("rush"))
    is_windfury = bool(entity.get("windfury") or entity.get("megaWindfury"))
    atk_val = max(0, int(entity.get("atk") or 0))
    exhausted = bool(entity.get("exhausted"))
    cant_attack = bool(entity.get("cantAttack"))
    attacks_this_turn = max(0, int(entity.get("attacksThisTurn") or 0))
    # SyncLiveMinionReadiness treats NumTurnsInPlay <= 1 as playedThisTurn.
    num_turns_in_play = 0 if exhausted else 2

    if is_own and not is_location and attack_targets_by_ref is not None:
        targets = attack_targets_by_ref.get(ref, set())
        if targets:
            exhausted = False
            if is_rush and not opp_has_taunt and opp_hero_ref not in targets:
                num_turns_in_play = 1
            else:
                num_turns_in_play = 2
        elif not can_activate:
            if (
                atk_val > 0
                and not entity.get("exhausted")
                and not entity.get("frozen")
                and not entity.get("dormant")
                and attacks_this_turn == 0
            ):
                if is_rush and not opp_has_attackable_minions:
                    exhausted = False
                    num_turns_in_play = 1
                else:
                    exhausted = True
                    cant_attack = True
                    num_turns_in_play = 0
                    attacks_this_turn = max(attacks_this_turn, 2 if is_windfury else 1)
            elif atk_val > 0:
                exhausted = True
                num_turns_in_play = 0
                attacks_this_turn = max(attacks_this_turn, 2 if is_windfury else 1)

    is_dormant = bool(entity.get("dormant"))
    dormant_turns = 0
    if is_dormant:
        if tracker is not None and ref in tracker.current_dormant_turns:
            dormant_turns = max(1, int(tracker.current_dormant_turns[ref]))
        else:
            dormant_turns = _infer_initial_dormant_turns(entity)

    dto: dict[str, Any] = {
        "EntityId": _entity_int_id(ref, ref_to_id, id_to_ref),
        "CardId": cid,
        "Cost": max(0, int(entity.get("cost") or 0)),
        "Attack": atk_val,
        "Health": max_hp,
        "Damage": damage,
        "Taunt": bool(entity.get("taunt")),
        "DivineShield": bool(entity.get("shield")),
        "Frozen": bool(entity.get("frozen")),
        "CantAttack": cant_attack,
        "Exhausted": exhausted,
        "AttacksThisTurn": attacks_this_turn,
        "NumTurnsInPlay": num_turns_in_play,
        "Stealth": bool(entity.get("stealth")) or inferred_stealth,
        "Immune": bool(entity.get("immune")),
        "Silenced": bool(entity.get("silenced")),
        "Dormant": 1 if is_dormant else 0,
        "DormantTurns": dormant_turns,
        "Reborn": bool(entity.get("reborn")),
        "Rush": is_rush,
        "Charge": bool(entity.get("charge")),
        "Windfury": is_windfury,
        "SpellPower": max(0, int(entity.get("spellpower") or 0)),
        "Lifesteal": bool(entity.get("lifesteal")),
        "Poisonous": bool(entity.get("poisonous")),
        "Elusive": bool(entity.get("elusive")),
        "IsLocation": is_location,
        "Cooldown": location_cooldown,
        "Enchantments": enchants,
    }
    if is_own and cid == "BE_013" and tracker is not None:
        if tracker.own_cthun_board_used_abilities:
            dto["UsedAbilities"] = list(tracker.own_cthun_board_used_abilities)
        acts_this_turn = tracker.own_cthun_activations_this_turn
        if not can_activate:
            acts_this_turn = max(acts_this_turn, 2)
        if acts_this_turn > 0:
            dto["OldGodActivationsThisTurn"] = acts_this_turn
    recipe = entity.get("assembleRecipe")
    if isinstance(recipe, list) and len(recipe) >= 3 and (recipe[1] or recipe[2]):
        dto["ModularPart1"] = int(recipe[1] or 0)
        dto["ModularPart2"] = int(recipe[2] or 0)
    return dto


def build_advisor_request(
    view: dict[str, Any],
    tracker: PublicMatchTracker,
    *,
    match_id: int = 0,
) -> tuple[dict[str, Any], dict[int, str]]:
    """Convert an actor-visible `ai_contract` view into a HearthPilot AdvisorRequest."""
    assert_actor_visible_only(view)
    ctx = view["context"]
    entities = {e["ref"]: e for e in ctx["entities"]}
    own_side = next(p for p in ctx["players"] if p["side"] == "self")
    opp_side = next(p for p in ctx["players"] if p["side"] == "opponent")
    ref_to_id: dict[str, int] = {}
    id_to_ref: dict[int, str] = {}

    own_hero_card = entities.get(own_side.get("hero"), {}).get("id")
    opp_hero_card = entities.get(opp_side.get("hero"), {}).get("id")
    own_class = infer_class_from_hero_card(own_hero_card, tracker.hero_class)
    opp_class = infer_class_from_hero_card(opp_hero_card, "WARRIOR")
    phase = ctx.get("phase")

    if phase == "mulligan":
        offer_refs = list(ctx.get("offers") or own_side.get("hand") or [])
        offered = []
        for ref in offer_refs:
            ent = entities.get(ref, {})
            cid = normalize_card_id(ent.get("id"))
            if cid == "GAME_005":
                continue
            offered.append(
                {
                    "EntityId": _entity_int_id(ref, ref_to_id, id_to_ref),
                    "CardId": cid,
                    "Cost": max(0, int(ent.get("cost") or 0)),
                }
            )
        has_coin = (
            (not tracker.we_went_first)
            if tracker.we_went_first is not None
            else len(offered) >= 4
        )
        req: dict[str, Any] = {
            "Type": "mulligan",
            "DeckName": tracker.deck_name,
            "DeckCode": tracker.deck_code,
            "OpponentClass": opp_class,
            "HasCoin": bool(has_coin),
            "Offered": offered,
        }
        return req, id_to_ref

    activatable_refs: set[str] | None = None
    playable_hand_refs: set[str] | None = None
    attack_targets_by_ref: dict[str, set[str | None]] | None = None
    hero_power_legal: bool | None = None
    opp_hero_ref = opp_side.get("hero")
    opp_field_refs = [r for r in (opp_side.get("field") or ()) if r in entities]
    opp_has_taunt = any(
        bool(entities[r].get("taunt"))
        and not bool(entities[r].get("stealth"))
        and not bool(entities[r].get("dormant"))
        for r in opp_field_refs
    )
    inferred_enemy_stealth: set[str] = set(tracker.inferred_enemy_stealth_refs)
    if phase == "action":
        legal_actions = view.get("legal_actions") or []
        legal_mask = view.get("legal_mask") or [True] * len(legal_actions)
        activatable_refs = set()
        playable_hand_refs = set()
        attack_targets_by_ref = {}
        all_targeted_refs: set[str] = set()
        hero_power_legal = False
        for idx, act in enumerate(legal_actions):
            if not legal_mask[idx]:
                continue
            k = act.get("kind")
            if k == "hero_power":
                hero_power_legal = True
            tgt_r = act.get("target")
            if tgt_r:
                all_targeted_refs.add(tgt_r)
            src_r = act.get("source")
            if not src_r:
                continue
            if k == "play":
                playable_hand_refs.add(src_r)
            elif k == "activate":
                activatable_refs.add(src_r)
            elif k == "attack":
                attack_targets_by_ref.setdefault(src_r, set()).add(tgt_r)

        # Any minion that is legally targetable right now cannot be stealthed.
        inferred_enemy_stealth -= all_targeted_refs
        tracker.inferred_enemy_stealth_refs -= all_targeted_refs

        # Infer enemy Stealth strictly from board-wide attack probes in legal_actions.
        board_wide_probe_targets: set[str | None] = set()
        has_board_wide_probe = False
        for targets in attack_targets_by_ref.values():
            if opp_hero_ref in targets or (targets and not opp_has_taunt):
                has_board_wide_probe = True
                board_wide_probe_targets.update(targets)
        if has_board_wide_probe:
            for r in opp_field_refs:
                ent = entities[r]
                is_loc = str(ent.get("type") or "") == "LOCATION" or (
                    ent.get("durability") is not None and ent.get("health") is None
                )
                if is_loc or ent.get("dormant") or ent.get("immune"):
                    continue
                if r not in board_wide_probe_targets:
                    inferred_enemy_stealth.add(r)
                    tracker.inferred_enemy_stealth_refs.add(r)

        opp_has_taunt = any(
            bool(entities[r].get("taunt"))
            and not bool(entities[r].get("stealth"))
            and not bool(entities[r].get("dormant"))
            and r not in inferred_enemy_stealth
            for r in opp_field_refs
        )

    opp_has_attackable_minions = any(
        not (
            str(entities[r].get("type") or "") == "LOCATION"
            or (entities[r].get("durability") is not None and entities[r].get("health") is None)
        )
        and not bool(entities[r].get("dormant"))
        and not bool(entities[r].get("stealth"))
        and not bool(entities[r].get("immune"))
        and r not in inferred_enemy_stealth
        for r in opp_field_refs
    )

    own_hero = _hero_dto(
        own_side,
        entities,
        ref_to_id,
        id_to_ref,
        own_class,
        spells_played=tracker.own_spells_played,
        is_own=True,
        attack_targets_by_ref=attack_targets_by_ref,
        hero_power_legal=hero_power_legal,
        fatigue=tracker.own_fatigue,
    )
    enemy_hero = _hero_dto(
        opp_side,
        entities,
        ref_to_id,
        id_to_ref,
        opp_class,
        fatigue=tracker.enemy_fatigue,
    )
    own_mana_rem = max(0, int(own_side.get("mana") or 0))
    own_board_refs = [r for r in (own_side.get("field") or ()) if r in entities]
    own_hand = [
        _hand_card_dto(
            entities[r],
            ref_to_id,
            id_to_ref,
            playable_hand_refs=playable_hand_refs,
            available_mana=own_mana_rem,
            own_board_count=len(own_board_refs),
        )
        for r in (own_side.get("hand") or ())
        if r in entities
    ]
    own_board = [
        _board_entity_dto(
            entities[r],
            ref_to_id,
            id_to_ref,
            is_own=True,
            activatable_refs=activatable_refs,
            attack_targets_by_ref=attack_targets_by_ref,
            opp_hero_ref=opp_hero_ref,
            opp_has_taunt=opp_has_taunt,
            opp_has_attackable_minions=opp_has_attackable_minions,
            tracker=tracker,
        )
        for r in own_board_refs
    ]
    enemy_board = [
        _board_entity_dto(
            entities[r],
            ref_to_id,
            id_to_ref,
            inferred_stealth=(r in inferred_enemy_stealth),
            tracker=tracker,
        )
        for r in opp_field_refs
    ]
    own_secrets = [
        {
            "EntityId": _entity_int_id(r, ref_to_id, id_to_ref),
            "CardId": normalize_card_id(entities[r].get("id")),
            "QuestProgress": 0,
            "QuestTotal": int(entities[r].get("objectiveRemaining") or 0),
        }
        for r in (own_side.get("secrets") or ())
        if r in entities
    ]

    turn = max(1, int(ctx.get("turn") or 1))
    we_went_first = (
        tracker.we_went_first
        if tracker.we_went_first is not None
        else ((turn % 2) == 1)
    )

    req = {
        "Type": "choose" if phase == "choice" else "advise",
        "DeckName": tracker.deck_name,
        "DeckCode": tracker.deck_code,
        "Turn": turn,
        "MatchId": int(match_id),
        "OwnCardsPlayedThisTurn": tracker.own_cards_played_this_turn,
        "PendingChoice": phase == "choice",
        "WeWentFirst": bool(we_went_first),
        "IsOwnTurn": True,
        "OwnGainedArmorThisTurn": bool(tracker.own_gained_armor_this_turn),
        "OwnDeckStartedWithCthun": bool(tracker.started_with_cthun),
        "OwnCthunUsedAbilities": list(tracker.own_cthun_used_abilities),
        "OwnPlayedCards": list(tracker.own_played_cards[-40:]),
        "OwnLastTurnPlayedCards": list(tracker.own_last_turn_played_cards),
        "OpponentLastTurnOtherPlayedCards": list(tracker.opp_last_turn_played_cards),
        "OwnHero": own_hero,
        "EnemyHero": enemy_hero,
        "OwnHand": own_hand,
        "OwnBoard": own_board,
        "EnemyBoard": enemy_board,
        "OwnSecrets": own_secrets,
        "EnemySecretCount": max(0, int(opp_side.get("secretCount") or 0)),
        "OwnDeckRemaining": tracker.estimate_own_deck_remaining(view),
        "OwnDeadMinions": list(tracker.own_dead_minions[-30:]),
        "EnemyDeadMinions": list(tracker.enemy_dead_minions[-30:]),
        "EnemyHandCount": max(0, int(opp_side.get("handCount") or 0)),
        "EnemyDeckCount": max(0, int(opp_side.get("deck") or 0)),
        "OppPlayed": list(tracker.opp_played_cards[-40:]),
    }

    if phase == "choice":
        option_refs: list[str] = []
        for action in view.get("legal_actions") or ():
            sel = action.get("selected") or ()
            if sel and sel[0] not in option_refs:
                option_refs.append(sel[0])
        is_target = bool(option_refs) and all(
            entities.get(r, {}).get("zone") in ("field", "hero") for r in option_refs
        )
        req["ChoiceType"] = "TARGET" if is_target else "GENERAL"
        req["ChoiceSource"] = (
            tracker.own_this_turn_played_cards[-1]
            if tracker.own_this_turn_played_cards
            else ""
        )
        req["ChoiceOptions"] = [
            _hand_card_dto(entities[r], ref_to_id, id_to_ref)
            for r in option_refs
            if r in entities
        ]

    return req, id_to_ref


def _match_step_to_legal(
    step: dict[str, Any],
    view: dict[str, Any],
    id_to_ref: dict[int, str],
) -> tuple[int | None, str | None]:
    """Match a single DescribeStep object to a legal action index.

    Returns `(index, relaxation_kind)` where `relaxation_kind` is None on an
    exact match, or a descriptive string when placement or entity-id matching
    had to be relaxed.
    """
    raw_type = str(step.get("type") or "").upper()
    kind = ADVISOR_TYPE_TO_KIND.get(raw_type)
    if not kind:
        return None, None

    legal_actions = view["legal_actions"]
    legal_mask = view.get("legal_mask") or [True] * len(legal_actions)
    entities = {e["ref"]: e for e in view["context"]["entities"]}
    own_side = next(p for p in view["context"]["players"] if p["side"] == "self")
    opp_side = next(p for p in view["context"]["players"] if p["side"] == "opponent")

    if kind == "end_turn":
        for idx, act in enumerate(legal_actions):
            if legal_mask[idx] and act.get("kind") == "end_turn":
                return idx, None
        return None, None

    src_id = int(step.get("sourceEntityId") or 0)
    tgt_id = int(step.get("targetEntityId") or 0)
    src_unresolved = src_id > 0 and src_id not in id_to_ref
    tgt_unresolved = tgt_id > 0 and tgt_id not in id_to_ref
    src_ref = id_to_ref.get(src_id) if src_id > 0 else None
    tgt_ref = id_to_ref.get(tgt_id) if tgt_id > 0 else None

    if kind == "hero_power" and src_ref is None and not src_unresolved:
        src_ref = own_side.get("power")
    if raw_type == "HERO_ATTACK" and src_ref is None and not src_unresolved:
        src_ref = own_side.get("hero")
    if tgt_ref is None and not tgt_unresolved:
        tgt_label = str(step.get("target") or "")
        if tgt_label == "__ENEMY_HERO__":
            tgt_ref = opp_side.get("hero")
        elif tgt_label == "__OWN_HERO__":
            tgt_ref = own_side.get("hero")

    pos_raw = step.get("position")
    position = int(pos_raw) if isinstance(pos_raw, int) and pos_raw >= 0 else None
    choose_one = int(step.get("chooseOne") or 0)

    def pick_branch(candidates: list[int]) -> int | None:
        if not candidates:
            return None
        if choose_one > 0:
            # Group unique branches in legal_actions order and pick 1-based ordinal.
            ordered_branches: list[Any] = []
            for idx in candidates:
                b = legal_actions[idx].get("branch")
                if b not in ordered_branches:
                    ordered_branches.append(b)
            if 1 <= choose_one <= len(ordered_branches):
                wanted_branch = ordered_branches[choose_one - 1]
                for idx in candidates:
                    if legal_actions[idx].get("branch") == wanted_branch:
                        return idx
        return candidates[0]

    # 1) Exact entity-ref + placement match (only when nonzero IDs resolved).
    # Note: AdvisorEngine folds Old God ability + target choice into a single
    # ACTIVATE_OLD_GOD step with targetEntityId set, whereas Bridge.dll exposes
    # `activate` with target=None followed by separate `choice` steps.
    ignore_folded_target = raw_type == "ACTIVATE_OLD_GOD"
    exact = []
    same_endpoints = []
    if not src_unresolved and (ignore_folded_target or not tgt_unresolved):
        for idx, act in enumerate(legal_actions):
            if not legal_mask[idx] or act.get("kind") != kind:
                continue
            if src_ref is not None and act.get("source") != src_ref:
                continue
            if not (ignore_folded_target and act.get("target") is None):
                if (tgt_ref is not None or act.get("target") is not None) and act.get("target") != tgt_ref:
                    continue
            same_endpoints.append(idx)
            act_pos = act.get("placement")
            if position is None or act_pos is None or act_pos == position:
                exact.append(idx)

    if exact:
        return pick_branch(exact), None
    if same_endpoints:
        return pick_branch(same_endpoints), "placement_relaxed"

    # 2) Card-ID fallback if entity IDs shifted across snapshot reconstruction.
    src_card = normalize_card_id(str(step.get("source") or ""))
    tgt_card = normalize_card_id(str(step.get("target") or ""))
    card_matches = []
    for idx, act in enumerate(legal_actions):
        if not legal_mask[idx] or act.get("kind") != kind:
            continue
        a_src_id = normalize_card_id(entities.get(act.get("source"), {}).get("id"))
        a_tgt = act.get("target")
        if src_card == "__OWN_HERO__":
            if act.get("source") != own_side.get("hero"):
                continue
        elif src_card and src_card != "__ENEMY_HERO__":
            if a_src_id != src_card:
                continue
        elif src_unresolved:
            continue
        if tgt_ref is not None:
            if a_tgt != tgt_ref:
                continue
        elif tgt_card == "__ENEMY_HERO__":
            if a_tgt != opp_side.get("hero"):
                continue
        elif tgt_card == "__OWN_HERO__":
            if a_tgt != own_side.get("hero"):
                continue
        elif tgt_card:
            a_tgt_id = normalize_card_id(entities.get(a_tgt, {}).get("id"))
            if a_tgt_id != tgt_card:
                continue
        elif tgt_unresolved or a_tgt is not None:
            continue
        card_matches.append(idx)

    if card_matches:
        return pick_branch(card_matches), "card_id_fallback"
    return None, None


def try_apply_folded_followup(
    view: dict[str, Any],
    folded_followup: dict[str, Any] | None,
) -> MappingResult | None:
    """Resolve an immediate Old God ability/target choice already decided by Advisor."""
    if not folded_followup or view["context"].get("phase") != "choice":
        return None
    entities = {e["ref"]: e for e in view["context"]["entities"]}
    legal_actions = view["legal_actions"]
    legal_mask = view.get("legal_mask") or [True] * len(legal_actions)
    ability = normalize_card_id(folded_followup.get("ability"))
    target_ref = folded_followup.get("target_ref")
    target_card = normalize_card_id(folded_followup.get("target_card"))
    if ability:
        for idx, act in enumerate(legal_actions):
            if not legal_mask[idx] or act.get("kind") != "choose":
                continue
            sel = act.get("selected") or ()
            if sel and normalize_card_id(entities.get(sel[0], {}).get("id")) == ability:
                next_follow = (
                    {"target_ref": target_ref, "target_card": target_card}
                    if (target_ref or target_card)
                    else None
                )
                return MappingResult(
                    index=idx,
                    reason="hp_folded_ability",
                    folded_followup=next_follow,
                )
    if target_ref or target_card:
        for idx, act in enumerate(legal_actions):
            if not legal_mask[idx] or act.get("kind") != "choose":
                continue
            sel = act.get("selected") or ()
            if sel and target_ref and sel[0] == target_ref:
                return MappingResult(index=idx, reason="hp_folded_target")
        if target_card:
            for idx, act in enumerate(legal_actions):
                if not legal_mask[idx] or act.get("kind") != "choose":
                    continue
                sel = act.get("selected") or ()
                if sel and normalize_card_id(entities.get(sel[0], {}).get("id")) == target_card:
                    return MappingResult(index=idx, reason="hp_folded_target")
    return None


def _default_legal_fallback(view: dict[str, Any]) -> int:
    legal_actions = view["legal_actions"]
    legal_mask = view.get("legal_mask") or [True] * len(legal_actions)
    for idx, act in enumerate(legal_actions):
        if legal_mask[idx] and act.get("kind") == "end_turn":
            return idx
    for idx, ok in enumerate(legal_mask):
        if ok:
            return idx
    raise RuntimeError("No legal action available in view")


def _safe_action_fallback(
    view: dict[str, Any],
    preferred_step: dict[str, Any] | None,
    id_to_ref: dict[int, str],
) -> int:
    """Choose a safe active fallback during action phase instead of blindly ending turn."""
    ctx = view["context"]
    if ctx.get("phase") != "action":
        return _default_legal_fallback(view)

    legal_actions = view["legal_actions"]
    legal_mask = view.get("legal_mask") or [True] * len(legal_actions)
    legal_indices = [idx for idx, ok in enumerate(legal_mask) if ok]
    if not legal_indices:
        raise RuntimeError("No legal action available in view")

    entities = {e["ref"]: e for e in ctx["entities"]}
    own_side = next(p for p in ctx["players"] if p["side"] == "self")
    opp_side = next(p for p in ctx["players"] if p["side"] == "opponent")
    opp_hero_ref = opp_side.get("hero")
    own_hero_ref = own_side.get("hero")

    def is_safe_target(act: dict[str, Any]) -> bool:
        tgt = act.get("target")
        if tgt is None:
            return True
        ent = entities.get(tgt, {})
        return ent.get("owner") == "opponent"

    def attack_rank(idx: int) -> tuple[int, int, int, int]:
        act = legal_actions[idx]
        tgt = act.get("target")
        if tgt == opp_hero_ref:
            return (2, 0, 0, -idx)
        ent = entities.get(tgt, {})
        return (
            1,
            1 if ent.get("taunt") else 0,
            int(ent.get("atk") or 0),
            -int(ent.get("health") or 0),
        )

    def play_rank(idx: int) -> tuple[int, int, int, int]:
        act = legal_actions[idx]
        src = entities.get(act.get("source"), {})
        cid = normalize_card_id(src.get("id"))
        is_coin = 1 if cid == "GAME_005" else 0
        cost = int(src.get("cost") or 0)
        untargeted = 1 if act.get("target") is None else 0
        return (1 - is_coin, cost, untargeted, -idx)

    pref_kind: str | None = None
    pref_src_ref: str | None = None
    pref_src_card: str = ""
    if isinstance(preferred_step, dict):
        raw_type = str(preferred_step.get("type") or "").upper()
        pref_kind = ADVISOR_TYPE_TO_KIND.get(raw_type)
        if pref_kind == "end_turn":
            return _default_legal_fallback(view)
        src_eid = int(preferred_step.get("sourceEntityId") or 0)
        if src_eid > 0 and src_eid in id_to_ref:
            pref_src_ref = id_to_ref[src_eid]
        pref_src_card = normalize_card_id(str(preferred_step.get("source") or ""))
        if pref_src_ref is None and pref_src_card == "__OWN_HERO__":
            pref_src_ref = own_hero_ref

    def matches_pref_source(act: dict[str, Any]) -> bool:
        if pref_src_ref is not None:
            return act.get("source") == pref_src_ref
        if pref_src_card and pref_src_card not in ("__OWN_HERO__", "__ENEMY_HERO__"):
            return normalize_card_id(entities.get(act.get("source"), {}).get("id")) == pref_src_card
        return False

    # 1) Same kind + same source (e.g. attack redirected to active Taunt, or spell to another valid enemy target).
    if pref_kind is not None:
        same_src = [
            idx
            for idx in legal_indices
            if legal_actions[idx].get("kind") == pref_kind and matches_pref_source(legal_actions[idx])
        ]
        if same_src:
            if pref_kind == "attack":
                return max(same_src, key=attack_rank)
            safe_same_src = [idx for idx in same_src if is_safe_target(legal_actions[idx])]
            if safe_same_src:
                return safe_same_src[0]

        # 2) Same kind with any legal source.
        same_kind = [idx for idx in legal_indices if legal_actions[idx].get("kind") == pref_kind]
        if same_kind:
            if pref_kind == "attack":
                return max(same_kind, key=attack_rank)
            safe_same_kind = [idx for idx in same_kind if is_safe_target(legal_actions[idx])]
            if safe_same_kind:
                if pref_kind == "play":
                    non_coin = [
                        idx
                        for idx in safe_same_kind
                        if normalize_card_id(entities.get(legal_actions[idx].get("source"), {}).get("id")) != "GAME_005"
                    ]
                    if non_coin:
                        return max(non_coin, key=play_rank)
                else:
                    return safe_same_kind[0]

    # 3) Active-turn rescue: prefer safe active actions before ending a turn with unspent mana / attacks.
    safe_activates = [
        idx
        for idx in legal_indices
        if legal_actions[idx].get("kind") == "activate" and is_safe_target(legal_actions[idx])
    ]
    if safe_activates:
        return safe_activates[0]

    safe_plays = [
        idx
        for idx in legal_indices
        if legal_actions[idx].get("kind") == "play"
        and is_safe_target(legal_actions[idx])
        and normalize_card_id(entities.get(legal_actions[idx].get("source"), {}).get("id")) != "GAME_005"
    ]
    if safe_plays:
        return max(safe_plays, key=play_rank)

    legal_attacks = [idx for idx in legal_indices if legal_actions[idx].get("kind") == "attack"]
    if legal_attacks:
        return max(legal_attacks, key=attack_rank)

    safe_powers = [
        idx
        for idx in legal_indices
        if legal_actions[idx].get("kind") == "hero_power" and is_safe_target(legal_actions[idx])
    ]
    if safe_powers:
        return safe_powers[0]

    return _default_legal_fallback(view)


def map_advisor_response(
    view: dict[str, Any],
    response: dict[str, Any],
    id_to_ref: dict[int, str],
) -> MappingResult:
    """Map an AutoStoneAdvisor response to a Bridge.dll `legal_actions` index."""
    warnings = list(response.get("warnings") or [])
    if not response or not response.get("ok"):
        idx = _default_legal_fallback(view)
        return MappingResult(
            index=idx,
            reason="hp_error_fallback",
            mismatch_kind="advisor_error",
            detail=str((response or {}).get("error") or "empty response"),
            warnings=warnings,
        )

    phase = view["context"].get("phase")
    legal_actions = view["legal_actions"]
    legal_mask = view.get("legal_mask") or [True] * len(legal_actions)
    entities = {e["ref"]: e for e in view["context"]["entities"]}

    if phase == "mulligan":
        replace_items = response.get("replace") or []
        wanted_refs = {
            id_to_ref[int(item["entityId"])]
            for item in replace_items
            if int(item.get("entityId") or 0) in id_to_ref
        }
        for idx, act in enumerate(legal_actions):
            if legal_mask[idx] and act.get("kind") == "mulligan":
                if set(act.get("selected") or ()) == wanted_refs:
                    return MappingResult(index=idx, reason="hp_mulligan", warnings=warnings)
        # Fallback by multiset of card IDs to replace.
        wanted_cards = Counter(normalize_card_id(item.get("cardId")) for item in replace_items)
        for idx, act in enumerate(legal_actions):
            if legal_mask[idx] and act.get("kind") == "mulligan":
                act_cards = Counter(
                    normalize_card_id(entities.get(r, {}).get("id"))
                    for r in (act.get("selected") or ())
                )
                if act_cards == wanted_cards:
                    return MappingResult(
                        index=idx,
                        reason="hp_mulligan_card_fallback",
                        mismatch_kind="card_id_fallback",
                        detail=f"mulligan matched by card multiset: {dict(wanted_cards)}",
                        warnings=warnings,
                    )
        idx = _default_legal_fallback(view)
        return MappingResult(
            index=idx,
            reason="hp_mulligan_hard_fallback",
            mismatch_kind="hard_fallback",
            detail=f"unmatched mulligan replace={replace_items}",
            warnings=warnings,
        )

    if phase == "choice":
        options = response.get("options") or []
        for rank, opt in enumerate(options):
            eid = int(opt.get("entityId") or 0)
            ref = id_to_ref.get(eid)
            if ref:
                for idx, act in enumerate(legal_actions):
                    if legal_mask[idx] and act.get("kind") == "choose":
                        sel = act.get("selected") or ()
                        if sel and sel[0] == ref:
                            if rank == 0:
                                return MappingResult(index=idx, reason="hp_choose", warnings=warnings)
                            return MappingResult(
                                index=idx,
                                reason="hp_choose_candidate_fallback",
                                mismatch_kind="candidate_fallback",
                                detail=f"top choose option unavailable; used rank={rank} {opt}",
                                warnings=warnings,
                            )
            cid = normalize_card_id(opt.get("cardId"))
            if cid:
                for idx, act in enumerate(legal_actions):
                    if legal_mask[idx] and act.get("kind") == "choose":
                        sel = act.get("selected") or ()
                        if sel and normalize_card_id(entities.get(sel[0], {}).get("id")) == cid:
                            return MappingResult(
                                index=idx,
                                reason="hp_choose_card_fallback",
                                mismatch_kind="card_id_fallback",
                                detail=f"choose matched by cardId={cid} rank={rank}",
                                warnings=warnings,
                            )
        idx = _default_legal_fallback(view)
        return MappingResult(
            index=idx,
            reason="hp_choose_hard_fallback",
            mismatch_kind="hard_fallback",
            detail=f"unmatched choose options={options[:3]}",
            warnings=warnings,
        )

    # Normal action phase (`advise`): check `line[0]`, then iterate `candidates[]`.
    line = response.get("line") or []
    first_step = line[0] if line and isinstance(line[0], dict) else None
    if first_step is not None:
        idx, relax = _match_step_to_legal(first_step, view, id_to_ref)
        if idx is not None:
            folded = None
            if str(first_step.get("type") or "").upper() == "ACTIVATE_OLD_GOD":
                ab = normalize_card_id(first_step.get("ability"))
                tgt_id = int(first_step.get("targetEntityId") or 0)
                tgt_ref = id_to_ref.get(tgt_id) if tgt_id > 0 else None
                tgt_card = normalize_card_id(first_step.get("target"))
                if ab or tgt_ref or tgt_card:
                    folded = {"ability": ab, "target_ref": tgt_ref, "target_card": tgt_card}
            return MappingResult(
                index=idx,
                reason="hp_advise" if relax is None else f"hp_{relax}",
                mismatch_kind=relax,
                detail="" if relax is None else f"step={first_step}",
                warnings=warnings,
                folded_followup=folded,
            )

    candidates = response.get("candidates") or []
    for rank, cand in enumerate(candidates):
        step = cand.get("step") if isinstance(cand, dict) else None
        if not isinstance(step, dict):
            continue
        idx, relax = _match_step_to_legal(step, view, id_to_ref)
        if idx is not None:
            return MappingResult(
                index=idx,
                reason="hp_candidate_fallback",
                mismatch_kind="candidate_fallback",
                detail=f"line[0]={first_step} unmatched; used candidate[{rank}]={step} (relax={relax})",
                warnings=warnings,
            )

    idx = _safe_action_fallback(view, first_step, id_to_ref)
    return MappingResult(
        index=idx,
        reason="hp_hard_fallback",
        mismatch_kind="hard_fallback",
        detail=f"line[0]={first_step} and {len(candidates)} candidates unmatched",
        warnings=warnings,
    )


class HearthPilotBridgeClient:
    """Manages a persistent `autostone_advisor_bridge.py` JSON-line daemon."""

    def __init__(self, config: HearthPilotConfig):
        self.config = config
        self.proc: subprocess.Popen[str] | None = None
        self.ready_info: dict[str, Any] = {}
        self._stdout_q: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._start()

    def _build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        dotnet = self.config.dotnet_exe or os.getenv("DOTNET_EXE") or shutil.which("dotnet")
        if not dotnet:
            candidate = Path.home() / ".dotnet/dotnet"
            if candidate.is_file():
                dotnet = str(candidate)
        if dotnet:
            dotnet_dir = str(Path(dotnet).resolve().parent)
            env["DOTNET_ROOT"] = dotnet_dir
            env["PATH"] = dotnet_dir + os.pathsep + env.get("PATH", "")
        return env

    def _start(self) -> None:
        script = self.config.resolved_bridge_script()
        worker = self.config.resolved_worker()
        ckpt = self.config.ckpt.resolve()
        decks = self.config.resolved_decks()
        for label, path in (
            ("bridge script", script),
            ("Experiment.dll", worker),
            ("checkpoint", ckpt),
            ("decks json", decks),
        ):
            if not path.is_file():
                raise FileNotFoundError(f"HearthPilot {label} not found: {path}")

        cmd = self.config.bridge_command()
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(script.parent),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=self._build_env(),
        )

        def read_stdout() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            try:
                for line in self.proc.stdout:
                    self._stdout_q.put(line)
            finally:
                self._stdout_q.put(None)

        def read_stderr() -> None:
            assert self.proc is not None and self.proc.stderr is not None
            for line in self.proc.stderr:
                self._stderr_lines.append(line.rstrip())
                if len(self._stderr_lines) > 200:
                    del self._stderr_lines[:100]

        threading.Thread(target=read_stdout, daemon=True).start()
        threading.Thread(target=read_stderr, daemon=True).start()

        line = self._read_line(self.config.startup_timeout_s)
        info = json.loads(line)
        if info.get("status") != "ready":
            raise RuntimeError(f"Unexpected HearthPilot startup handshake: {info}")
        self.ready_info = info

    def _read_line(self, timeout_s: float) -> str:
        try:
            line = self._stdout_q.get(timeout=timeout_s)
        except queue.Empty as exc:
            tail = "\n".join(self._stderr_lines[-20:])
            raise TimeoutError(
                f"HearthPilot advisor timed out after {timeout_s}s.\nstderr:\n{tail}"
            ) from exc
        if line is None:
            tail = "\n".join(self._stderr_lines[-20:])
            code = self.proc.poll() if self.proc else None
            raise RuntimeError(
                f"HearthPilot advisor exited unexpectedly (code={code}).\nstderr:\n{tail}"
            )
        return line

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.proc is not None and self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        return json.loads(self._read_line(self.config.request_timeout_s))

    def close(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc = None


def _extract_public_next_fatigue(raw: dict[str, Any]) -> tuple[int | None, int | None]:
    """Extract only the two public `nextFatigue` counters from a Bridge snapshot."""
    current = raw.get("current")
    own_nf: int | None = None
    opp_nf: int | None = None
    for p in raw.get("players") or ():
        nf = p.get("nextFatigue")
        if nf is None:
            continue
        if p.get("entity") == current:
            own_nf = int(nf)
        else:
            opp_nf = int(nf)
    return own_nf, opp_nf


class HearthPilotPlayer:
    """Actor-only player wrapping HearthPilotBridgeClient for Bridge.dll games."""

    def __init__(
        self,
        client: HearthPilotBridgeClient,
        *,
        deck_name: str,
        hero_class: str,
        cards: list[str],
        deck_code: str = "",
    ):
        self.client = client
        self.deck_name = deck_name
        self.hero_class = hero_class
        self.cards = list(cards)
        self.known_deck = [
            {"id": cid, "count": cnt} for cid, cnt in sorted(Counter(cards).items())
        ]
        self.deck_code = deck_code or find_deckstring_for_cards(hero_class, cards)
        self.tracker = self.new_game_tracker()
        self.stats = AdapterStats()

    def new_game_tracker(self) -> PublicMatchTracker:
        self.tracker = PublicMatchTracker(
            deck_name=self.deck_name,
            hero_class=self.hero_class,
            known_deck=self.known_deck,
            deck_code=self.deck_code,
        )
        return self.tracker

    def choose(
        self,
        view: dict[str, Any],
        *,
        public_next_fatigue: tuple[int | None, int | None] | None = None,
    ) -> tuple[int, str]:
        if public_next_fatigue is not None:
            self.tracker.observe_public_fatigue(*public_next_fatigue)
        self.tracker.observe_view(view)
        legal_actions = view["legal_actions"]
        if len(legal_actions) == 1:
            self.stats.auto_single_action += 1
            self.tracker.record_chosen_action(view, 0)
            return 0, "hp_only_legal"

        folded_hit = try_apply_folded_followup(view, self.tracker.folded_followup)
        if folded_hit is not None:
            self.stats.folded_followup_hits += 1
            self.tracker.folded_followup = folded_hit.folded_followup
            self.tracker.record_chosen_action(view, folded_hit.index)
            return folded_hit.index, folded_hit.reason

        req, id_to_ref = build_advisor_request(view, self.tracker, match_id=0)
        t0 = time.monotonic()
        try:
            resp = self.client.request(req)
        except Exception as exc:
            resp = {"ok": False, "error": repr(exc)}
        dt = time.monotonic() - t0

        self.stats.calls += 1
        self.stats.total_advisor_s += dt
        self.stats.step_times_s.append(dt)

        mapped = map_advisor_response(view, resp, id_to_ref)
        self.stats.warnings_count += len(mapped.warnings)
        self.tracker.folded_followup = mapped.folded_followup

        if mapped.mismatch_kind is None:
            self.stats.exact_matches += 1
        else:
            if mapped.mismatch_kind == "placement_relaxed":
                self.stats.placement_relaxed += 1
            elif mapped.mismatch_kind == "card_id_fallback":
                self.stats.card_id_fallbacks += 1
            elif mapped.mismatch_kind == "candidate_fallback":
                self.stats.candidate_fallbacks += 1
            elif mapped.mismatch_kind == "advisor_error":
                self.stats.advisor_errors += 1
                self.stats.hard_fallbacks += 1
            else:
                self.stats.hard_fallbacks += 1
            self.stats.mismatches.append(
                {
                    "turn": view["context"].get("turn"),
                    "phase": view["context"].get("phase"),
                    "kind": mapped.mismatch_kind,
                    "detail": mapped.detail,
                    "legal_count": len(legal_actions),
                    "warnings": mapped.warnings,
                }
            )

        self.tracker.record_chosen_action(view, mapped.index)
        return mapped.index, mapped.reason


def _trace_action(view: dict[str, Any], index: int) -> list[Any]:
    entities = {z["ref"]: z for z in view["context"]["entities"]}
    act = view["legal_actions"][index]

    def name(ref: str | None) -> str | None:
        return entities.get(ref, {}).get("id") if ref else None

    return [
        index,
        act["kind"],
        name(act.get("source")),
        name(act.get("target")),
        [name(z) for z in act.get("selected") or ()],
        act.get("placement"),
        act.get("branch"),
        act["key"],
    ]


def play_hearthpilot_vs_local_game(
    bridge: Any,
    hp_player: HearthPilotPlayer,
    hp_id: str,
    local_id: str,
    hp_seat: int,
    seed: int,
    match_mod: Any,
) -> dict[str, Any]:
    """Play one complete game under Bridge.dll with standard swiss trace format."""
    from ai_contract import EngineSession

    assert hp_seat in (0, 1)
    local_runner, local_deck_spec, local_known = match_mod.seated(local_id)
    local_tool = match_mod.adapter(match_mod.ROSTER[local_id])
    hp_deck_spec = {
        "name": hp_player.hero_class.lower(),
        "hero": match_mod.arena.HERO[hp_player.hero_class.lower()],
        "cards": hp_player.cards,
    }

    if hp_seat == 0:
        order = [hp_id, local_id]
        decks = [hp_deck_spec, local_deck_spec]
    else:
        order = [local_id, hp_id]
        decks = [local_deck_spec, hp_deck_spec]

    hp_player.new_game_tracker()
    game_stats_before = len(hp_player.stats.step_times_s)
    game_mismatches_before = len(hp_player.stats.mismatches)

    t0 = time.monotonic()
    raw = bridge.send({"command": "new", "seed": seed, "decks": decks})
    seats = {p["entity"]: i for i, p in enumerate(raw["players"])}
    openhash = match_mod.digest(
        [[c.get("id") for c in p["hand"]] for p in raw["players"]]
    )
    session = EngineSession(bridge)
    trace: list[list[Any]] = []
    first: int | None = None

    while not raw["over"]:
        assert (
            raw["ruleset"] == match_mod.RULE
            and not raw["faulted"]
            and len(trace) < 900
        )
        seat_idx = seats[raw["current"]]
        observed = session.observe(snapshot=raw)
        assert not observed["turn_layer"]["context_limitations"], observed["turn_layer"][
            "context_limitations"
        ]
        known = hp_player.known_deck if seat_idx == hp_seat else local_known
        v = match_mod.arena.project(observed["input"], known)
        c = v["context"]
        acts = v["legal_actions"]
        if first is None and c["phase"] != "mulligan":
            first = seats[raw["turnOwner"]]

        if seat_idx == hp_seat:
            chosen_idx, reason = hp_player.choose(
                v, public_next_fatigue=_extract_public_next_fatigue(raw)
            )
            base_idx = chosen_idx
        else:
            if len(acts) > 1:
                proposal = local_runner.choose(v)
            else:
                proposal = {
                    "action_index": 0,
                    "action": acts[0],
                    "ranking": [{"action_index": 0, "probability": 1.0}],
                    "deck_fingerprint": local_runner.deck.get("fingerprint", ""),
                }
            base_idx = int(proposal["action_index"])
            chosen_idx = base_idx
            reason = "bc"
            if local_tool:
                obs = {
                    "input": v,
                    "schema_version": 1,
                    "turn_layer": {"context_limitations": []},
                }
                kw: dict[str, Any] = {}
                local_adapter_kind = match_mod.ROSTER[local_id]["adapter"]
                if local_adapter_kind == "druid":
                    from druid_adapter import preview_for

                    kw = {"preview": preview_for(bridge, raw, known), "runner": local_runner}
                elif local_adapter_kind == "dh-search":
                    from dh_search_adapter import preview_for

                    kw = {"preview": preview_for(bridge, raw, known), "runner": local_runner}
                decision = local_tool.choose(obs, proposal, **kw)
                chosen_idx = int(decision["index"])
                reason = decision["reason"]

        assert 0 <= chosen_idx < len(acts) and v["legal_mask"][chosen_idx]
        entities = {z["ref"]: z for z in c["entities"]}
        sides = {p["side"]: p for p in c["players"]}

        def life(side: str) -> int:
            h = entities[sides[side]["hero"]]
            return int(h["health"]) + int(h.get("armor") or 0)

        trace.append(
            [
                c["turn"],
                seat_idx,
                c["phase"],
                _trace_action(v, chosen_idx),
                (_trace_action(v, base_idx) if base_idx != chosen_idx else None),
                reason,
                life("self"),
                life("opponent"),
                sides["self"]["mana"],
                len(acts),
                match_mod.digest(v)[:20],
            ]
        )
        raw = bridge.send(
            {"command": "act", "revision": raw["revision"], "index": chosen_idx}
        )
        if seat_idx != hp_seat and local_tool and hasattr(local_tool, "observe"):
            local_tool.observe(
                {"input": v, "schema_version": 1, "turn_layer": {"context_limitations": []}},
                chosen_idx,
            )

    end = [p["result"] for p in raw["players"]]
    assert first in (0, 1) and sum(match_mod.arena.POINTS[x] for x in end) == 1 and not raw["faulted"]
    winner = order[end.index("WON")] if "WON" in end else None
    game_times = hp_player.stats.step_times_s[game_stats_before:]
    game_mismatches = hp_player.stats.mismatches[game_mismatches_before:]
    return {
        "order": order,
        "seed": seed,
        "first": order[first],
        "winner": winner,
        "turn": raw["turn"],
        "steps": len(trace),
        "opening": openhash,
        "trace": trace,
        "seconds": round(time.monotonic() - t0, 3),
        "hearthpilot": {
            "seat": hp_seat,
            "deck_name": hp_player.deck_name,
            "deck_code": hp_player.deck_code,
            "calls": len(game_times),
            "advisor_seconds": round(sum(game_times), 3),
            "avg_call_ms": round(1000.0 * sum(game_times) / len(game_times), 1)
            if game_times
            else 0.0,
            "mismatches": game_mismatches,
        },
    }


def run_hearthpilot_duel(
    *,
    hp_deck_entry: dict[str, Any],
    opponent_id: str,
    games: int,
    seed: int,
    output_dir: Path,
    config: HearthPilotConfig,
    match_mod: Any,
    roster: dict[str, Any],
) -> dict[str, Any]:
    """Run paired seat-swapped games between HearthPilot and a local entrant."""
    import torch

    match_mod.init(roster)
    hp_id = f"hearthpilot:{config.ckpt.stem}"
    hp_client = HearthPilotBridgeClient(config)
    bridge = match_mod.engine()
    try:
        hp_player = HearthPilotPlayer(
            hp_client,
            deck_name=str(hp_deck_entry.get("name") or hp_deck_entry.get("id") or "Custom"),
            hero_class=str(hp_deck_entry["hero"]),
            cards=list(hp_deck_entry["cards"]),
        )
        scores: dict[str | None, int] = {hp_id: 0, opponent_id: 0, None: 0}
        records: list[dict[str, Any]] = []
        with torch.inference_mode():
            for n in range(games):
                hp_seat = n % 2
                game_seed = seed + (n // 2)
                game = play_hearthpilot_vs_local_game(
                    bridge=bridge,
                    hp_player=hp_player,
                    hp_id=hp_id,
                    local_id=opponent_id,
                    hp_seat=hp_seat,
                    seed=game_seed,
                    match_mod=match_mod,
                )
                scores[game["winner"]] = scores.get(game["winner"], 0) + 1
                match_mod.save(output_dir / f"{n:04}.json", game)
                records.append(
                    {
                        "game": n + 1,
                        "seed": game["seed"],
                        "order": game["order"],
                        "first": game["first"],
                        "winner": game["winner"],
                        "turn": game["turn"],
                        "steps": game["steps"],
                        "seconds": game["seconds"],
                        "hearthpilot": game["hearthpilot"],
                    }
                )
                print(
                    n + 1,
                    "seed",
                    game["seed"],
                    "first",
                    game["first"],
                    "winner",
                    game["winner"],
                    "steps",
                    game["steps"],
                    "sec",
                    game["seconds"],
                    "hp_calls",
                    game["hearthpilot"]["calls"],
                    "avg_ms",
                    game["hearthpilot"]["avg_call_ms"],
                    "mismatches",
                    len(game["hearthpilot"]["mismatches"]),
                    flush=True,
                )
        summary = {
            "hp_id": hp_id,
            "opponent": opponent_id,
            "hp_deck_hero": hp_deck_entry["hero"],
            "hp_deck_code": hp_player.deck_code,
            "device": config.effective_device(),
            "ready_info": hp_client.ready_info,
            "scores": {str(k): v for k, v in scores.items()},
            "games": records,
            "adapter_stats": hp_player.stats.to_dict(),
        }
        match_mod.save(output_dir / "summary.json", summary)
        return summary
    finally:
        bridge.close()
        hp_client.close()


def _resolve_ppo1216_spec(
    key: str,
    *,
    ppo_root: Path,
    record: dict[str, Any],
    protocol: dict[str, Any],
    league_mod: Any,
    raw_mode: bool = False,
    opponent_adapter: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Resolve a 03_models/ppo-1216 entrant key identically to ppo-1216/run.py."""
    rivals = {
        "dh": "dh-v6-refit-fixed",
        "dhDynamic": "dh-v6-refit-adaptive",
        "dhB": "old-dh-90b8bd5b6ab8",
        "blood": "old-blood-c21bc8aea3cb",
    }
    override = None if opponent_adapter in (None, "", "auto") else str(opponent_adapter)
    lib = ppo_root / "common"
    if key in rivals:
        spec = dict(protocol["rivals"][rivals[key]])
        if override is not None:
            spec["adapter"] = override
            if override == "druid":
                spec["id"] = "dr-druid-planner"
            return f"ppo1216:{key}:{override}", spec
        if raw_mode:
            spec["adapter"] = "bc"
        return f"ppo1216:{key}", spec
    alias_key = {"minionBC": "minion", "student": "warm"}.get(key, key)
    if alias_key not in record:
        raise ValueError(f"Unknown ppo-1216 key: {key} (valid: {sorted([*record, 'minionBC', 'student', *rivals])})")
    slug = record[alias_key]["slug"]
    info = dict(protocol["decks"][slug], id=slug)
    ckpt = (lib / info["weight"]) if key == "minionBC" else (ppo_root / "weights" / f"{key}.pt")
    cache = "checkpoint_" + league_mod.digest(ckpt)
    if cache not in league_mod.S["models"]:
        league_mod.S["models"][cache] = league_mod.deck_policy.PolicyRunner(ckpt)
    info.update(weight=cache)
    if override is not None:
        info["adapter"] = override
        if override == "druid":
            info["id"] = "dr-druid-planner"
        return f"ppo1216:{key}:{override}", info
    if not raw_mode:
        if key in ("minion", "minionBC", "spell"):
            info.update(adapter="search")
        elif key == "cthun":
            info.update(id="dr-druid-planner", adapter="druid")
    else:
        info["adapter"] = "bc"
    return f"ppo1216:{key}", info


def play_hearthpilot_vs_ppo1216_game(
    *,
    bridge: Any,
    hp_player: HearthPilotPlayer,
    hp_id: str,
    local_id: str,
    opp_spec: dict[str, Any],
    hp_seat: int,
    seed: int,
    ruleset: str,
    league_mod: Any,
) -> dict[str, Any]:
    """Play one full game under ppo-1216 Bridge.dll (hotfix or training rules)."""
    local_runner, local_deck_spec, local_known, local_kind, local_tool = league_mod.seat_policy(opp_spec)
    hp_deck_spec = {
        "name": hp_player.deck_name,
        "hero": league_mod.arena.HERO[hp_player.hero_class.lower()],
        "cards": list(hp_player.cards),
    }
    if hp_seat == 0:
        order = [hp_id, local_id]
        decks = [hp_deck_spec, local_deck_spec]
    else:
        order = [local_id, hp_id]
        decks = [local_deck_spec, hp_deck_spec]

    t0 = time.monotonic()
    hp_player.new_game_tracker()
    game_stats_before = len(hp_player.stats.step_times_s)
    game_mismatches_before = len(hp_player.stats.mismatches)
    raw = bridge.send({"command": "new", "seed": seed, "decks": decks})
    seats = {x["entity"]: i for i, x in enumerate(raw["players"])}
    session = league_mod.ai_contract.EngineSession(bridge)
    opening: dict[int, str] = {}
    first: int | None = None
    trace: list[Any] = []
    local_cuts: Counter[str] = Counter()

    while not raw["over"]:
        assert not raw["faulted"] and raw["ruleset"] == ruleset and len(trace) < 900, (
            f"engine fault or ruleset mismatch: faulted={raw.get('faulted')} ruleset={raw.get('ruleset')} expected={ruleset}"
        )
        seat_idx = seats[raw["current"]]
        known = hp_player.known_deck if seat_idx == hp_seat else local_known
        observed = session.observe(snapshot=raw)
        if observed["turn_layer"]["context_limitations"]:
            raise ValueError(observed["turn_layer"]["context_limitations"])
        v = league_mod.arena.project(observed["input"], known)
        c = v["context"]
        acts = v["legal_actions"]
        if c["phase"] == "mulligan":
            opening.setdefault(
                seat_idx,
                league_mod.arena.digest(
                    [e["id"] for e in c["entities"] if e["zone"] == "hand" and e["owner"] == "self"]
                ),
            )
        elif first is None:
            first = seats[raw["turnOwner"]]

        if seat_idx == hp_seat:
            chosen_idx, reason = hp_player.choose(
                v, public_next_fatigue=_extract_public_next_fatigue(raw)
            )
            base_idx = chosen_idx
        else:
            if len(acts) > 1:
                proposal = local_runner.choose(v)
            else:
                proposal = {
                    "action_index": 0,
                    "action": acts[0],
                    "ranking": [{"action_index": 0, "probability": 1.0}],
                    "deck_fingerprint": local_runner.deck.get("fingerprint", ""),
                }
            base_idx = int(proposal["action_index"])
            chosen_idx = base_idx
            reason = "model"
            if local_tool:
                obs = {"input": v, "schema_version": 1, "turn_layer": {"context_limitations": []}}
                preview_mod = (
                    league_mod.dh_search_adapter
                    if local_kind == "dh-search"
                    else league_mod.druid_adapter
                )
                orig = preview_mod.preview_for(bridge, raw, known)

                def preview(path: Any, _orig: Any = orig) -> Any:
                    status, child = _orig(path)
                    if status not in ("progress", "win", "tie", "self_loss"):
                        local_cuts[status] += 1
                    return status, child

                if hasattr(orig, "fatigue"):
                    preview.fatigue = orig.fatigue
                answer = local_tool.choose(obs, proposal, preview=preview, runner=local_runner)
                chosen_idx = int(answer["index"])
                reason = answer["reason"]

        assert 0 <= chosen_idx < len(acts) and v["legal_mask"][chosen_idx]
        entities = {z["ref"]: z for z in c["entities"]}
        sides = {p["side"]: p for p in c["players"]}

        def life(side: str) -> int:
            h = entities[sides[side]["hero"]]
            return int(h["health"]) + int(h.get("armor") or 0)

        trace.append(
            [
                c["turn"],
                seat_idx,
                c["phase"],
                _trace_action(v, chosen_idx),
                (_trace_action(v, base_idx) if base_idx != chosen_idx else None),
                reason,
                life("self"),
                life("opponent"),
                sides["self"]["mana"],
                len(acts),
                league_mod.arena.digest(v)[:20],
            ]
        )
        raw = bridge.send({"command": "act", "revision": raw["revision"], "index": chosen_idx})
        if seat_idx != hp_seat and local_tool and hasattr(local_tool, "observe"):
            local_tool.observe(
                {"input": v, "schema_version": 1, "turn_layer": {"context_limitations": []}},
                chosen_idx,
            )

    end = [p["result"] for p in raw["players"]]
    assert not raw["faulted"] and raw["ruleset"] == ruleset and first in (0, 1) and set(opening) == {0, 1}
    assert len(end) == 2 and sum(league_mod.arena.POINTS[x] for x in end) == 1
    winner = order[end.index("WON")] if "WON" in end else None
    game_times = hp_player.stats.step_times_s[game_stats_before:]
    game_mismatches = hp_player.stats.mismatches[game_mismatches_before:]
    return {
        "order": order,
        "seed": seed,
        "ruleset": ruleset,
        "first": order[first],
        "winner": winner,
        "turn": raw["turn"],
        "steps": len(trace),
        "opening": [opening[0], opening[1]],
        "trace": trace,
        "local_cuts": dict(local_cuts),
        "seconds": round(time.monotonic() - t0, 3),
        "hearthpilot": {
            "seat": hp_seat,
            "deck_name": hp_player.deck_name,
            "deck_code": hp_player.deck_code,
            "calls": len(game_times),
            "advisor_seconds": round(sum(game_times), 3),
            "avg_call_ms": round(1000.0 * sum(game_times) / len(game_times), 1)
            if game_times
            else 0.0,
            "mismatches": game_mismatches,
        },
    }


def run_ppo1216_hearthpilot_duel(
    *,
    hp_deck_key: str,
    opponent_key: str,
    games: int,
    seed: int,
    output_dir: Path,
    config: HearthPilotConfig,
    rules: str = "hotfix",
    raw_mode: bool = False,
    opponent_adapter: str | None = None,
) -> dict[str, Any]:
    """Run paired seat-swapped games between HearthPilot and a 03_models/ppo-1216 policy."""
    import torch

    ppo_root = ROOT / "03_models" / "ppo-1216"
    lib = ppo_root / "common"
    for p in (str(lib), str(ppo_root)):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)

    import league as league_mod

    exe = os.getenv("DOTNET_EXE") or shutil.which("dotnet") or "dotnet"
    scratch = output_dir / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    for k in ("TEMP", "TMP", "TMPDIR", "DOTNET_CLI_HOME"):
        os.environ[k] = str(scratch)

    record = json.loads((ppo_root / "registry.json").read_bytes())
    protocol = json.loads((ppo_root / "protocol.json").read_bytes())
    if rules == "hotfix":
        ruleset = protocol["ruleset"]
    elif rules == "training":
        sample_cfg = json.loads((ppo_root / "configs" / "cook.json").read_bytes())
        ruleset = sample_cfg["ruleset"]
    else:
        raise ValueError(f"Unsupported rules: {rules}")

    league_mod.init(exe, output_dir)
    league_mod.arena.ROOT = ppo_root / "engine" / rules

    local_id, opp_spec = _resolve_ppo1216_spec(
        opponent_key,
        ppo_root=ppo_root,
        record=record,
        protocol=protocol,
        league_mod=league_mod,
        raw_mode=raw_mode,
        opponent_adapter=opponent_adapter,
    )
    _, hp_deck_spec = _resolve_ppo1216_spec(
        hp_deck_key,
        ppo_root=ppo_root,
        record=record,
        protocol=protocol,
        league_mod=league_mod,
        raw_mode=True,
    )
    hp_id = f"hearthpilot:{config.ckpt.stem}"
    hp_client = HearthPilotBridgeClient(config)
    bridge = league_mod.arena.Bridge(exe, league_mod.S["log"])
    try:
        hp_player = HearthPilotPlayer(
            hp_client,
            deck_name=str(hp_deck_spec.get("name") or hp_deck_spec.get("id") or hp_deck_key),
            hero_class=str(hp_deck_spec["hero"]),
            cards=list(hp_deck_spec["cards"]),
        )
        scores: dict[str | None, int] = {hp_id: 0, local_id: 0, None: 0}
        records: list[dict[str, Any]] = []
        with torch.inference_mode():
            for n in range(games):
                hp_seat = n % 2
                game_seed = seed + (n // 2)
                game = play_hearthpilot_vs_ppo1216_game(
                    bridge=bridge,
                    hp_player=hp_player,
                    hp_id=hp_id,
                    local_id=local_id,
                    opp_spec=opp_spec,
                    hp_seat=hp_seat,
                    seed=game_seed,
                    ruleset=ruleset,
                    league_mod=league_mod,
                )
                scores[game["winner"]] = scores.get(game["winner"], 0) + 1
                (output_dir / f"{n:04}.json").write_text(
                    json.dumps(game, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8",
                )
                records.append(
                    {
                        "game": n + 1,
                        "seed": game["seed"],
                        "order": game["order"],
                        "first": game["first"],
                        "winner": game["winner"],
                        "turn": game["turn"],
                        "steps": game["steps"],
                        "seconds": game["seconds"],
                        "local_cuts": game["local_cuts"],
                        "hearthpilot": game["hearthpilot"],
                    }
                )
                print(
                    n + 1,
                    "seed",
                    game["seed"],
                    "first",
                    game["first"],
                    "winner",
                    game["winner"],
                    "steps",
                    game["steps"],
                    "sec",
                    game["seconds"],
                    "hp_calls",
                    game["hearthpilot"]["calls"],
                    "avg_ms",
                    game["hearthpilot"]["avg_call_ms"],
                    "mismatches",
                    len(game["hearthpilot"]["mismatches"]),
                    flush=True,
                )
        summary = {
            "suite": "ppo1216",
            "rules": rules,
            "ruleset": ruleset,
            "raw_mode": raw_mode,
            "hp_id": hp_id,
            "opponent": local_id,
            "opponent_adapter": opp_spec.get("adapter", "bc"),
            "hp_deck_key": hp_deck_key,
            "hp_deck_hero": hp_deck_spec["hero"],
            "hp_deck_code": hp_player.deck_code,
            "device": config.effective_device(),
            "ready_info": hp_client.ready_info,
            "scores": {str(k): v for k, v in scores.items()},
            "games": records,
            "adapter_stats": hp_player.stats.to_dict(),
        }
        (output_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return summary
    finally:
        bridge.close()
        league_mod.stop()
        hp_client.close()
