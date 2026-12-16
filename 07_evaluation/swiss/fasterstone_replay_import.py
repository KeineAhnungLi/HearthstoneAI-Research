#!/usr/bin/env python3
"""Import real anonymized replays from `02_replays` into FasterStone (`Experiment.dll`),
verify step-by-step legality and forward `Apply`, audit engine deviation / bug rates,
and export `games.jsonl` directly consumable by HearthPilot `train_autostone.py`
(`bc` and `value-ft`).

All replay inference inputs strictly follow actor-visible-only rules:
- Opponent hidden hand, hidden secrets, unrevealed deck cards, future RNG, and the
  human label are never passed into `AdvisorRequest`.
- Replays are assigned deterministic `Seed` values hashed from their match group ID
  so duplicate downloads / alternate perspectives stay in the same split:
    - validation (`val`): `Seed % 20 == 0` (val in both `bc` and `value-ft`)
    - training (`train`): `Seed % 10 != 0` (train in both `bc` and `value-ft`)
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SWISS_DIR = Path(__file__).resolve().parent
REPLAY_CODE_DIR = ROOT / "02_replays" / "code"
MODEL_CODE_DIR = ROOT / "03_models" / "code"

for _p in (str(SWISS_DIR), str(REPLAY_CODE_DIR), str(MODEL_CODE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from hearthpilot_adapter import (  # noqa: E402
    PublicMatchTracker,
    build_advisor_request,
    infer_class_from_hero_card,
    normalize_card_id,
    normalize_hero_power_id,
)

DEFAULT_EXPERIMENT_DLL = Path("/tmp/HearthPilot/exp/bin/Release/net10.0/Experiment.dll")
DEFAULT_DECKS_JSON = Path("/tmp/HearthPilot/exp/standard-decks-v3722.json")
DEFAULT_DEMO_XML = ROOT / "02_replays" / "samples" / "real-match.xml"
DEFAULT_MANIFEST = ROOT / "02_replays" / "manifests" / "observed-corpus.json"

_TRAIN_SEED_OFFSETS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19)

# Upstream `02_replays` issue codes that reflect replay XML/anonymization limitations
# rather than FasterStone engine discrepancies.
UPSTREAM_REPLAY_LIMIT_ISSUES = frozenset({
    "target_legality_metadata_missing",
    "suboptions_need_alignment",
    "no_observed_choice",
    "options_replaced_without_unambiguous_action",
    "actual_action_not_unique",
    "explicit_client_option_not_unique",
    "choice_subset_cap",
    "reset_before_observed_action",
    "reset_before_observed_choice",
    "rewind_replay_without_separate_client_input",
    "autonomous_controller_not_human",
    "mulligan_zone_return_mismatch",
})

# Match kinds considered legally accepted by FasterStone (raw legal).
LEGAL_MATCH_KINDS = frozenset({
    "exact_match",
    "placement_relaxed",
    "card_id_fallback",
    "filtered_out_but_raw_legal",
    "filtered_out_placement_relaxed",
    "filtered_out_card_id_fallback",
})

# Match kinds accepted inside FasterStone's post-filter policy action set.
FILTERED_MATCH_KINDS = frozenset({
    "exact_match",
    "placement_relaxed",
    "card_id_fallback",
})


def resolve_dotnet_binary(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    for candidate in (
        shutil.which("dotnet"),
        os.path.expanduser("~/.dotnet/dotnet"),
        "/home/ubuntu/.dotnet/dotnet",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    raise FileNotFoundError("Could not locate `dotnet` binary; pass --dotnet explicitly.")


def compute_match_group_seed(
    match_group_id: str,
    *,
    holdout_mod: int = 10,
) -> tuple[int, str]:
    """Deterministically map a match group ID to `(Seed, split)` without leakage.

    Validation seeds satisfy `Seed % 20 == 0` (recognized as val by both
    `train_autostone.py bc` which checks `Seed % 20 == 0` and `value-ft` which
    checks `Seed % 10 == 0`). Training seeds satisfy `Seed % 10 != 0`.
    """
    digest = hashlib.blake2b(match_group_id.encode("utf-8"), digest_size=8).digest()
    raw = int.from_bytes(digest, "big")
    slot = raw % max(1, holdout_mod)
    base = (raw // max(1, holdout_mod)) % 10_000_000 + 1
    if slot == 0:
        return base * 20, "val"
    offset = _TRAIN_SEED_OFFSETS[raw % len(_TRAIN_SEED_OFFSETS)]
    return base * 20 + offset, "train"


def extract_game_outcome(artifact: dict[str, Any]) -> tuple[int, int, dict[int, int]]:
    """Return `(winner_seat, observer_seat, entity_to_player_id)` from an SSR artifact.

    `winner_seat` is `1`, `2`, `0` (tie), or `-1` (incomplete / unknown).
    Uses Hearthstone GameTag.PLAYSTATE (17): 4 = WON, 5 = LOST, 6 = TIED.
    """
    entity_to_pid: dict[int, int] = {}
    events = artifact.get("events") or []
    for ev in events:
        if ev.get("op") == "create_game":
            for player in ev.get("players") or []:
                ent = player.get("entity")
                pid = player.get("playerId")
                if isinstance(ent, int) and isinstance(pid, int):
                    entity_to_pid[ent] = pid
            break
    if not entity_to_pid:
        entity_to_pid = {2: 1, 3: 2}

    playstates: dict[int, int] = {}
    for ev in events:
        if ev.get("op") == "tag_change" and ev.get("tag") == 17:
            ent = ev.get("entity")
            val = ev.get("value")
            if ent in entity_to_pid and val in (4, 5, 6):
                playstates[entity_to_pid[ent]] = val

    winner_seat = -1
    won_seats = [pid for pid, st in playstates.items() if st == 4]
    lost_seats = [pid for pid, st in playstates.items() if st == 5]
    tied_seats = [pid for pid, st in playstates.items() if st == 6]
    if len(won_seats) == 1:
        winner_seat = won_seats[0]
    elif len(tied_seats) >= 1 and not won_seats:
        winner_seat = 0
    elif len(lost_seats) == 1 and not won_seats:
        winner_seat = 3 - lost_seats[0]
    elif len(lost_seats) == 2:
        winner_seat = 0

    src = artifact.get("source") or {}
    observer_seat = src.get("decisionPlayerId")
    if observer_seat not in (1, 2):
        observer_seat = 0
    return winner_seat, int(observer_seat), entity_to_pid


def extract_known_deck(artifact: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract observer's own `recordedDeck` into `PublicMatchTracker` format."""
    raw = artifact.get("recordedDeck")
    if not isinstance(raw, list):
        return []
    deck: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        cid = entry.get("cardId") or entry.get("id")
        if not cid:
            continue
        raw_count = entry.get("count")
        count = 1 if raw_count is None else int(raw_count)
        if count > 0:
            deck.append({"id": normalize_card_id(str(cid)), "count": count})
    return deck


