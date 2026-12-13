"""Engine-facing checks for the public-information tactical horizon."""
import copy
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "math")]
from tactics.horizon import forecast
from verify_burn_planner import BUILD, Probe, act, action_index, health, start


class _ReadOnlyProbe(Probe):
    def __enter__(self):
        dotnet = BUILD / ".research/dotnet-10.0.402/dotnet.exe"
        self.process = subprocess.Popen(
            [str(dotnet), str(BUILD / "bridge/Bridge.dll")], cwd=ROOT / "tactics",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return self


class HorizonEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = _ReadOnlyProbe()
        cls.bridge = cls.probe.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.probe.__exit__()

    def test_public_input_and_uniform_composition(self):
        results = []
        for deck in [("CORE_CS2_029", "CS2_182", "CS2_182"),
                     ("CS2_182", "CS2_182", "CORE_CS2_029")]:
            _, obs = start(self.bridge, [], mana=3, enemy_health=6, deck=deck, power_used=True)
            public_before = copy.deepcopy(obs)
            model = forecast(obs, remaining_deck={"CORE_CS2_029": 1, "CS2_182": 2})
            self.assertEqual(model["now"]["lethal_probability"], 0)
            self.assertAlmostEqual(model["next"]["lethal_by_next_probability"], 1 / 3, places=7)
            self.assertEqual(model["known_hand_only"][model["index"]]["next"]["lethal_by_next_probability"], 0)
            self.assertEqual(obs, public_before)
            json.dumps(model)
            results.append(model)
        self.assertEqual(*results)

    def test_missiles_lethal_now_and_next_are_separate(self):
        _, obs = start(self.bridge, ["EX1_277"], mana=1, enemy_health=3,
                       foes=[("CS2_182", {"45": 1})], power_used=True)
        idx = action_index(obs, "EX1_277")
        row = forecast(obs, base_index=idx)["base"]
        self.assertAlmostEqual(row["now"]["lethal_probability"], 1 / 8)
        self.assertAlmostEqual(row["now"]["expected_damage"], 2 + 1 / 8)
        self.assertAlmostEqual(row["next"]["lethal_probability"], 7 / 8)
        self.assertEqual(row["next"]["lethal_by_next_probability"], 1)

    def test_scorch_discard_probability_can_change_best_burst(self):
        _, obs = start(self.bridge, ["FIR_910", "CORE_SW_108", "CORE_CS2_029"],
                       mana=3, enemy_health=12, power_used=True)
        idx = action_index(obs, "FIR_910", target="HERO_01")
        result = forecast(obs, base_index=idx)
        self.assertEqual(result["base"]["now"]["expected_damage"], 6)
        self.assertEqual(result["base"]["next"]["lethal_by_next_probability"], 0.5)
        self.assertIn("uniform_scorch_discard_among_known_fire_spells", result["chance_models_used"])

    def test_scorch_uses_printed_fire_school_even_when_discard_is_unmodeled(self):
        _, obs = start(self.bridge, ["FIR_910", "FIR_911"], mana=3,
                             enemy_health=6, power_used=True)
        idx = action_index(obs, "FIR_910", target="HERO_01")
        result = forecast(obs, base_index=idx)
        self.assertEqual(result["base"]["now"]["lethal_probability"], 1)

    def test_preparing_can_beat_spending_or_ending(self):
        session, obs = start(self.bridge, ["CATA_EVENT_401", "EX1_277", "EX1_277"],
                             mana=2, enemy_health=8)
        idx = action_index(obs, "EX1_277")
        result = forecast(obs, base_index=idx)
        self.assertEqual(result["reason"], "setup_before_burst")
        self.assertEqual(result["index"], action_index(obs, "CATA_EVENT_401", kind="prepare"))
        self.assertEqual(result["next"]["lethal_by_next_probability"], 1)
        self.assertEqual(result["base"]["next"]["lethal_by_next_probability"], 0)
        self.assertEqual(result["hold"]["next"]["lethal_by_next_probability"], 0)
        obs = act(session, obs, "CATA_EVENT_401", kind="prepare")
        obs = act(session, obs, kind="end_turn")
        obs = act(session, obs, kind="end_turn")
        obs = act(session, obs, "CATA_EVENT_401")
        obs = act(session, obs, "EX1_277")
        act(session, obs, "EX1_277")
        self.assertEqual(health(session), 0)

    def test_hold_fireball_to_pay_with_next_crystal(self):
        _, obs = start(self.bridge, ["CORE_CS2_029"], mana=3,
                       enemy_health=6, power_used=True)
        result = forecast(obs)
        self.assertEqual(result["reason"], "hold_for_next_turn")
        self.assertEqual(result["now"]["expected_damage"], 0)
        self.assertEqual(result["next"]["lethal_by_next_probability"], 1)

    def test_kalec_buffs_an_explicit_uniform_draw(self):
        session, obs = start(self.bridge, ["CATA_458"], mana=4, enemy_health=7,
                             power_used=True, deck=("CORE_CS2_029",))
        idx = action_index(obs, "CATA_458")
        result = forecast(obs, remaining_deck={"CORE_CS2_029": 1})
        self.assertEqual(result["index"], idx)
        self.assertEqual(result["next"]["lethal_by_next_probability"], 1)
        self.assertEqual(result["hold"]["next"]["lethal_by_next_probability"], 0)
        obs = act(session, obs, "CATA_458")
        obs = act(session, obs, kind="end_turn")
        obs = act(session, obs, kind="end_turn")
        act(session, obs, "CORE_CS2_029", target="HERO_01")
        self.assertEqual(health(session), 0)

    def test_only_exposed_zones_matter_and_shuffle_is_explicit(self):
        _, obs = start(self.bridge, ["CATA_485"], mana=1)
        expected = forecast(obs)
        altered = copy.deepcopy(obs)
        context = altered["input"]["context"]
        context["hidden_deck_order"] = ["CORE_CS2_029"] * 5
        context["entities"].extend([
            {"ref": "hidden1", "id": "CS2_029", "owner": "self", "zone": "deck"},
            {"ref": "hidden2", "id": "CS2_029", "owner": "opponent", "zone": "hand"},
        ])
        self.assertEqual(forecast(altered), expected)
        context["history"].append({"side": "self", "kind": "play", "card": "BE_250"})
        self.assertEqual(
            forecast(altered, remaining_deck={"CS2_029": 5})["draw"]["status"],
            "known_deck_reorder_disables_uniform_draw",
        )

    def test_budget_and_masks(self):
        _, obs = start(self.bridge, ["CORE_CS2_029", "FIR_910", "TIME_855", "EX1_277",
                                     "CATA_485", "CORE_BAR_541", "CATA_458", "CATA_EVENT_401"],
                       mana=8, foes=[("CS2_182", {"45": 2}), "CS2_182", "CS2_182"])
        baseline = action_index(obs, "CORE_CS2_029", target="HERO_01")
        obs["input"]["legal_mask"][baseline] = False
        result = forecast(obs, budget=20, base_index=baseline)
        self.assertNotIn(baseline, result["by_action"])
        self.assertLessEqual(result["nodes"], 20)
        self.assertFalse(result["complete_within_scope"])
        t = perf_counter()
        for _ in range(5):
            forecast(obs)
        print("default budget mean ms on 8-card fixture:", round(200 * (perf_counter() - t), 2))


if __name__ == "__main__":
    unittest.main()
