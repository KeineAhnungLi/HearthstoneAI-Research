"""Read the complete v5 arena, verify swapped-seat prefixes and summarize by seed.

No engine or model is loaded. An action key identifies the chosen action. The
public digest includes the legal menu. Raw snapshots are not present in these
receipts, so this verifies equality, not a reconstruction of those digests.
"""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from rank_statistics import paired_summary

ROOT = Path(__file__).resolve().parent / "diagnostics/rank_v5"
PAIRS = {("new", "manual"), ("new", "old"), ("old", "manual")}
POINTS = {"WON": 1, "TIED": .5, "LOST": 0}
END = "结束回合"
CASES = ("same_actions", "diverged_no_flip", "double_win", "double_loss", "draw")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_game(root, seed, left, right, seat):
    name = f"{seed}_{left}_{right}_{seat}.json"
    raw = (root / "arena" / name).read_bytes()
    g = json.loads(raw.decode("utf-8-sig"))
    order = [left, right] if seat == 1 else [right, left]
    require(type(g["seed"]) is int and type(g["seat"]) is int and
            (g["seed"], g["left"], g["right"], g["seat"], g["order"]) ==
            (seed, left, right, seat, order), f"{name}: wrong game or player order")
    require(g["result"] in POINTS and type(g["score"]) in (int, float) and
            g["score"] == POINTS[g["result"]], f"{name}: inconsistent left result")
    trace = g["trace"]
    require(isinstance(trace, list) and trace and type(g["turn"]) is int and
            g["turn"] >= 0 and not g.get("faulted"), f"{name}: incomplete game")
    require(g.get("n", len(trace)) == len(trace) and g.get("root", trace[0]["key"]) == trace[0]["key"],
            f"{name}: trace length or initial digest mismatch")
    first, last_turn = trace[0]["step"], 0
    require(type(first) is int and first in (0, 1), f"{name}: missing opening")
    for n, row in enumerate(trace):
        who = row["actor_seat"]
        require(type(who) is int and who in (1, 2) and row["player"] == order[who-1] and
                type(row["turn"]) is int and last_turn <= row["turn"] <= g["turn"] and
                type(row["step"]) is int and row["step"] == first+n and
                type(row["index"]) is int and row["index"] >= 0 and
                all(isinstance(row[k], str) and row[k] for k in ("action_key", "key", "selected", "model")) and
                isinstance(row["detail"].get("reason"), str) and row["detail"]["reason"],
                f"{name}: invalid trace row {n}")
        last_turn = row["turn"]
    return g, dict(seed=seed, left=left, right=right, seat=seat, seat1=order[0], seat2=order[1],
                   result=g["result"], score=g["score"], turn=g["turn"], steps=len(trace),
                   root_key=trace[0]["key"], file=name, file_sha256=hashlib.sha256(raw).hexdigest(),
                   sec=g.get("sec"), probes=g.get("probes"), cache_hits=g.get("cache_hits"))


def events(row):
    """Counters are for observed decisions, not proposed line lengths."""
    detail = row["detail"]
    compare = detail.get("comparison") or {}
    gate = compare.get("v4") or {}
    audit = compare.get("rank_audit") or detail.get("rank_audit") or {}
    # Gate implementations record their branch before rounding the advantage.
    # A rejected change of first move can still retain a priced continuation.
    reject = (detail.get("abstention") == "insufficient_advantage" or
              gate.get("kind") in ("keep_first", "keep_route", "no_complete_baseline"))
    stopped = row["selected"] == END
    planned = gate.get("planned") or []
    return dict(decisions=1, model_label_differs=int(row["model"] != row["selected"]),
                comparisons=int(bool(compare)), reranked=int(bool(audit.get("changed"))),
                threshold_rejected=int(reject), kept_route=int(gate.get("kind") == "keep_route"),
                planned_stop=int(bool(planned) and planned[-1] == END),
                stop_executed=int(stopped),
                verified_stop_executed=int(stopped and detail.get("handoff") == "verified"),
                stop_review=int(detail.get("handoff") == "review"),
                fair_projection=int(bool(detail.get("fair_projection"))),
                projection_error=int(bool(detail.get("projection_error"))))