def load_ssr_from_xml(
    xml_path: Path,
    *,
    provider: str = "hsreplay",
) -> tuple[dict[str, Any], str]:
    """Normalize a raw HSReplay/Firestone XML replay into an in-memory SSR artifact."""
    from public_replay_import import convert  # type: ignore[import-not-found]
    from support_directory import SupportDirectory  # type: ignore[import-not-found]

    catalog = ROOT / "01_engine" / "data" / "catalog.sqlite"
    support = SupportDirectory(catalog=catalog)
    alias = xml_path.stem[:32] or "local-01"
    with tempfile.TemporaryDirectory(prefix="hs_ssr_") as td:
        artifact = convert(xml_path, provider, alias, support=support, artifact_root=Path(td))
        replay_id = str(artifact.get("replayId") or alias)
        return artifact, replay_id


def extract_replay_decisions(
    artifact: dict[str, Any],
    replay_id: str,
) -> list[dict[str, Any]]:
    """Run `02_replays/code/replay_training.py` decision extraction purely in memory.

    Reuses `Observation`, `project`, `choice_candidates`, `normalize_chosen`, and
    `verify_replacements` without modifying frozen `02_replays` files or writing
    checkpoint files to disk.
    """
    import replay_training as rt  # type: ignore[import-not-found]

    obs = rt.Observation(artifact)
    events = artifact["events"]
    nodes: list[dict[str, Any]] = []
    pending: dict[str, Any] | None = None
    choices: dict[tuple[int, int], dict[str, Any]] = {}

    def begin(actions, pid, kind, evidence, offers=(), issues=()):
        did = f"{replay_id}:{obs.index}:{kind}"
        owner = obs.players.get(pid)
        if owner is None:
            raise ValueError(f"Decision {did} has no owner player {pid}")
        history = [dict(h, side="self" if h["player"] == pid else "opponent") for h in obs.history]
        inp, missing, refs = rt.project(obs.view(), owner, actions, offers, history)
        issue_list = list(issues)
        if obs.tag(owner, 1335):
            issue_list.append("autonomous_controller_not_human")
        issue_list.extend(f"unmapped_history_event:{k}" for k in sorted(obs.unmapped_events))
        node = {
            "id": did,
            "event": obs.index,
            "epoch": obs.epoch,
            "turn": obs.tag(obs.game, 20),
            "player": pid,
            "kind": kind,
            "evidence": evidence,
            "candidates": actions,
            "input": inp,
            "issues": sorted(set([*issue_list, *missing])),
            "selected_index": None,
            "status": "unmatched",
            "refs": refs,
        }
        nodes.append(node)
        return node

    def finish(node, indices, label_event, reason="actual_action_not_unique"):
        if node["status"] != "unmatched":
            return
        if len(indices) == 1:
            node["selected_index"] = indices[0]
            node["label_event"] = label_event
            node["status"] = "aligned" if not node["issues"] else "limited"
        else:
            node["status"] = "rejected"
            if reason not in node["issues"]:
                node["issues"].append(reason)

    def play_position(start: int, source: int) -> int | None:
        depth = 0
        for r in events[start:]:
            if r["op"] == "block_start":
                depth += 1
            if r["op"] == "block_end":
                depth -= 1
                if depth == 0:
                    break
            if r["op"] == "tag_change" and r["entity"] == source and r["tag"] == 263 and r["value"] > 0:
                return r["value"] - 1
        return None

    for row in events:
        op = row["op"]
        if op == "send_option" and pending is not None:
            matches = [
                i
                for i, a in enumerate(pending["candidates"])
                if a.get("nativeOption") == row["option"]
                and (a.get("target") or 0) == row.get("target", 0)
                and (a.get("branch") if a.get("branch") is not None else -1) == row.get("subOption", -1)
                and (a.get("placement") is None or a["placement"] == row.get("position", 0) - 1)
            ]
            finish(pending, matches, row["index"], "explicit_client_option_not_unique")
            pending["evidence"]["label_method"] = "explicit_client_send_option"
            pending = None

        if op == "reset_game":
            if pending is not None:
                finish(pending, [], row["index"], "reset_before_observed_action")
            for node in choices.values():
                if node["status"] == "unmatched":
                    finish(node, [], row["index"], "reset_before_observed_choice")
            pending = None
            choices.clear()

        if op == "block_start" and obs.depth == 0 and row["blockType"] in (1, 7, 13):
            if pending is not None:
                if row["blockType"] == 7 and obs.pending_clock_retry == row["source"]:
                    pending["issues"].append("rewind_replay_without_separate_client_input")
                pos = play_position(row["index"], row["source"])
                matches = [
                    i
                    for i, a in enumerate(pending["candidates"])
                    if a.get("source") == row["source"]
                    and (a.get("target") or 0) == (row.get("target") or 0)
                    and a["kind"] != "end_turn"
                    and (a.get("placement") is None or a["placement"] == pos)
                    and (a.get("branch") is None or a["branch"] == row.get("subOption"))
                    and (row["blockType"] != 1 or a["kind"] == "attack")
                    and (row["blockType"] != 13 or a["kind"] in ("trade", "prepare"))
                    and (row["blockType"] != 7 or a["kind"] not in ("trade", "prepare", "attack"))
                ]
                finish(pending, matches, row["index"])
                pending = None

            src = row["source"]
            card = obs.entities.get(src, {}).get("cardId", "")
            public_card = (
                card
                if obs.tag(src, rt.ZONE) == 1
                or (not obs.tag(src, 219) and not obs.entities.get(src, {}).get("hidden", True))
                else None
            )
            obs.history.append({
                "kind": "attack" if row["blockType"] == 1 else "play",
                "card": public_card,
                "turn": obs.tag(obs.game, 20),
                "player": obs.tag(src, rt.CONTROLLER),
            })

        if (
            pending is not None
            and op == "tag_change"
            and row["entity"] == obs.game
            and row["tag"] == 19
            and row["value"] == 12
        ):
            finish(
                pending,
                [i for i, a in enumerate(pending["candidates"]) if a["kind"] == "end_turn"],
                row["index"],
            )
            pending["evidence"]["label_method"] = "observed_end_step_not_explicit_client_click"
            pending = None

        obs.apply(row)

        if op == "all_options":
            if pending is not None:
                finish(pending, [], row["index"], "options_replaced_without_unambiguous_action")
            actions, issues = obs.native_options(row["control"])
            recorder = artifact["source"].get("decisionPlayerId")
            if recorder is not None and obs.current() != recorder:
                pending = None
                continue
            pending = begin(
                actions,
                obs.current(),
                "normal",
                {"kind": "server_all_options", "options_id": row["control"]["optionsId"]},
                issues=issues,
            )

        elif op == "entity_choices":
            c = row["control"]
            ids = [i for i in c["entities"] if i not in c.get("unchoosable", [])]
            recorder = artifact["source"].get("decisionPlayerId")
            if recorder is not None and c["playerId"] != recorder:
                continue
            lo, hi = c.get("countMin") or 0, c.get("countMax") or 0
            problems = list(c.get("issues", []))
            extra = dict(c.get("verifiedChoiceEvidence", {}))
            if c["choiceType"] == 1:
                try:
                    ids, actions, extra = rt.choice_candidates(c, obs)
                except ValueError as exc:
                    actions = []
                    problems.append(str(exc))
            elif len(ids) > 10:
                problems.append("choice_subset_cap")
                actions = []
            else:
                subsets = [
                    list(x)
                    for n in range(lo, min(hi, len(ids)) + 1)
                    for x in itertools.combinations(ids, n)
                ]
                actions = [{"kind": "choose", "selected": subset, "nativeSelected": subset} for subset in subsets]
            choices[c["playerId"], c["choiceId"]] = begin(
                actions,
                c["playerId"],
                "choice",
                {
                    "kind": "entity_choices",
                    "choice_id": c["choiceId"],
                    "choice_type": c["choiceType"],
                    "source": c.get("source"),
                    **extra,
                },
                [obs.card(i) for i in ids if i in obs.entities],
                problems,
            )

        elif op == "entities_chosen":
            c = row["control"]
            node = choices.pop((c["playerId"], c["choiceId"]), None)
            if node is not None:
                chosen = set(c["entities"])
                if c["choiceType"] == 1 and node["candidates"]:
                    try:
                        chosen = rt.normalize_chosen(chosen, node["evidence"])
                    except ValueError as exc:
                        node["issues"].append(str(exc))
                    replaced = set(node["evidence"]["eligible_entities"]) - chosen
                    proof = rt.verify_replacements(
                        events,
                        row["index"],
                        obs.players[node["player"]],
                        set(node["evidence"]["eligible_entities"]),
                        replaced,
                    )
                    node["evidence"].update(proof)
                    if not proof["zone_returns_verified"]:
                        node["issues"].append("mulligan_zone_return_mismatch")
                finish(
                    node,
                    [
                        i
                        for i, a in enumerate(node["candidates"])
                        if set(a.get("nativeSelected", a["selected"])) == chosen
                    ],
                    row["index"],
                )

    for node in nodes:
        if node["status"] == "unmatched":
            finish(node, [], obs.index, "no_observed_choice")
    return nodes


