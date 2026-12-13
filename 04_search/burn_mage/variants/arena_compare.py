"""Paired offline BC games on one exact Mage list per comparison."""

import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys

VARIANTS = Path(__file__).resolve().parent
ROOT = VARIANTS.parent
OTHER = ROOT.parent / "druid-1213/search-dh/next/files"
BUILD = ROOT.parent / "repair-1212/v3722r302"
RUNTIME = BUILD / ".research/dotnet-10.0.402/dotnet.exe"
BASE = ROOT / "kaggle/specialist/result/bc/best.pt"
OUT = VARIANTS / "arena_results"
RIVALS = {
    "dh": ("demonhunter", "dh"),
    "druid": ("druid", "specialist"),
    "shaman": ("shaman", "old"),
}
FIRST_SEED = 83130100
SEED_STRIDE = 100
FORMAT = 1


def read_json(path):
    return json.loads(path.read_bytes())


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_checkpoint(path, runner_class, expected_hash=None):
    # Hash and load the same bytes even if training replaces best.pt during this read.
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected_hash is not None and digest != expected_hash:
        raise ValueError(f"checkpoint SHA-256 mismatch: {path}")
    runner = runner_class(io.BytesIO(data))
    if not runner.supports_mulligan:
        raise ValueError(f"checkpoint does not support mulligans: {path}")
    return runner, digest


def candidate_checkpoint(target, runner_class):
    directory = VARIANTS / "weights" / target
    path = directory / "best.pt"
    if not path.is_file():
        return None, None, "best.pt is pending"

    try:
        progress = directory / "progress.json"
        if progress.is_file() and read_json(progress).get("status") != "complete":
            return None, None, "training is still in progress"
        metrics = directory / "metrics.json"
        expected = read_json(metrics)["checkpoint_sha256"] if metrics.is_file() else None
        runner, digest = load_checkpoint(path, runner_class, expected)
    except Exception as exc:
        return None, None, f"checkpoint unavailable ({type(exc).__name__}): {exc}"
    return runner, digest, None


def select_targets(ids):
    targets = read_json(VARIANTS / "targets.json")
    if not isinstance(targets, list) or not targets:
        raise ValueError("targets.json must be a nonempty list")

    names = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("each target must be an object")
        identifier = target.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
            raise ValueError(f"invalid target id: {identifier!r}")
        if identifier.casefold() in names:
            raise ValueError(f"duplicate target id: {identifier}")
        names.add(identifier.casefold())
        name = target.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"missing target name: {identifier}")
        cards = target.get("cards")
        if not isinstance(cards, list) or len(cards) != 30 or any(
            not isinstance(card, str) or not re.fullmatch(r"[A-Za-z0-9_]+", card)
            for card in cards
        ):
            raise ValueError(f"expected exactly 30 card IDs: {identifier}")

    if ids:
        remaining = set(ids) - {target["id"] for target in targets}
        if remaining:
            raise ValueError(f"unknown target IDs: {', '.join(sorted(remaining))}")
        targets = [target for target in targets if target["id"] in ids]
    return targets


def create_or_verify(arena, path, document):
    if path.exists():
        if arena.read(path) != document:
            raise ValueError(f"frozen inputs have changed: {path}")
    else:
        arena.write(path, document)


def action_record(view, index, entities):
    if not 0 <= index < len(view["legal_actions"]) or not view["legal_mask"][index]:
        raise ValueError(f"policy returned illegal index {index}")
    action = view["legal_actions"][index]
    return {
        "index": index,
        **action,
        "source_card": entities.get(action.get("source")),
        "target_card": entities.get(action.get("target")),
        "selected_cards": [entities.get(ref) for ref in action.get("selected", [])],
    }


