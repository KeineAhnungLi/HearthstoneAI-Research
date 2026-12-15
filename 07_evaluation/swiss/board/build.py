"""Build the standalone DH replay viewer from frozen actions, without policy inference."""

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = HERE.parent
ROOT = HOME.parents[1]
WORK = ROOT / ".work" / "dh-board"
WORK.mkdir(parents=True, exist_ok=True)
sys.dont_write_bytecode = True
sys.path.insert(0, str(HOME / "audit-lethal"))
from replay import R, match, prepare, view

if not __debug__:
    raise RuntimeError(
        "Replay verification requires Python assertions. Run without -O."
    )
for key in ("TMP", "TEMP", "TMPDIR", "DOTNET_CLI_HOME"):
    os.environ[key] = str(WORK)
FROZEN = match.load(HOME / "frozen.json")
# Order matches the gallery and is deliberately stable for #game=...&step=... links.
SERIES = [(5, 64171421), (6, 64181401), (4, 64161421), (10, 64221411)]
FLAGS = [
    "taunt",
    "shield",
    "dormant",
    "frozen",
    "rush",
    "charge",
    "lifesteal",
    "poisonous",
    "reborn",
    "silenced",
    "prepared",
    "windfury",
    "preparing",
    "exhausted",
]
STATS = ("atk", "health", "maxHealth", "armor", "durability")
R["pure-benchmark-dh"] = R["dh-ppo-b-20032"]


def public_board(raw, ids):
    current = {}

    def entity(card):
        if card is None:
            return None
        engine_id = card["entity"]
        public_id = ids.setdefault(engine_id, len(ids) + 1)
        assert engine_id not in current
        current[engine_id] = public_id
        return dict(
            id=public_id,
            card=card["id"],
            **{key: card.get(key) for key in STATS},
            flags=[key for key in FLAGS if card.get(key)],
        )

    result = []
    for player in raw["players"]:
        result.append(
            {
                "h": entity(player["hero"]),
                "w": entity(player.get("weapon")),
                "f": [entity(card) for card in player["field"]],
                "m": player["mana"],
                "cap": player["maxMana"],
                "n": player["handCount"],
                "d": player["deck"],
                "result": player["result"],
            }
        )
    return result, current


def visible_entities(board):
    entities = {}
    for seat, player in enumerate(board):
        zones = [("h", [player["h"]]), ("w", [player["w"]]), ("f", player["f"])]
        for zone, cards in zones:
            for slot, card in enumerate(cards):
                if card is not None:
                    entities[card["id"]] = (seat, zone, slot, card)
    return entities


def net_changes(before, after):
    prior, later = visible_entities(before), visible_entities(after)
    changes = []
    for entity_id in dict.fromkeys([*prior, *later]):
        if entity_id not in prior or entity_id not in later:
            entering = entity_id in later
            seat, zone, slot, card = (later if entering else prior)[entity_id]
            changes.append(
                {
                    "id": entity_id,
                    "kind": "enter" if entering else "leave",
                    "seat": seat,
                    "zone": zone,
                    "slot": slot,
                    "card": card["card"],
                }
            )
            continue
        old_seat, old_zone, _, old = prior[entity_id]
        new_seat, new_zone, _, new = later[entity_id]
        values = {
            key: [old[key], new[key]]
            for key in ("card", *STATS, "flags")
            if old[key] != new[key]
        }
        if (old_seat, old_zone) != (new_seat, new_zone):
            values["position"] = [[old_seat, old_zone], [new_seat, new_zone]]
        if values:
            changes.append({"id": entity_id, "kind": "update", "values": values})
    return changes


def card(c):
    """Only public/acting observations. Entity references are local to this step."""
    return [
        c["id"],
        c["cost"],
        c.get("atk"),
        c.get("health"),
        c.get("armor") or 0,
        c.get("durability"),
        [k for k in FLAGS if k != "exhausted" and c.get(k)],
        c["ref"],
        c.get("type"),
    ]