def build_human_action_dto(
    view: dict[str, Any],
    chosen: dict[str, Any],
    id_to_ref: dict[int, str],
) -> dict[str, Any]:
    """Translate an `ai_contract` observed action into `ReplayHumanActionDto`."""
    ref_to_eid = {ref: eid for eid, ref in id_to_ref.items()}
    ctx = view["context"]
    entities = {e["ref"]: e for e in ctx["entities"]}
    own_side = next(p for p in ctx["players"] if p["side"] == "self")
    opp_side = next(p for p in ctx["players"] if p["side"] == "opponent")
    own_hero_ref = own_side.get("hero")
    opp_hero_ref = opp_side.get("hero")

    kind = str(chosen.get("kind") or "")
    src_ref = chosen.get("source")
    tgt_ref = chosen.get("target")

    if kind == "play":
        atype = "PLAY_CARD"
    elif kind == "attack":
        atype = "HERO_ATTACK" if src_ref == own_hero_ref else "MINION_ATTACK"
    elif kind == "hero_power":
        atype = "HERO_POWER"
    elif kind == "end_turn":
        atype = "END_TURN"
    elif kind == "trade":
        atype = "TRADE_CARD"
    elif kind == "prepare":
        atype = "PREPARE_CARD"
    elif kind == "activate":
        src_ent = entities.get(src_ref, {}) if src_ref else {}
        src_type = str(src_ent.get("cardType") or src_ent.get("type") or "").upper()
        atype = "ACTIVATE_LOCATION" if src_type == "LOCATION" else "ACTIVATE_OLD_GOD"
    elif kind == "choose":
        atype = "CHOOSE"
    else:
        atype = kind.upper()

    def label_for(ref: str | None, *, is_hero_power: bool = False) -> str:
        if not ref:
            return ""
        if ref == own_hero_ref:
            return "__OWN_HERO__"
        if ref == opp_hero_ref:
            return "__ENEMY_HERO__"
        cid = entities.get(ref, {}).get("id")
        if is_hero_power:
            return normalize_hero_power_id(cid)
        return normalize_card_id(cid)

    placement = chosen.get("placement")
    branch = chosen.get("branch")
    choose_one = 0
    if isinstance(branch, int):
        choose_one = branch + 1
    elif branch is not None:
        # Map non-integer branch label to its 1-based ordinal among sibling legal actions
        ordered: list[Any] = []
        for act in view.get("legal_actions") or []:
            if act.get("kind") == kind and act.get("source") == src_ref:
                b = act.get("branch")
                if b not in ordered:
                    ordered.append(b)
        if branch in ordered:
            choose_one = ordered.index(branch) + 1

    choice_card_id = ""
    choice_entity_id = 0
    selected = chosen.get("selected") or []
    if kind == "choose" and len(selected) == 1:
        choice_ref = selected[0]
        choice_card_id = label_for(choice_ref)
        choice_entity_id = ref_to_eid.get(choice_ref, 0)

    return {
        "Type": atype,
        "Source": label_for(src_ref, is_hero_power=(kind == "hero_power")),
        "Target": label_for(tgt_ref),
        "SourceEntityId": ref_to_eid.get(src_ref, 0) if src_ref else 0,
        "TargetEntityId": ref_to_eid.get(tgt_ref, 0) if tgt_ref else 0,
        "Position": -1 if placement is None else int(placement),
        "ChooseOne": choose_one,
        "ChoiceCardId": choice_card_id,
        "ChoiceEntityId": choice_entity_id,
    }