def first_difference(a, b):
    t, u = a["trace"], b["trace"]
    label = f'{a["seed"]} {a["left"]}/{a["right"]}'
    for j, (x, y) in enumerate(zip(t, u)):
        require(all(x[k] == y[k] for k in ("step", "turn", "actor_seat", "key")),
                f"{label}: public state changed before the first different action at {j}")
        if x["action_key"] != y["action_key"]:
            require(x["index"] != y["index"], f"{label}: same legal index, different key at {j}")
            return j
        require(x["index"] == y["index"] and x["selected"] == y["selected"],
                f"{label}: same key, different action at {j}")
    require(len(t) == len(u) and a["score"] + b["score"] == 1 and a["turn"] == b["turn"],
            f"{label}: length or outcome mismatch without an action change")
    return None


def at_fork(g, j):
    # Restrict to one actor. Choice/mulligan steps of the other seat may share a turn.
    x = g["trace"][j]
    turn = [(n, r) for n, r in enumerate(g["trace"]) if
            r["turn"] == x["turn"] and r["actor_seat"] == x["actor_seat"]]
    before = [r for n, r in turn if n <= j]
    after = [r for n, r in turn if n >= j]
    comparison = next((r["detail"]["comparison"] for r in reversed(before)
                       if r["detail"].get("comparison")), {})
    gate = comparison.get("v4") or comparison
    return dict(selected=x["selected"], model=x["model"], index=x["index"], action_key=x["action_key"],
                reason=x["detail"]["reason"], gate=gate.get("kind", ""),
                advantage=gate.get("advantage"), threshold=gate.get("threshold"),
                rejected_here=bool(events(x)["threshold_rejected"]),
                rejected_through_fork=any(events(r)["threshold_rejected"] for r in before),
                verified_stop_here=bool(events(x)["verified_stop_executed"]),
                verified_stop_suffix=any(events(r)["verified_stop_executed"] for r in after),
                line=" / ".join(r["selected"] for r in after))


def pair_row(a, b):
    j = first_difference(a, b)
    scores = (a["score"], b["score"])
    category = ("same_actions" if j is None else "draw" if .5 in scores else
                "double_win" if sum(scores) == 2 else "double_loss" if sum(scores) == 0
                else "diverged_no_flip")
    row = dict(seed=a["seed"], left=a["left"], right=a["right"], seat1_result=a["result"],
               seat2_result=b["result"], left_points=sum(scores), right_points=2-sum(scores),
               category=category, has_draw=.5 in scores, prefix_actions=len(a["trace"]) if j is None else j,
               first_step=None, turn=None, actor_seat=None, key=None)
    if j is not None:
        x = a["trace"][j]
        row.update(first_step=x["step"], turn=x["turn"], actor_seat=x["actor_seat"], key=x["key"])
        # Compare the two policies at the SAME physical seat and actor-visible state.
        games = (a, b) if x["actor_seat"] == 1 else (b, a)
        for role, game in zip(("left", "right"), games):
            require(game["trace"][j]["player"] == row[role], "First fork orientation mismatch")
            row.update({role+"_"+k: v for k, v in at_fork(game, j).items()})
    return row


def fork_counts(rows, role):
    def counts(key):
        return dict(Counter(row[role+"_"+key] for row in rows).most_common())
    out = {key: sum(row[role+"_"+key] for row in rows) for key in
           ("rejected_here", "rejected_through_fork", "verified_stop_here", "verified_stop_suffix")}
    out.update(reasons=counts("reason"), selections=counts("selected"),
               model_label_differs=sum(r[role+"_selected"] != r[role+"_model"] for r in rows))
    return out


def export(path, rows):
    columns = dict.fromkeys(k for row in rows for k in row)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(rows)