def unit(c):
    if c:
        return [
            c["card"],
            None,
            c["atk"],
            c["health"],
            c["armor"],
            c["durability"],
            c["flags"],
            c["id"],
        ]


def public_state(board):
    return [
        {
            "h": unit(p["h"]),
            "w": unit(p["w"]),
            "f": [unit(c) for c in p["f"]],
            "m": p["m"],
            "cap": p["cap"],
            "n": p["n"],
            "d": p["d"],
        }
        for p in board
    ]


def replay_route(engine, path, seen):
    g = match.load(HOME / path)
    assert g["run"] == FROZEN["run"]
    known, raw, session = prepare(g, engine)
    seats = {p["entity"]: i for i, p in enumerate(raw["players"])}
    ids = {}
    before, visible_before = public_board(raw, ids)
    steps = []
    for row in g["trace"]:
        turn, actor, phase, actual, base, why, own, other, mana, count, digest = row
        assert (
            raw["ruleset"] == match.RULE
            and not raw["faulted"]
            and seats[raw["current"]] == actor
        )
        v = view(session, raw, known[actor])
        assert match.digest(v)[:20] == digest, (path, len(steps) + 1, "input")
        c = v["context"]
        assert (turn, phase, count) == (c["turn"], c["phase"], len(v["legal_actions"]))
        e = {x["ref"]: x for x in c["entities"]}
        sides = {x["side"]: x for x in c["players"]}
        public_refs = {}
        for side, i in [("self", actor), ("opponent", 1 - actor)]:
            vis = sides[side]
            assert len(vis["field"]) == len(before[i]["f"])
            for ref, obj in zip(
                [vis["hero"], vis.get("weapon"), *vis["field"]],
                [before[i]["h"], before[i]["w"], *before[i]["f"]],
                strict=True,
            ):
                if not ref:
                    assert obj is None
                    continue
                z = e[ref]
                assert (
                    z["id"],
                    z["atk"],
                    z["health"],
                    z["armor"],
                    z["durability"],
                ) == (
                    obj["card"],
                    obj["atk"],
                    obj["health"],
                    obj["armor"],
                    obj["durability"],
                )
                public_refs[ref] = obj["id"]
                seen.add(z["id"])
        assert [
            before[i]["h"]["health"] + before[i]["h"]["armor"]
            for i in [actor, 1 - actor]
        ] == [own, other]
        assert mana == before[actor]["m"]

        def ref(r, e=e):
            if r:
                z = e[r]
                assert z["owner"] != "opponent" or z["zone"] not in {
                    "hand",
                    "deck",
                    "secret",
                    "offer",
                }
                seen.add(z["id"])
                return [z["id"], z["zone"], z["owner"], r]

        def action(a, v=v, ref=ref):
            if not a:
                return None
            x = v["legal_actions"][a[0]]
            assert x["key"] == a[-1] and v["legal_mask"][a[0]]
            return [
                x["kind"],
                ref(x.get("source")),
                ref(x.get("target")),
                [ref(r) for r in x.get("selected", [])],
                a[5],
                a[6],
            ]

        act = action(actual)
        candidates = (
            list(
                dict.fromkeys(
                    r for a in v["legal_actions"] for r in a.get("selected", [])
                )
            )
            if phase == "choice"
            else []
        )
        for r in candidates + sides["self"]["hand"]:
            ref(r)
        step = {
            "t": turn,
            "i": actor,
            "phase": phase,
            "a": act,
            "base": action(base),
            "why": why,
            "num": count,
            "ps": public_state(before),
            "choice": [card(e[r]) for r in candidates],
            "hands": [card(e[r]) for r in sides["self"]["hand"]],
        }
        legal = raw["actions"][actual[0]]
        step["from"] = visible_before[legal["source"]] if act[0] == "attack" else None
        step["to"] = visible_before.get(legal.get("target"))
        if act[0] == "choose" and act[3] and act[3][0][1] == "field":
            step["to"] = public_refs[act[3][0][3]]
        if act[0] == "attack":
            assert step["from"] and step["to"]
        raw = engine.send(
            {"command": "act", "revision": raw["revision"], "index": actual[0]}
        )
        after, visible_after = public_board(raw, ids)
        step["changes"] = [
            x
            for x in net_changes(before, after)
            if x["kind"] != "update" or set(x["values"]) - {"flags"}
        ]
        steps.append(step)
        before, visible_before = after, visible_after
    assert raw["over"] and not raw["faulted"] and g["steps"] == len(steps)
    winner = g["order"].index(g["winner"])
    assert before[winner]["result"] == "WON"
    print(path, len(steps), "verified", flush=True)
    return {
        "order": g["order"],
        "winner": winner,
        "first": g["order"].index(g["first"]),
        "seed": g["seed"],
        "steps": steps,
        "src": path.as_posix(),
        "end": public_state(before),
    }