class ReplayExportClient:
    """Persistent JSON-line client for `Experiment.dll autostone-replay-export`."""

    def __init__(
        self,
        *,
        experiment_dll: Path = DEFAULT_EXPERIMENT_DLL,
        decks_path: Path = DEFAULT_DECKS_JSON,
        dotnet_bin: str | None = None,
    ) -> None:
        self.experiment_dll = Path(experiment_dll)
        self.decks_path = Path(decks_path)
        self.dotnet_bin = resolve_dotnet_binary(dotnet_bin)
        self._proc: subprocess.Popen[str] | None = None
        self.ready_info: dict[str, Any] = {}

    def __enter__(self) -> ReplayExportClient:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def start(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        if not self.experiment_dll.is_file():
            raise FileNotFoundError(f"Experiment.dll not found: {self.experiment_dll}")
        if not self.decks_path.is_file():
            raise FileNotFoundError(f"Decks JSON not found: {self.decks_path}")
        cmd = [
            self.dotnet_bin,
            str(self.experiment_dll),
            "autostone-replay-export",
            f"decks={self.decks_path}",
        ]
        env = dict(os.environ)
        env.setdefault("DOTNET_ROOT", str(Path(self.dotnet_bin).parent))
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
        )
        assert self._proc.stdout is not None
        line = self._proc.stdout.readline()
        if not line:
            stderr = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"autostone-replay-export exited during startup: {stderr}")
        self.ready_info = json.loads(line)
        if self.ready_info.get("status") != "ready":
            raise RuntimeError(f"Unexpected startup banner: {self.ready_info}")

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self._proc is None or self._proc.poll() is not None:
            self.start()
        assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            stderr = self._proc.stderr.read() if self._proc.stderr else ""
            self.close()
            return {"ok": False, "errorType": "ProcessCrash", "error": stderr.strip() or "EOF from Experiment.dll"}
        return json.loads(line)

    def ping(self) -> bool:
        resp = self.request({"Command": "ping"})
        return bool(resp.get("ok"))

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
            self._proc.wait(timeout=5)
        except Exception:
            self._proc.kill()
            self._proc.wait(timeout=2)
        finally:
            for stream in (self._proc.stdout, self._proc.stderr):
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self._proc = None


def _retag_seat(record: dict[str, Any], seat: int, event_cursor: int = 0) -> dict[str, Any]:
    out = dict(record)
    out["Seat"] = seat
    out["EventCursor"] = event_cursor
    return out


def _synthesize_eot_from_step(step: dict[str, Any]) -> dict[str, Any]:
    return {
        "Seat": step["Seat"],
        "Turn": step["Turn"],
        "EventCursor": step["EventCursor"],
        "State": step["State"],
        "OwnHp": step["OwnHp"],
        "OppHp": step["OppHp"],
    }