def play(arena, session_class, bridge, ruleset, spec, mage, rival, baseline_shadow):
    mage_seat = spec["seat"]
    order = (mage, rival) if mage_seat == 1 else (rival, mage)
    state = bridge.send({"command": "new", "seed": spec["seed"], "decks": [actor[1] for actor in order]})
    seats = {player["entity"]: seat for seat, player in enumerate(state["players"], start=1)}
    opening_hands = [[card.get("id") for card in player["hand"]] for player in state["players"]]
    opening = arena.digest(opening_hands)
    first = None
    trace = []
    session = session_class(bridge)
    while True:
        if state["faulted"] or state.get("ruleset") != ruleset:
            raise RuntimeError("engine fault or ruleset mismatch")
        if state["over"]:
            break
        if len(trace) >= 600:
            raise RuntimeError("game exceeded 600 actions")

        observation = session.observe(snapshot=state)
        limitations = observation["turn_layer"]["context_limitations"]
        if limitations:
            raise RuntimeError(f"incomplete policy observation: {limitations}")
        seat = seats[state["current"]]
        policy, _, known = order[seat - 1]
        view = arena.project(observation["input"], known)
        phase = view["context"]["phase"]
        if first is None and phase != "mulligan":
            first = seats[state["turnOwner"]]

        entities = {entity["ref"]: entity.get("id") for entity in view["context"]["entities"]}
        legal_count = len(view["legal_actions"])
        chosen = 0 if legal_count == 1 else policy.choose(view)["action_index"]
        step = {
            "turn": state["turn"],
            "seat": seat,
            "phase": phase,
            "visible_state_sha256": arena.digest(view),
            "legal_actions": legal_count,
            "action": action_record(view, chosen, entities),
        }
        if seat == mage_seat and baseline_shadow is not None:
            shadow = 0 if legal_count == 1 else baseline_shadow.choose(view)["action_index"]
            step["baseline_on_variant_state"] = action_record(view, shadow, entities)
        trace.append(step)
        state = bridge.send({"command": "act", "revision": state["revision"], "index": chosen})

    results = [player["result"] for player in state["players"]]
    if first not in (1, 2) or sum(arena.POINTS[result] for result in results) != 1:
        raise RuntimeError(f"invalid terminal results: {results}")
    return {
        "spec": spec,
        "opening": opening,
        "opening_hands": opening_hands,
        "first_seat": first,
        "terminal_turn": state["turn"],
        "results_by_seat": results,
        "result": results[mage_seat - 1],
        "trace": trace,
    }


def match(arena, directory, spec, run):
    seed, seat, rival = spec["seed"], spec["seat"], spec["opponent"]
    path = directory / f"{rival}-{seed}-s{seat}.json"
    if path.exists():
        record = arena.read(path)
        game = record["game"]
        if record["sha256"] != arena.digest(game) or game["spec"] != spec:
            raise ValueError(f"game SHA-256 or frozen parameters mismatch: {path}")
    elif run is not None:
        game = run()
        record = {"sha256": arena.digest(game), "game": game}
        arena.write(path, record)
        print(spec["target"], rival, seed, seat, spec["arm"], game["result"], flush=True)
    else:
        return None
    return game, path, record["sha256"]


def first_difference(base, variant):
    if (base["opening"], base["first_seat"]) != (variant["opening"], variant["first_seat"]):
        raise ValueError("opening or initiative differs within a pair")

    for number, (left, right) in enumerate(zip(base["trace"], variant["trace"]), start=1):
        for field in ("turn", "seat", "phase", "visible_state_sha256"):
            if left[field] != right[field]:
                raise ValueError(f"matched games differ before their first chosen-action change at step {number}")
        if left["action"] != right["action"]:
            if left["seat"] != base["spec"]["seat"] or left["action"] != right.get("baseline_on_variant_state"):
                raise ValueError(f"first change is inconsistent with the two BC policies at step {number}")

            return {
                "step": number,
                "turn": left["turn"],
                "seat": left["seat"],
                "phase": left["phase"],
                "baseline": left["action"],
                "variant": right["action"],
            }

    if len(base["trace"]) != len(variant["trace"]) or base["result"] != variant["result"]:
        raise ValueError("games have different endings without a chosen-action change")
    return None


def describe_pair(base, variant):
    first = first_difference(base, variant)
    steps = [step for step in variant["trace"] if step["seat"] == variant["spec"]["seat"]]
    changed = [i for i, step in enumerate(variant["trace"], 1) if
               "baseline_on_variant_state" in step and step["action"] != step["baseline_on_variant_state"]]
    return {
        "variant": variant["result"],
        "variant_steps": len(variant["trace"]),
        "first_difference": first,
        "variant_mage_decisions": len(steps),
        "variant_mage_multichoice_decisions": sum(step["legal_actions"] > 1 for step in steps),
        "changed_choices": len(changed),
        "changed_choice_steps": changed,
        "result_changed": base["result"] != variant["result"],
        "win_loss_flip": {base["result"], variant["result"]} == {"WON", "LOST"},
    }


def tally(arena, rows, arm):
    results = Counter(row[arm] for row in rows)
    return {
        "games": len(rows),
        "WON": results["WON"],
        "LOST": results["LOST"],
        "TIED": results["TIED"],
        "points_per_game": sum(arena.POINTS[row[arm]] for row in rows) / len(rows) if rows else None,
    }