def build(engine):
    games = []
    seen = set()
    controls = match.load(HOME / "ablation/matches.json")
    for rnd, seed in SERIES:
        for seat in (0, 1):
            name = f"{seed}-{seat}.json"
            path = Path("league") / f"r{rnd:02}" / name
            main = replay_route(engine, path, seen)
            main.update(rnd=rnd, seat=seat, ctrl=[])
            for item in controls:
                if item["file"] != name:
                    continue
                assert item["round"] == rnd and item["seed"] == seed
                altpath = Path("ablation") / item["id"] / name
                alt = replay_route(engine, altpath, seen)
                x, y = match.load(HOME / path), match.load(HOME / altpath)
                assert (
                    x["opening"] == y["opening"]
                    and alt["first"] == main["first"]
                    and alt["seed"] == main["seed"]
                )
                swap = item["seat"]
                assert (
                    main["order"][swap] == item["id"]
                    and alt["order"][swap] == "pure-benchmark-dh"
                )
                assert main["order"][1 - swap] == alt["order"][1 - swap]
                div = None
                for k, (a, b) in enumerate(zip(x["trace"], y["trace"]), 1):
                    assert a[-1] == b[-1] and a[:3] == b[:3]
                    if a[3] != b[3]:
                        assert a[1] == swap and a[4] == b[3]
                        div = k
                        break
                assert div and div == item["step"]
                alt.update(swap=swap, div=div, flip=alt["winner"] != main["winner"])
                main["ctrl"].append(alt)
            games.append(main)
    routes = [r for g in games for r in [g, *g["ctrl"]]]
    assert (
        len(games) == 8
        and len(routes) == 22
        and sum(len(r["steps"]) for r in routes) == 1321
    )
    cards = {}
    uri = (match.BUILD / "data/catalog.sqlite").resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        for (blob,) in db.execute("SELECT data FROM cards"):
            z = json.loads(blob)
            if z["id"] in seen:
                text = re.sub(r"<[^>]*>|\[x\]|[#$]", "", z.get("text") or "").replace(
                    "\n", " "
                )
                cards[z["id"]] = [z.get("name") or z["id"], text, z.get("cost")]
    assert seen == set(cards)
    return {"games": games, "cards": cards}


def main():
    assert match.engine_hashes() == FROZEN["engine"]
    with (WORK / "bridge.log").open("a", encoding="utf-8") as log:
        engine = match.Engine(match.RUN, log)
        try:
            data = build(engine)
        finally:
            engine.close()

    def read(name):
        return (HERE / name).read_text(encoding="utf-8-sig")

    payload = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).replace("</", "<\\/")
    html = (
        read("board.tmpl")
        .replace("__STYLE__", read("board.css"))
        .replace("__SPRITES__", read("symbols.js"))
        .replace("__CODE__", read("board.js"))
        .replace("__DATA__", payload)
    )
    dest = WORK / "replay.html"
    dest.write_bytes(html.encode("utf8"))
    print("22 verified routes / 1321 steps", dest)


if __name__ == "__main__":
    main()
