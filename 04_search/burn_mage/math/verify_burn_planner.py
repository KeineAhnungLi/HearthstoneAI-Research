"""Compare the projection planner against synthetic SoloStone 37.2.2 scenarios."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

from burn_planner import choose_burn_action, make_solo_stone_certifier, plan_burn, RULESET

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "repair-1212" / "v3722r302"
sys.path.insert(0, str(BUILD / "hearthstone" / "solostone"))
from ai_contract import EngineSession


class Probe:
    def __enter__(self):
        dotnet = BUILD / ".research/dotnet-10.0.402/dotnet.exe"
        with (HERE / "bridge-stderr.log").open("w", encoding="utf-8") as err:
            self.process = subprocess.Popen(
                [str(dotnet), str(BUILD / "bridge/Bridge.dll")], cwd=HERE,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                text=True, encoding="utf-8", bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return self

    def __exit__(self, *_):
        self.process.terminate()
        self.process.communicate(timeout=10)

    def send(self, payload):
        self.process.stdin.write(json.dumps(payload) + "\n")
        self.process.stdin.flush()
        result = json.loads(self.process.stdout.readline())
        if not result.get("ok"):
            raise ValueError(result["error"])
        return result["state"]


def checkpoint(hand=(), *, mana=3, max_mana=None, enemy_health=30, armor=0, friends=(),
               foes=(), deck=("CS2_182",) * 5, foreign=(), overload=0, enemy_secrets=(), power_used=False,
               enemy_deck=("CS2_182",) * 3):
    crystal = mana if max_mana is None else max_mana
    rows = [
        {"entity": 1, "cardId": "", "tags": {"202": 1, "20": 7}},
        {"entity": 2, "cardId": "", "tags": {
            "202": 2, "50": 1, "23": 1, "26": crystal, "25": crystal - mana,
            "27": 10, "176": 10, "296": overload,
        }},
        {"entity": 3, "cardId": "", "tags": {"202": 2, "50": 2, "26": crystal, "25": 0, "27": 12, "176": 10}},
    ]

    def add(eid, cid, owner, zone, tags=None, initial=0):
        rows.append(dict(entity=eid, cardId=cid, hidden=False, initialDeckOwner=initial,
                         tags={"50": owner, "49": zone, **(tags or {})}))

    add(10, "HERO_08", 1, 1, {"202": 3, "199": 4, "45": 30, "44": 0})
    add(11, "CS2_034", 1, 1, {"202": 10, "199": 4, "48": 2, "43": int(power_used)})
    add(12, "HERO_01", 2, 1, {"202": 3, "199": 10, "45": 30, "44": 30 - enemy_health, "292": armor})
    add(13, "CS2_102", 2, 1, {"202": 10, "199": 10, "48": 2})
    for index, cid in enumerate(hand):
        add(20 + index, cid, 1, 3, {"263": index + 1}, 0 if index in foreign else 1)
    for index, cid in enumerate(deck):
        add(40 + index, cid, 1, 2, {"263": index + 1}, 1)
    for index, cid in enumerate(enemy_deck):
        add(50 + index, cid, 2, 2, {"263": index + 1}, 2)
    for owner, group, base in ((1, friends, 60), (2, foes, 70)):
        for index, item in enumerate(group):
            cid, extra = (item, {}) if isinstance(item, str) else item
            add(base + index, cid, owner, 1, {"263": index + 1, **extra}, owner)
    for index, cid in enumerate(enemy_secrets):
        add(80 + index, cid, 2, 7, {"263": index + 1}, 2)
    return {"entities": rows, "blockDepth": 0, "initialDeckMembershipVerified": True,
            "initialDeckMembershipPlayer": 1}


def start(bridge, hand=(), *, seed=1119, **params):
    bridge.send({"command": "ai_restore", "checkpoint": checkpoint(hand, **params), "seed": seed})
    session = EngineSession(bridge)
    obs = session.observe()
    assert obs["input"]["context"]["ruleset"] == RULESET
    assert not obs["turn_layer"]["context_limitations"], obs["turn_layer"]
    return session, obs


def action_index(obs, cid=None, *, target=None, zone=None, kind="play"):
    inp = obs["input"]
    entities = {card["ref"]: card for card in inp["context"]["entities"]}
    actions = []
    for index, action in enumerate(inp["legal_actions"]):
        actual_card = entities.get(action.get("source"), {}).get("id")
        actual_target = entities.get(action.get("target"), {})
        if (actual_card == cid and action["kind"] == kind
                and actual_target.get("id") == target
                and (zone is None or actual_target.get("zone") == zone)):
            actions.append(index)
    assert actions, (cid, target, kind, inp)
    return actions[0]


def act(session, obs, cid=None, **kwargs):
    i = action_index(obs, cid, **kwargs)
    return session.step(obs["turn_layer"]["handles"][i], include_delta=False)["next"]


def health(session):
    target = session.raw["players"][1]["hero"]
    return target["health"] + target["armor"]


def assert_range(result, lower, upper, key="current_turn", index=None):
    row = result[key] if index is None else result[key]["by_root_action"][index]
    actual = tuple(row[bound]["net_face_damage"] for bound in ("lower", "upper"))
    assert actual == (lower, upper), (actual, (lower, upper), row["lower"], row["upper"], result["limits"])
    return row


def verify(bridge):
    records = []

    def record(name, **details):
        records.append(dict(case=name, **details))
        print(json.dumps(records[-1], ensure_ascii=False), flush=True)

    session, obs = start(bridge, ["CATA_458", "TIME_855"], mana=7, enemy_health=4, power_used=True)
    result = plan_burn(obs)
    row = assert_range(result, 4, 4)
    assert [step["card"] for step in row["lower"]["steps"]] == ["CATA_458", "TIME_855"]
    baseline = action_index(obs, "TIME_855", target="HERO_01")
    assert choose_burn_action(obs, baseline)[0] == baseline
    selected, audit = choose_burn_action(obs, baseline, turns=1, certify=make_solo_stone_certifier(session, obs))
    assert selected != baseline and audit["decision_source"] == "burn_lethal_certified", audit
    assert session.raw == bridge.send({"command": "ai_state"})
    obs = act(session, obs, "CATA_458")
    act(session, obs, "TIME_855", target="HERO_01")
    assert health(session) == 0
    record("kalec_enchantment_and_certified_bc_override", projected=4, engine=4)

    session, obs = start(bridge, ["END_022", "CORE_SW_108", "EX1_277"], mana=3, enemy_health=5)
    row = assert_range(plan_burn(obs, turns=1), 5, 5)
    assert [step["card"] for step in row["lower"]["steps"]] == ["END_022", "CORE_SW_108", "EX1_277"]
    obs = act(session, obs, "END_022")
    obs = act(session, obs, "CORE_SW_108", target="END_022")
    act(session, obs, "EX1_277")
    assert health(session) == 0
    record("seer_self_damage_then_missiles", projected=5, engine=5)

    session, obs = start(bridge, ["JAIL_312", "TLC_364"], mana=4, power_used=True)
    row = assert_range(plan_burn(obs, turns=1), 9, 9)
    assert [step["card"] for step in row["lower"]["steps"][:2]] == ["JAIL_312", "TLC_364"]
    before = plan_burn(obs, turns=1, known_original_refs=obs["input"]["context"]["players"][0]["hand"])[
        "current_turn"]["by_root_action"][action_index(obs, "TLC_364")]
    assert before["upper"]["net_face_damage"] == 0
    obs = act(session, obs, "JAIL_312")
    obs = act(session, obs, "TLC_364")
    for _ in range(3):
        obs = act(session, obs, "EX1_277")
    assert health(session) == 21
    record("generate_before_waygate", projected=9, engine=9, wrong_order=0)

    session, obs = start(bridge, ["EX1_277"], mana=1, foes=[("CS2_182", {"45": 1})])
    row = assert_range(plan_burn(obs, turns=1), 2, 3)
    assert row["search_complete"]
    empirical = set()
    for seed in range(7):
        session, obs = start(bridge, ["EX1_277"], mana=1, foes=[("CS2_182", {"45": 1})], seed=seed)
        act(session, obs, "EX1_277")
        empirical.add(30 - health(session))
    assert empirical == {2, 3}, empirical
    record("missiles_remove_fallen_minion_from_later_hits", projected=[2, 3], observed=sorted(empirical))

    params = dict(mana=3, foes=["CS2_182", "CS2_182", "CS2_182"], enemy_health=30)
    session, obs = start(bridge, ["TIME_855"], **params)
    face = action_index(obs, "TIME_855", target="HERO_01")
    minion = action_index(obs, "TIME_855", target="CS2_182")
    result = plan_burn(obs, turns=1)
    assert_range(result, 3, 3, index=face)
    assert_range(result, 0, 2, index=minion)
    empirical = set()
    for seed in range(10):
        session, obs = start(bridge, ["TIME_855"], seed=seed, **params)
        act(session, obs, "TIME_855", target="CS2_182")
        empirical.add(30 - health(session))
    assert empirical == {0, 2}, empirical
    record("barrage_excludes_target_and_selects_without_replacement", face=[3, 3], minion=[0, 2],
           observed=sorted(empirical))

    session, obs = start(bridge, ["CATA_489t", "GAME_005", "CATA_489t2"], mana=3, enemy_health=6)
    row = assert_range(plan_burn(obs, turns=1), 6, 6)
    assert [step["card"] for step in row["lower"]["steps"]] == ["GAME_005", "CATA_489"]
    obs = act(session, obs, "GAME_005")
    act(session, obs, "CATA_489", target="HERO_01")
    assert health(session) == 0
    record("shatter_recombines_on_middle_card_leaving_hand", projected=6, engine=6)

    session, obs = start(bridge, ["FIR_910", "CORE_SW_108"], mana=3, enemy_health=6)
    assert_range(plan_burn(obs, turns=1), 6, 6)
    act(session, obs, "FIR_910", target="HERO_01")
    assert health(session) == 0
    session, obs = start(bridge, ["FIR_910", "CATA_485"], mana=3, enemy_health=6)
    assert_range(plan_burn(obs, turns=1), 3, 3)
    act(session, obs, "FIR_910", target="HERO_01")
    assert health(session) == 3
    record("scorching_winds_requires_held_fire_spell", with_fire=6, without_fire=3)

    session, obs = start(bridge, ["CATA_458", "CATA_485", "TIME_855", "GAME_005"], mana=4, enemy_health=8)
    result = plan_burn(obs)
    assert_range(result, 5, 5)
    row = assert_range(result, 8, 8, "horizon")
    steps = row["lower"]["steps"]
    assert row["lower"]["lethal_turn_offset"] == 1
    assert steps[0]["card"] == "CATA_458" and steps[0]["turn_offset"] == 0
    assert any(step["kind"] == "end_turn" for step in steps)
    assert row["lower"]["ignored_hidden_draws"] == 1
    coin_index = action_index(obs, "GAME_005")
    assert choose_burn_action(obs, coin_index, certify=lambda _: True)[0] == coin_index
    alt = copy.deepcopy(obs)
    alt["input"]["context"]["hidden_deck_order"] = ["unexpected_internal_card"]
    assert plan_burn(alt) == result
    _, permuted = start(bridge, ["CATA_458", "CATA_485", "TIME_855", "GAME_005"], mana=4, enemy_health=8,
                        deck=("CORE_CS2_029", "BE_251", "EX1_277", "GAME_005", "CATA_458"))
    assert plan_burn(permuted) == result
    session, obs = start(bridge, ["CATA_458", "CATA_485", "TIME_855", "GAME_005"], mana=4, enemy_health=8)
    obs = act(session, obs, "CATA_458")
    obs = act(session, obs, kind="end_turn")
    obs = act(session, obs, kind="end_turn")
    obs = act(session, obs, "GAME_005")
    obs = act(session, obs, "CS2_034", target="HERO_01", kind="hero_power")
    obs = act(session, obs, "TIME_855", target="HERO_01")
    act(session, obs, "CATA_485", target="HERO_01")
    assert health(session) == 0
    record("cross_turn_preserves_visible_kalec_buff_without_using_deck_order", now=5, next_turn=8, engine=8)

    session, obs = start(bridge, ["CATA_EVENT_401", "EX1_277", "EX1_277"], mana=2, enemy_health=8)
    result = plan_burn(obs)
    assert_range(result, 6, 6)
    row = assert_range(result, 8, 8, "horizon")
    steps = row["lower"]["steps"]
    assert steps[0]["kind"] == "prepare" and steps[0]["mana_after"] == 0, steps
    assert [step["card"] for step in steps if step["kind"] == "play"] == ["CATA_EVENT_401", "EX1_277", "EX1_277"]
    obs = act(session, obs, "CATA_EVENT_401", kind="prepare")
    obs = act(session, obs, kind="end_turn")
    obs = act(session, obs, kind="end_turn")
    obs = act(session, obs, "CATA_EVENT_401")
    obs = act(session, obs, "EX1_277")
    act(session, obs, "EX1_277")
    assert health(session) == 0
    record("prepare_then_save_burn_for_next_turn", now=6, next_turn=8, engine=8)

    for cid in ("BE_EVENT_101", "BE_270", "CS2_023", "FIR_911"):
        session, obs = start(bridge, [cid], mana=6)
        baseline = action_index(obs, cid)
        selected, audit = choose_burn_action(obs, baseline, turns=1, certify=lambda _: True)
        assert selected == baseline and "unknown_draw_or_choice" in audit["limits"], audit
    session, obs = start(bridge, mana=6, friends=["BE_251"])
    baseline = action_index(obs, "BE_251", kind="activate")
    selected, audit = choose_burn_action(obs, baseline, turns=1, certify=lambda _: True)
    assert selected == baseline and "unknown_draw_or_choice" in audit["limits"], audit
    record("unknown_draw_and_choice_leave_base_action", cases=5)

    session, obs = start(bridge, ["CATA_458", "TIME_855"], mana=7, enemy_health=4, power_used=True,
                         enemy_secrets=["EX1_287"])
    baseline = action_index(obs, "TIME_855", target="HERO_01")
    selected, audit = choose_burn_action(obs, baseline, turns=1, certify=make_solo_stone_certifier(session, obs))
    assert selected == baseline and "active_secrets_or_objectives" in audit["limits"]
    record("active_enemy_secret_prevents_live_override", selected="bc")
    session, obs = start(bridge, ["CORE_CS2_029"], mana=4, enemy_health=5, armor=2)
    row = assert_range(plan_burn(obs, turns=1), 6, 6)
    assert row["lower"]["lethal_turn_offset"] is None
    act(session, obs, "CORE_CS2_029", target="HERO_01")
    assert health(session) == 1
    record("hero_armor_in_effective_health", damage=6, remaining=1)

    session, obs = start(bridge, ["EX1_277"], mana=1, foes=[("CS2_182", {"45": 1})])
    result = plan_burn(obs, turns=1, max_random_states=1)
    assert not result["current_turn"]["search_complete"] and "random_state_budget" in result["limits"]
    record("chance_budget_marks_unsearched_damage", fallback=True)
    session, obs = start(bridge, ["CORE_EX1_012", "CORE_CS2_024"], mana=4, power_used=True)
    row = assert_range(plan_burn(obs, turns=1), 4, 4)
    assert row["lower"]["steps"][-1]["frozen_target"] == "@opponent"
    obs = act(session, obs, "CORE_EX1_012")
    act(session, obs, "CORE_CS2_024", target="HERO_01")
    assert health(session) == 26 and session.raw["players"][1]["hero"]["frozen"]
    session, obs = start(bridge, ["CORE_CS2_024"], mana=2, foes=[("CS2_182", {"194": 1})])
    index = action_index(obs, "CORE_CS2_024", target="CS2_182")
    row = assert_range(plan_burn(obs, turns=1), 0, 0, index=index)
    assert row["lower"]["steps"][0]["frozen_target"] == row["lower"]["steps"][0]["target"]
    act(session, obs, "CORE_CS2_024", target="CS2_182")
    target = session.raw["players"][1]["field"][0]
    assert target["frozen"] and not target["shield"] and target["health"] == 5, target
    record("frostbolt_spellpower_face_and_shielded_minion_freeze", face=4, shielded_minion_damage=0)

    session, obs = start(bridge, ["CORE_BAR_541", "TIME_855"], mana=5, enemy_health=3, power_used=True)
    orb = action_index(obs, "CORE_BAR_541", target="HERO_01")
    result = plan_burn(obs, turns=1)
    row = assert_range(result, 2, 2, index=orb)
    assert row["lower"]["pending_choice"] and "discover_choice_required" in result["limits"]
    before = session.raw["players"][0]["deck"]
    obs = act(session, obs, "CORE_BAR_541", target="HERO_01")
    assert session.raw["players"][0]["deck"] == before and health(session) == 1
    assert obs["input"]["context"]["phase"] == "choice"
    session, obs = start(bridge, ["CORE_BAR_541"], mana=2, enemy_health=2, power_used=True)
    row = assert_range(plan_burn(obs, turns=1), 2, 2)
    assert row["lower"]["lethal_turn_offset"] == 0 and not row["lower"]["pending_choice"]
    act(session, obs, "CORE_BAR_541", target="HERO_01")
    assert session.raw["over"] and session.raw["choice"] is None
    record("runed_orb_has_damage_then_discover_without_deck_draw", damage=2, deck_unchanged=True,
           lethal_skips_choice=True)
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=HERE / "verification.json")
    args = parser.parse_args()
    with Probe() as probe:
        records = verify(probe)
    args.output.write_text(json.dumps({"ruleset": RULESET, "cases": records}, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