def summarize(arena, rows):
    pairs = [row for row in rows if "variant" in row]
    return {
        "baseline": tally(arena, rows, "baseline"),
        "paired_baseline": tally(arena, pairs, "baseline"),
        "variant": tally(arena, pairs, "variant"),
        "pairs": len(pairs),
        "pairs_with_first_difference": sum(row["first_difference"] is not None for row in pairs),
        "variant_mage_decisions": sum(row["variant_mage_decisions"] for row in pairs),
        "variant_mage_multichoice_decisions": sum(row["variant_mage_multichoice_decisions"] for row in pairs),
        "changed_choices": sum(row["changed_choices"] for row in pairs),
        "result_changes": sum(row["result_changed"] for row in pairs),
        "win_loss_flips": sum(row["win_loss_flip"] for row in pairs),
        "result_transitions": dict(Counter(f"{row['baseline']}->{row['variant']}" for row in pairs)),
        "paired_points_delta": (
            sum(arena.POINTS[row["variant"]] - arena.POINTS[row["baseline"]] for row in pairs) / len(pairs)
            if pairs else None
        ),
    }


def process_target(arena, session, get_bridge, protocol, common, base, foes, target, variant, count, base_only):
    identifier = target["id"]
    directory = OUT / f"deck-{identifier}"
    baseline_directory = directory / "baseline"
    baseline_directory.mkdir(parents=True, exist_ok=True)
    create_or_verify(arena, directory / "deck.json", {"target": identifier, "cards": target["cards"]})
    base_runner, base_hash = base
    variant_runner, variant_hash, reason = variant
    base_deck = arena.bound(base_runner, "mage", target["cards"])
    deck_hash = arena.digest(target["cards"])
    if variant_runner is not None:
        variant_directory = directory / "variant" / variant_hash
        variant_directory.mkdir(parents=True, exist_ok=True)
        variant_deck = arena.bound(variant_runner, "mage", target["cards"])

    cases = []
    for rival_number, rival in enumerate(RIVALS):
        for offset in range(count):
            seed = FIRST_SEED + rival_number * SEED_STRIDE + offset
            seat_cases = []
            for seat in (1, 2):
                spec = {
                    "target": identifier,
                    "deck_sha256": deck_hash,
                    "protocol_sha256": common,
                    "opponent": rival,
                    "seed": seed,
                    "seat": seat,
                }

                def run(mage, shadow, arm, weight):
                    game_spec = dict(spec, arm=arm, checkpoint_sha256=weight)
                    game_path = baseline_directory if arm == "baseline" else variant_directory

                    def simulate():
                        return play(arena, session, get_bridge(), protocol["version"],
                                    game_spec, mage, foes[rival], shadow)

                    return match(arena, game_path, game_spec, None if reason else simulate)

                baseline_match = run(base_deck, None, "baseline", base_hash)
                if baseline_match is None:
                    continue
                original, path, digest = baseline_match
                case = {
                    "opponent": rival,
                    "seed": seed,
                    "seat": seat,
                    "first_seat": original["first_seat"],
                    "mage_plays_first": seat == original["first_seat"],
                    "opening": original["opening"],
                    "baseline": original["result"],
                    "baseline_steps": len(original["trace"]),
                    "baseline_file": path.relative_to(directory).as_posix(),
                    "baseline_game_sha256": digest,
                }
                if variant_runner is not None:
                    challenger, path, digest = run(variant_deck, base_runner, "variant", variant_hash)
                    case.update(describe_pair(original, challenger))
                    case["variant_file"] = path.relative_to(directory).as_posix()
                    case["variant_game_sha256"] = digest
                seat_cases.append(case)

            if len(seat_cases) == 2 and seat_cases[0]["first_seat"] != seat_cases[1]["first_seat"]:
                raise ValueError(f"seat swap did not exchange initiative: {identifier} {rival} {seed}")
            cases.extend(seat_cases)

    status = "baseline_only" if base_only else "waiting_for_checkpoint" if reason else "complete"
    report = {
        "id": identifier,
        "name": target["name"],
        "status": status,
        "checkpoint_status": reason,
        "cards": target["cards"],
        "baseline_checkpoint_sha256": base_hash,
        "variant_checkpoint_sha256": variant_hash,
        "protocol_sha256": common,
        "seeds_per_opponent": count,
        "games_per_arm": count * 2 * len(RIVALS),
        "changed_choices_scope": "baseline and variant policy top picks on the same variant-game Mage observation",
        "all": summarize(arena, cases),
        "by_opponent": {opponent: summarize(arena, [row for row in cases if row["opponent"] == opponent])
                        for opponent in RIVALS},
        "cases": cases,
    }
    name = "baseline.json" if base_only else "summary.json"
    arena.write(directory / name, report)
    print(identifier, status, "baseline", report["all"]["baseline"], "variant", report["all"]["variant"], flush=True)