def main(root=ROOT):
    protocol = (root / "protocol.json").read_bytes()
    config = json.loads(protocol.decode("utf-8-sig"))
    seeds, pairs = config["seeds"], [tuple(p) for p in config["pairs"]]
    require(seeds and all(type(i) is int for i in seeds) and len(seeds) == len(set(seeds)),
            "Protocol requires distinct integer seeds")
    require(len(pairs) == 3 and set(pairs) == PAIRS, "Missing, duplicate or unexpected arm")
    expected = {f"{s}_{a}_{b}_{seat}.json" for s in seeds for a, b in pairs for seat in (1, 2)}
    found = {p.name for p in (root / "arena").glob("*.json")}
    require(expected == found, f"Arena inventory mismatch: missing {sorted(expected-found)[:5]}, extra {sorted(found-expected)[:5]}")
    require(config.get("seats", [1, 2]) == [1, 2], "Both seat assignments required")
    games, rows, groups, openings = [], [], {}, {}
    for left, right in pairs:
        flow = {k: Counter() for k in (left, right)}
        scores, paired = [], []
        for seed in seeds:
            match = []
            for seat in (1, 2):
                g, summary = read_game(root, seed, left, right, seat)
                require(openings.setdefault(seed, summary["root_key"]) == summary["root_key"],
                        f"{seed}: root digest differs across the six games")
                match.append(g)
                scores.append(dict(seed=seed, seat=seat, learned=g["score"]))
                counts = {k: Counter() for k in (left, right)}
                for action in g["trace"]:
                    counts[action["player"]].update(events(action))
                for role, player in (("left", left), ("right", right)):
                    flow[player].update(counts[player])
                    summary.update({role+"_"+k: v for k, v in counts[player].items()})
                games.append(summary)
            paired.append(pair_row(*match))
        rows.extend(paired)
        forks = [r for r in paired if r["first_step"] is not None]
        categories = Counter(r["category"] for r in paired)
        groups[f"{left}_vs_{right}"] = dict(
            left=left, right=right, paired=paired_summary(scores), by_policy=flow,
            categories={k: categories[k] for k in CASES}, any_draw_seeds=sum(r["has_draw"] for r in paired),
            first={left: fork_counts(forks, "left"), right: fork_counts(forks, "right")},
            divergent_seeds=len(forks), matched_prefix_actions=sum(r["prefix_actions"] for r in paired))

    # Holm's correction is valid for these three comparisons sharing the same seeds.
    bound = 0.
    for n, group in enumerate(sorted(groups.values(), key=lambda g: g["paired"]["p_two_sided"])):
        bound = max(bound, min(1., (len(groups)-n)*group["paired"]["p_two_sided"]))
        group["p_holm"] = bound
    result = dict(n_seeds=len(seeds), n_games=len(games), n_pairs=len(rows), groups=groups,
                  protocol_sha256=hashlib.sha256(protocol).hexdigest(),
                  integrity=dict(expected_games=len(expected), paired_games=len(games),
                      identical_six_game_roots=len(openings), public_prefixes_checked=len(rows),
                      fault_sidecars=sorted(p.name for p in (root/"arena").glob("*.fault"))),
                  primary=config.get("primary"),
                  definitions=dict(paired="learned=left, manual=right. Delta is left points/game minus 0.5.",
                      same_actions="Identical action sequences take priority over the draw bucket.",
                      draw="Diverged with at least one draw. any_draw_seeds also includes identical draws.",
                      threshold_rejected="Recorded gate rejected a change of first action. May keep its continuation.",
                      verified_stop_executed="handoff=verified and selected=结束回合 on the same decision.",
                      first="Same actor seat at first changed key. Suffix covers this actor through end of that turn.",
                      checks="Paired public digests through divergence and action keys through common prefix. No replay."))
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    export(root / "games.csv", games)
    export(root / "pairs.csv", rows)
    (root / "stats.json").write_text(text + "\n", encoding="utf-8")
    for name, group in groups.items():
        p = group["paired"]
        print(name, p["learned_wdl"], p["learned_ci95"], p["p_two_sided"], group["categories"])
    return result


if __name__ == "__main__":
    main()