def process_replay(
    artifact: dict[str, Any],
    replay_id: str,
    client: ReplayExportClient,
    *,
    include_limited_normal: bool = True,
    export_limited_normal: bool = False,
    verify_apply: bool = True,
    match_group_id: str | None = None,
    max_failure_examples: int = 8,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Validate one replay step-by-step against FasterStone and optionally build an `AutoGame`."""
    t0 = time.perf_counter()
    winner_seat, observer_seat, _ = extract_game_outcome(artifact)
    known_deck = extract_known_deck(artifact)
    src = artifact.get("source") or {}
    provider = str(src.get("provider") or "unknown")
    client_version = str(src.get("clientVersion") or "")
    mgid = match_group_id or str(src.get("matchGroupId") or replay_id)
    seed, split = compute_match_group_seed(mgid)

    nodes = extract_replay_decisions(artifact, replay_id)

    # Infer observer hero class and opponent hero class from first decision view
    own_class = "WARRIOR"
    opp_class = "WARRIOR"
    for node in nodes:
        ctx = node["input"]["context"]
        ents = {e["ref"]: e for e in ctx["entities"]}
        own_side = next((p for p in ctx["players"] if p["side"] == "self"), None)
        opp_side = next((p for p in ctx["players"] if p["side"] == "opponent"), None)
        if own_side:
            own_class = infer_class_from_hero_card(ents.get(own_side.get("hero"), {}).get("id"), own_class)
        if opp_side:
            opp_class = infer_class_from_hero_card(ents.get(opp_side.get("hero"), {}).get("id"), opp_class)
        if observer_seat not in (1, 2) and node.get("player") in (1, 2):
            observer_seat = int(node["player"])
        break
    if observer_seat not in (1, 2):
        observer_seat = 1

    tracker = PublicMatchTracker(f"replay-{own_class.lower()}", own_class, known_deck)

    upstream_status_counts: Counter[str] = Counter()
    upstream_issue_counts: Counter[str] = Counter()
    tier_stats: dict[str, dict[str, Any]] = {
        "aligned_normal": {
            "total": 0,
            "match_kinds": Counter(),
            "reject_reasons": Counter(),
            "apply_tested": 0,
            "apply_ok": 0,
            "apply_errors": Counter(),
            "bridge_errors": 0,
        },
        "limited_normal": {
            "total": 0,
            "match_kinds": Counter(),
            "reject_reasons": Counter(),
            "apply_tested": 0,
            "apply_ok": 0,
            "apply_errors": Counter(),
            "bridge_errors": 0,
        },
        "choice_and_mulligan": {
            "total": 0,
            "match_kinds": Counter(),
        },
    }
    unimplemented_cards: Counter[str] = Counter()
    warning_counts: Counter[str] = Counter()
    failure_examples: list[dict[str, Any]] = []

    exported_steps: list[dict[str, Any]] = []
    exported_eots: list[dict[str, Any]] = []
    max_turn = 1

    # Identify index of last exportable normal decision so we guarantee an Eot snapshot
    exportable_indices = [
        idx
        for idx, n in enumerate(nodes)
        if n["kind"] == "normal"
        and n["selected_index"] is not None
        and (n["status"] == "aligned" or (export_limited_normal and n["status"] == "limited"))
    ]
    last_exportable_idx = exportable_indices[-1] if exportable_indices else -1

    for idx, node in enumerate(nodes):
        status = node["status"]
        kind = node["kind"]
        upstream_status_counts[f"{kind}:{status}"] += 1
        for iss in node.get("issues") or []:
            upstream_issue_counts[iss] += 1

        view = node["input"]
        sel_idx = node.get("selected_index")
        turn = max(1, int(node.get("turn") or 1))
        max_turn = max(max_turn, turn)

        try:
            tracker.observe_view(view)
        except Exception as exc:
            if len(failure_examples) < max_failure_examples:
                failure_examples.append({
                    "replay_id": replay_id,
                    "decision_id": node["id"],
                    "turn": turn,
                    "stage": "observe_view",
                    "error": f"{type(exc).__name__}: {exc}",
                })
            continue

        if kind == "choice":
            tier_stats["choice_and_mulligan"]["total"] += 1
            try:
                req, _ = build_advisor_request(view, tracker)
                resp = client.request({"Command": "step", "Request": req, "TestApply": False})
                mk = str(resp.get("matchKind") or ("bridge_error" if not resp.get("ok") else "unknown"))
                tier_stats["choice_and_mulligan"]["match_kinds"][mk] += 1
                for cid in resp.get("unimplementedCards") or []:
                    unimplemented_cards[cid] += 1
            except Exception:
                tier_stats["choice_and_mulligan"]["match_kinds"]["adapter_error"] += 1
            if sel_idx is not None:
                try:
                    tracker.record_chosen_action(view, sel_idx)
                except Exception:
                    pass
            continue

        # Normal decision
        if sel_idx is None:
            continue
        if status == "limited" and not include_limited_normal:
            try:
                tracker.record_chosen_action(view, sel_idx)
            except Exception:
                pass
            continue

        tier_key = "aligned_normal" if status == "aligned" else "limited_normal"
        stats = tier_stats[tier_key]
        stats["total"] += 1
        chosen = view["legal_actions"][sel_idx]

        try:
            req, id_to_ref = build_advisor_request(view, tracker)
            human_dto = build_human_action_dto(view, chosen, id_to_ref)
        except Exception as exc:
            stats["bridge_errors"] += 1
            if len(failure_examples) < max_failure_examples:
                failure_examples.append({
                    "replay_id": replay_id,
                    "decision_id": node["id"],
                    "turn": turn,
                    "tier": tier_key,
                    "stage": "build_advisor_request",
                    "error": f"{type(exc).__name__}: {exc}",
                })
            try:
                tracker.record_chosen_action(view, sel_idx)
            except Exception:
                pass
            continue

        want_export = status == "aligned" or (export_limited_normal and status == "limited")
        capture_eot = want_export and (chosen.get("kind") == "end_turn" or idx == last_exportable_idx)

        resp = client.request({
            "Command": "step",
            "Request": req,
            "HumanAction": human_dto,
            "TestApply": verify_apply,
            "CaptureEot": capture_eot,
        })

        if not resp.get("ok"):
            stats["bridge_errors"] += 1
            if len(failure_examples) < max_failure_examples:
                failure_examples.append({
                    "replay_id": replay_id,
                    "decision_id": node["id"],
                    "turn": turn,
                    "tier": tier_key,
                    "stage": "experiment_dll",
                    "human": human_dto,
                    "error": f"{resp.get('errorType')}: {resp.get('error')}",
                })
            tracker.record_chosen_action(view, sel_idx)
            continue

        for cid in resp.get("unimplementedCards") or []:
            unimplemented_cards[cid] += 1
        for w in resp.get("warnings") or []:
            warning_counts[w] += 1

        match_kind = str(resp.get("matchKind") or "unknown")
        stats["match_kinds"][match_kind] += 1

        if match_kind == "illegal_in_fasterstone":
            reason = str(resp.get("rejectReason") or "unknown")
            stats["reject_reasons"][reason] += 1
            if len(failure_examples) < max_failure_examples:
                failure_examples.append({
                    "replay_id": replay_id,
                    "decision_id": node["id"],
                    "provider": provider,
                    "own_class": own_class,
                    "opp_class": opp_class,
                    "turn": turn,
                    "tier": tier_key,
                    "stage": "legality_mismatch",
                    "reason": reason,
                    "detail": resp.get("rejectDetail"),
                    "human": human_dto,
                    "raw_legal": resp.get("rawLegalCount"),
                    "filtered_legal": resp.get("filteredLegalCount"),
                    "unimplemented": resp.get("unimplementedCards") or [],
                    "upstream_issues": node.get("issues") or [],
                })
        else:
            apply_ok = resp.get("applyOk")
            if apply_ok is not None:
                stats["apply_tested"] += 1
                if apply_ok:
                    stats["apply_ok"] += 1
                else:
                    err_str = str(resp.get("applyError") or "unknown_apply_error")
                    err_key = err_str.split(":", 1)[0].strip()
                    stats["apply_errors"][err_key] += 1
                    if len(failure_examples) < max_failure_examples:
                        failure_examples.append({
                            "replay_id": replay_id,
                            "decision_id": node["id"],
                            "provider": provider,
                            "own_class": own_class,
                            "turn": turn,
                            "tier": tier_key,
                            "stage": "apply_error",
                            "human": human_dto,
                            "match_kind": match_kind,
                            "error": err_str,
                        })

            if want_export and resp.get("step"):
                step = _retag_seat(resp["step"], observer_seat, 0)
                exported_steps.append(step)
                if resp.get("eot"):
                    eot = _retag_seat(resp["eot"], observer_seat, 0)
                    exported_eots.append(eot)

        try:
            tracker.record_chosen_action(view, sel_idx)
        except Exception:
            pass

    if exported_steps and not exported_eots:
        exported_eots.append(_synthesize_eot_from_step(exported_steps[-1]))

    exported_turn0: list[dict[str, Any]] = []
    if exported_steps:
        opening_step = next((s for s in exported_steps if int(s.get("Turn") or 0) <= 2), exported_steps[0])
        exported_turn0.append(_synthesize_eot_from_step(opening_step))

    auto_game: dict[str, Any] | None = None
    if winner_seat in (0, 1, 2) and exported_steps and exported_eots:
        auto_game = {
            "Seed": seed,
            "Seat": observer_seat,
            "Primary": f"replay-{own_class.lower()}",
            "Opponent": f"replay-{opp_class.lower()}",
            "Winner": winner_seat,
            "Turns": max_turn,
            "Turn0Samples": exported_turn0,
            "EotSamples": exported_eots,
            "Steps": exported_steps,
            "EventsSeat1": [],
            "EventsSeat2": [],
        }

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    def _serialize_tier(t: dict[str, Any]) -> dict[str, Any]:
        return {k: dict(v) if isinstance(v, Counter) else v for k, v in t.items()}

    report = {
        "replay_id": replay_id,
        "match_group_id": mgid,
        "seed": seed,
        "split": split,
        "provider": provider,
        "client_version": client_version,
        "own_class": own_class,
        "opp_class": opp_class,
        "observer_seat": observer_seat,
        "winner_seat": winner_seat,
        "has_recorded_deck": bool(known_deck),
        "total_decisions": len(nodes),
        "upstream_status_counts": dict(upstream_status_counts),
        "upstream_issue_counts": dict(upstream_issue_counts),
        "tiers": {k: _serialize_tier(v) for k, v in tier_stats.items()},
        "exported_game": auto_game is not None,
        "exported_steps": len(exported_steps),
        "exported_eots": len(exported_eots),
        "unimplemented_cards": dict(unimplemented_cards),
        "warning_count": sum(warning_counts.values()),
        "elapsed_ms": elapsed_ms,
        "failure_examples": failure_examples,
    }
    return auto_game, report


def aggregate_audit_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-replay validation reports into corpus-level FasterStone bug-rate stats."""
    total_replays = len(reports)
    exported_replays = sum(1 for r in reports if r["exported_game"])
    known_winner_replays = sum(1 for r in reports if r["winner_seat"] in (0, 1, 2))
    recorded_deck_replays = sum(1 for r in reports if r["has_recorded_deck"])

    split_counts = Counter(r["split"] for r in reports if r["exported_game"])
    provider_counts = Counter(r["provider"] for r in reports)
    class_counts = Counter(r["own_class"] for r in reports)
    upstream_status = Counter()
    upstream_issues = Counter()
    unimplemented = Counter()
    replays_with_unimplemented = 0
    replays_zero_aligned_illegal = 0
    replays_zero_all_illegal = 0

    tier_agg: dict[str, dict[str, Any]] = {}
    for tname in ("aligned_normal", "limited_normal"):
        tier_agg[tname] = {
            "total": 0,
            "raw_legal": 0,
            "filtered_legal": 0,
            "exact_match": 0,
            "illegal": 0,
            "bridge_errors": 0,
            "apply_tested": 0,
            "apply_ok": 0,
            "match_kinds": Counter(),
            "reject_reasons": Counter(),
            "apply_errors": Counter(),
        }
    choice_agg = {"total": 0, "match_kinds": Counter()}

    by_provider: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_class: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    examples_by_reason: dict[str, list[dict[str, Any]]] = defaultdict(list)
    apply_error_examples: list[dict[str, Any]] = []

    for r in reports:
        upstream_status.update(r["upstream_status_counts"])
        upstream_issues.update(r["upstream_issue_counts"])
        unimplemented.update(r["unimplemented_cards"])
        if r["unimplemented_cards"]:
            replays_with_unimplemented += 1

        prov = r["provider"]
        cls = r["own_class"]
        by_provider[prov]["replays"] += 1
        by_class[cls]["replays"] += 1
        if r["exported_game"]:
            by_provider[prov]["exported_replays"] += 1
            by_class[cls]["exported_replays"] += 1

        aligned_illegal = 0
        all_illegal = 0
        for tname in ("aligned_normal", "limited_normal"):
            src_t = r["tiers"][tname]
            dst = tier_agg[tname]
            dst["total"] += src_t["total"]
            dst["bridge_errors"] += src_t["bridge_errors"]
            dst["apply_tested"] += src_t["apply_tested"]
            dst["apply_ok"] += src_t["apply_ok"]
            dst["match_kinds"].update(src_t["match_kinds"])
            dst["reject_reasons"].update(src_t["reject_reasons"])
            dst["apply_errors"].update(src_t["apply_errors"])

            mk = src_t["match_kinds"]
            raw_ok = sum(v for k, v in mk.items() if k in LEGAL_MATCH_KINDS)
            filt_ok = sum(v for k, v in mk.items() if k in FILTERED_MATCH_KINDS)
            exact_ok = mk.get("exact_match", 0)
            ill = mk.get("illegal_in_fasterstone", 0)

            dst["raw_legal"] += raw_ok
            dst["filtered_legal"] += filt_ok
            dst["exact_match"] += exact_ok
            dst["illegal"] += ill
            if tname == "aligned_normal":
                aligned_illegal += ill
                by_provider[prov]["aligned_total"] += src_t["total"]
                by_provider[prov]["aligned_raw_legal"] += raw_ok
                by_provider[prov]["aligned_illegal"] += ill
                by_class[cls]["aligned_total"] += src_t["total"]
                by_class[cls]["aligned_raw_legal"] += raw_ok
                by_class[cls]["aligned_illegal"] += ill
            all_illegal += ill + src_t["bridge_errors"]

        if aligned_illegal == 0 and r["tiers"]["aligned_normal"]["bridge_errors"] == 0:
            replays_zero_aligned_illegal += 1
        if all_illegal == 0:
            replays_zero_all_illegal += 1

        c_t = r["tiers"]["choice_and_mulligan"]
        choice_agg["total"] += c_t["total"]
        choice_agg["match_kinds"].update(c_t["match_kinds"])

        for ex in r.get("failure_examples") or []:
            if ex.get("stage") == "legality_mismatch":
                reason = str(ex.get("reason") or "unknown")
                if len(examples_by_reason[reason]) < 6:
                    examples_by_reason[reason].append(ex)
            elif ex.get("stage") == "apply_error" and len(apply_error_examples) < 10:
                apply_error_examples.append(ex)

    def _rates(d: dict[str, Any]) -> dict[str, Any]:
        tot = d["total"]
        app = d["apply_tested"]
        return {
            "total": tot,
            "raw_legal": d["raw_legal"],
            "raw_legal_rate": round(d["raw_legal"] / tot, 6) if tot else None,
            "filtered_legal": d["filtered_legal"],
            "filtered_legal_rate": round(d["filtered_legal"] / tot, 6) if tot else None,
            "exact_match": d["exact_match"],
            "exact_match_rate": round(d["exact_match"] / tot, 6) if tot else None,
            "illegal": d["illegal"],
            "illegal_rate": round(d["illegal"] / tot, 6) if tot else None,
            "bridge_errors": d["bridge_errors"],
            "apply_tested": app,
            "apply_ok": d["apply_ok"],
            "apply_ok_rate": round(d["apply_ok"] / app, 6) if app else None,
            "match_kinds": dict(d["match_kinds"].most_common()),
            "reject_reasons": dict(d["reject_reasons"].most_common()),
            "apply_errors": dict(d["apply_errors"].most_common()),
        }

    # Combined normal steps (aligned + limited)
    combined = {
        "total": tier_agg["aligned_normal"]["total"] + tier_agg["limited_normal"]["total"],
        "raw_legal": tier_agg["aligned_normal"]["raw_legal"] + tier_agg["limited_normal"]["raw_legal"],
        "filtered_legal": tier_agg["aligned_normal"]["filtered_legal"] + tier_agg["limited_normal"]["filtered_legal"],
        "exact_match": tier_agg["aligned_normal"]["exact_match"] + tier_agg["limited_normal"]["exact_match"],
        "illegal": tier_agg["aligned_normal"]["illegal"] + tier_agg["limited_normal"]["illegal"],
        "bridge_errors": tier_agg["aligned_normal"]["bridge_errors"] + tier_agg["limited_normal"]["bridge_errors"],
        "apply_tested": tier_agg["aligned_normal"]["apply_tested"] + tier_agg["limited_normal"]["apply_tested"],
        "apply_ok": tier_agg["aligned_normal"]["apply_ok"] + tier_agg["limited_normal"]["apply_ok"],
        "match_kinds": tier_agg["aligned_normal"]["match_kinds"] + tier_agg["limited_normal"]["match_kinds"],
        "reject_reasons": tier_agg["aligned_normal"]["reject_reasons"] + tier_agg["limited_normal"]["reject_reasons"],
        "apply_errors": tier_agg["aligned_normal"]["apply_errors"] + tier_agg["limited_normal"]["apply_errors"],
    }

    return {
        "corpus": {
            "total_replays": total_replays,
            "known_winner_replays": known_winner_replays,
            "recorded_deck_replays": recorded_deck_replays,
            "exported_replays": exported_replays,
            "exported_coverage_rate": round(exported_replays / total_replays, 6) if total_replays else None,
            "exported_split_counts": dict(split_counts),
            "exported_steps_total": sum(r["exported_steps"] for r in reports if r["exported_game"]),
            "exported_eots_total": sum(r["exported_eots"] for r in reports if r["exported_game"]),
            "replays_zero_aligned_illegal": replays_zero_aligned_illegal,
            "replays_zero_all_illegal": replays_zero_all_illegal,
            "replays_with_unimplemented_cards": replays_with_unimplemented,
            "provider_counts": dict(provider_counts),
            "class_counts": dict(class_counts.most_common()),
        },
        "upstream_02_replays": {
            "total_decisions": sum(r["total_decisions"] for r in reports),
            "status_counts": dict(upstream_status.most_common()),
            "issue_counts": dict(upstream_issues.most_common()),
        },
        "fasterstone_normal_steps": {
            "aligned_normal": _rates(tier_agg["aligned_normal"]),
            "limited_normal": _rates(tier_agg["limited_normal"]),
            "combined_normal": _rates(combined),
        },
        "fasterstone_choice_and_mulligan": {
            "total": choice_agg["total"],
            "match_kinds": dict(choice_agg["match_kinds"].most_common()),
        },
        "unimplemented_cards_top50": unimplemented.most_common(50),
        "unique_unimplemented_cards": len(unimplemented),
        "by_provider": {k: dict(v) for k, v in sorted(by_provider.items())},
        "by_class": {k: dict(v) for k, v in sorted(by_class.items())},
        "examples_by_reason": dict(examples_by_reason),
        "apply_error_examples": apply_error_examples,
    }


def iter_archive_replays(
    archive_path: Path,
    *,
    count: int = 100,
    offset: int = 0,
    stride: int = 1,
    manifest_path: Path = DEFAULT_MANIFEST,
):
    """Yield `(artifact, replay_id)` directly from `normalized-replays-v01.zip`."""
    aliases: list[str] = []
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        aliases = [v["view_alias"] for v in manifest.get("views") or []]

    with zipfile.ZipFile(archive_path) as zf:
        if not aliases:
            aliases = sorted(
                Path(n).name.replace(".ssr.json", "")
                for n in zf.namelist()
                if n.endswith(".ssr.json")
            )
        selected = aliases[offset::max(1, stride)][:count]
        for alias in selected:
            raw = zf.read(f"replays/{alias}.ssr.json")
            artifact = json.loads(raw)
            artifact.setdefault("source", {})
            artifact["source"].setdefault("sha256", hashlib.sha256(raw).hexdigest())
            artifact["source"].setdefault("clientVersion", None)
            identifier = hashlib.sha256(f"v01/{alias}".encode("utf-8")).hexdigest()[:32]
            artifact["replayId"] = identifier
            yield artifact, alias


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Import 02_replays into FasterStone, audit bug rates, and export train_autostone.py games.jsonl."
    )
    src = p.add_argument_group("input sources")
    src.add_argument("--demo", action="store_true", help="Run offline on built-in 02_replays/samples/real-match.xml.")
    src.add_argument("--xml", type=Path, nargs="+", help="Raw HSReplay/Firestone XML replay files.")
    src.add_argument("--ssr", type=Path, nargs="+", help="Normalized .ssr.json replay files.")
    src.add_argument("--archive", type=Path, help="normalized-replays-v01.zip archive path.")
    src.add_argument("--count", type=int, default=100, help="Max replays to read from --archive (default: 100).")
    src.add_argument("--offset", type=int, default=0, help="Start offset inside --archive (default: 0).")
    src.add_argument("--stride", type=int, default=1, help="Sampling stride inside --archive (default: 1).")

    out = p.add_argument_group("output & verification options")
    out.add_argument("--out", type=Path, required=True, help="Output directory for games.jsonl and audit reports.")
    out.add_argument(
        "--export-limited-normal",
        action="store_true",
        help="Also include `status=limited` normal decisions (e.g. target_legality_metadata_missing) in exported games.jsonl.",
    )
    out.add_argument(
        "--no-audit-limited",
        action="store_true",
        help="Skip auditing `status=limited` normal decisions (audit only strict `aligned` decisions).",
    )
    out.add_argument("--no-verify-apply", action="store_true", help="Skip CloneExact + Apply verification (faster).")
    out.add_argument("--experiment-dll", type=Path, default=DEFAULT_EXPERIMENT_DLL)
    out.add_argument("--decks", type=Path, default=DEFAULT_DECKS_JSON)
    out.add_argument("--dotnet", type=str, default=None)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    inputs: list[tuple[str, Any]] = []
    if args.demo or (not args.xml and not args.ssr and not args.archive):
        inputs.append(("xml", DEFAULT_DEMO_XML))
    if args.xml:
        for xp in args.xml:
            inputs.append(("xml", xp))
    if args.ssr:
        for sp in args.ssr:
            inputs.append(("ssr", sp))
    if args.archive:
        inputs.append(("archive", args.archive))

    games_path = args.out / "games.jsonl"
    per_replay_path = args.out / "per-replay-audit.jsonl"
    summary_path = args.out / "audit-summary.json"

    reports: list[dict[str, Any]] = []
    t_start = time.perf_counter()

    with (
        ReplayExportClient(
            experiment_dll=args.experiment_dll,
            decks_path=args.decks,
            dotnet_bin=args.dotnet,
        ) as client,
        games_path.open("w", encoding="utf-8") as games_fh,
        per_replay_path.open("w", encoding="utf-8") as audit_fh,
    ):
        def _handle(artifact: dict[str, Any], replay_id: str) -> None:
            game, rep = process_replay(
                artifact,
                replay_id,
                client,
                include_limited_normal=not args.no_audit_limited,
                export_limited_normal=args.export_limited_normal,
                verify_apply=not args.no_verify_apply,
            )
            reports.append(rep)
            audit_fh.write(json.dumps(rep, ensure_ascii=False) + "\n")
            if game is not None:
                games_fh.write(json.dumps(game, ensure_ascii=False) + "\n")

        for kind, payload in inputs:
            if kind == "xml":
                art, rid = load_ssr_from_xml(payload)
                _handle(art, rid)
            elif kind == "ssr":
                raw = payload.read_bytes()
                art = json.loads(raw)
                art.setdefault("source", {}).setdefault("sha256", hashlib.sha256(raw).hexdigest())
                rid = str(art.get("replayId") or payload.stem.replace(".ssr", ""))
                _handle(art, rid)
            elif kind == "archive":
                for idx, (art, alias) in enumerate(
                    iter_archive_replays(
                        payload,
                        count=args.count,
                        offset=args.offset,
                        stride=args.stride,
                    ),
                    start=1,
                ):
                    _handle(art, alias)
                    if idx % 20 == 0:
                        elapsed = time.perf_counter() - t_start
                        print(
                            f"[fasterstone_replay_import] processed {idx}/{args.count} replays in {elapsed:.1f}s",
                            file=sys.stderr,
                            flush=True,
                        )

    summary = aggregate_audit_reports(reports)
    summary["elapsed_seconds"] = round(time.perf_counter() - t_start, 2)
    summary["output_files"] = {
        "games_jsonl": str(games_path),
        "per_replay_audit_jsonl": str(per_replay_path),
        "audit_summary_json": str(summary_path),
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "replays": summary["corpus"]["total_replays"],
        "exported_replays": summary["corpus"]["exported_replays"],
        "exported_steps": summary["corpus"]["exported_steps_total"],
        "exported_eots": summary["corpus"]["exported_eots_total"],
        "aligned_raw_legal_rate": summary["fasterstone_normal_steps"]["aligned_normal"]["raw_legal_rate"],
        "aligned_apply_ok_rate": summary["fasterstone_normal_steps"]["aligned_normal"]["apply_ok_rate"],
        "combined_raw_legal_rate": summary["fasterstone_normal_steps"]["combined_normal"]["raw_legal_rate"],
        "combined_apply_ok_rate": summary["fasterstone_normal_steps"]["combined_normal"]["apply_ok_rate"],
        "elapsed_seconds": summary["elapsed_seconds"],
        "summary_path": str(summary_path),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