def initialize(arena, torch, runner):
    arena.ROOT = BUILD / "bridge"
    arena.HERO["mage"] = "HERO_08"
    frozen_hashes = read_json(OTHER / "checksums.json")
    protocol_hash = file_hash(OTHER / "protocol.json")
    if protocol_hash != frozen_hashes["protocol.json"]:
        raise ValueError("frozen opponent protocol SHA-256 mismatch")
    protocol = read_json(OTHER / "protocol.json")
    metrics = read_json(BASE.with_name("metrics.json"))
    base = load_checkpoint(BASE, runner, metrics["checkpoint_sha256"])
    opponents = {}
    rival_inputs = {}
    for label, (hero, checkpoint) in RIVALS.items():
        name = f"{checkpoint}.pt"
        expected = protocol["weights"][checkpoint]["packed_sha256"]
        if expected != frozen_hashes[name]:
            raise ValueError(f"opponent manifest mismatch: {label}")
        agent, digest = load_checkpoint(OTHER / name, runner, expected)
        if label == "dh":
            cards = [card["cardId"] for card in agent.deck["cards"] for _ in range(card["count"])]
        else:
            cards = protocol["decks"][label]["cards"]
        opponents[label] = arena.bound(agent, hero, cards)
        rival_inputs[label] = {"checkpoint_sha256": digest, "cards": cards, "hero": hero}

    engine_files = ("Bridge.dll", "Bridge.deps.json", "Bridge.runtimeconfig.json", "HsSim.dll", "SabberStoneCore.dll")
    manifest = {
        "format": FORMAT,
        "ruleset": protocol["version"],
        "engine": {name: file_hash(arena.ROOT / name) for name in engine_files},
        "dotnet_sha256": file_hash(RUNTIME),
        "implementation": {
            "arena_compare.py": file_hash(Path(__file__)),
            "arena.py": file_hash(OTHER / "arena.py"),
            "ai_contract.py": file_hash(BUILD / "hearthstone/solostone/ai_contract.py"),
            "deck_policy.py": file_hash(ROOT / "model/deck_policy.py"),
        },
        "baseline_checkpoint_sha256": base[1],
        "opponent_protocol_sha256": protocol_hash,
        "opponents": rival_inputs,
        "torch_version": str(torch.__version__),
        "policy": "greedy BC",
        "device": "cpu",
        "planner": False,
        "ppo": False,
        "seed_starts": {label: FIRST_SEED + i * SEED_STRIDE for i, label in enumerate(RIVALS)},
    }
    create_or_verify(arena, OUT / "manifest.json", manifest)
    return protocol, base, opponents, arena.digest(manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=2, help="seeds per opponent, each played in both seats")
    parser.add_argument("--ids", nargs="+", help="only evaluate the selected target IDs")
    parser.add_argument("--base-only", action="store_true", help="save baselines without waiting for trainees")
    args = parser.parse_args()
    if not 1 <= args.count <= SEED_STRIDE:
        parser.error(f"--count must be 1 to {SEED_STRIDE}")
    targets = select_targets(args.ids)

    sys.dont_write_bytecode = True
    scratch = VARIANTS / "arena_temp"
    scratch.mkdir(exist_ok=True)
    for key in ("TMP", "TEMP", "TMPDIR", "DOTNET_CLI_HOME"):
        os.environ[key] = str(scratch)
    for key in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "DOTNET_PROCESSOR_COUNT"):
        os.environ[key] = "1"
    os.environ["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    sys.path[:0] = [str(ROOT / "model"), str(BUILD / "hearthstone/solostone"), str(OTHER)]

    import msvcrt
    import torch
    import arena
    from ai_contract import EngineSession
    from deck_policy import PolicyRunner

    torch.set_num_threads(1)
    OUT.mkdir(exist_ok=True)
    with (OUT / "run.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        except OSError as exc:
            raise RuntimeError("another arena comparison is already using this output folder") from exc

        with (OUT / "engine.log").open("a", encoding="utf8") as log, torch.inference_mode():
            protocol, base, foes, common = initialize(arena, torch, PolicyRunner)
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            bridge = None

            def get_bridge():
                nonlocal bridge
                if bridge is None:
                    bridge = arena.Bridge(RUNTIME, log)
                return bridge

            try:
                for target in targets:
                    variant = (None, None, None) if args.base_only else candidate_checkpoint(target["id"], PolicyRunner)
                    with (OUT / (target["id"]+".lock")).open("a+b") as local_lock:
                        local_lock.seek(0)
                        msvcrt.locking(local_lock.fileno(), msvcrt.LK_NBLCK, 1)
                        try:
                            process_target(arena, EngineSession, get_bridge, protocol, common,
                                           base, foes, target, variant, args.count, args.base_only)
                        except Exception as e:
                            print("FAILED",target["id"],repr(e),flush=True)
                            if bridge is not None:
                                bridge.close()
                                bridge=None
                            if len(targets)==1:raise
            finally:
                if bridge is not None:
                    bridge.close()


if __name__ == "__main__":
    main()

