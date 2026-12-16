#!/usr/bin/env python3
"""Unit and offline integration tests for `fasterstone_replay_import.py`."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

SWISS_DIR = Path(__file__).resolve().parent
if str(SWISS_DIR) not in sys.path:
    sys.path.insert(0, str(SWISS_DIR))

from fasterstone_replay_import import (  # noqa: E402
    DEFAULT_DEMO_XML,
    DEFAULT_EXPERIMENT_DLL,
    ReplayExportClient,
    aggregate_audit_reports,
    build_human_action_dto,
    compute_match_group_seed,
    extract_game_outcome,
    extract_known_deck,
    load_ssr_from_xml,
    process_replay,
)
from hearthpilot_adapter import normalize_hero_power_id  # noqa: E402


class TestReplayImportHelpers(unittest.TestCase):
    def test_hero_power_skin_normalization(self) -> None:
        self.assertEqual(normalize_hero_power_id("HERO_10cbp"), "HERO_10bp")
        self.assertEqual(normalize_hero_power_id("HERO_02fbp"), "CS2_049")
        self.assertEqual(normalize_hero_power_id("HERO_01aabp"), "CS2_102")
        self.assertEqual(normalize_hero_power_id("HERO_07agbp"), "CS2_056")
        self.assertEqual(normalize_hero_power_id("HERO_11cbp"), "HERO_11bp")
        self.assertEqual(normalize_hero_power_id("HERO_06bp2"), "HERO_06bp2")
        self.assertEqual(normalize_hero_power_id("HERO_06fbp2"), "HERO_06bp2")
        # Death Knight 1/1 Ghoul token must NOT be rewritten
        self.assertEqual(normalize_hero_power_id("HERO_11bpt"), "HERO_11bpt")

    def test_compute_match_group_seed_split_invariants(self) -> None:
        seen_splits = set()
        for i in range(60):
            mgid = f"match-group-{i}"
            seed, split = compute_match_group_seed(mgid, holdout_mod=10)
            self.assertEqual((seed, split), compute_match_group_seed(mgid, holdout_mod=10))
            seen_splits.add(split)
            if split == "val":
                self.assertEqual(seed % 20, 0)
                self.assertEqual(seed % 10, 0)
            else:
                self.assertEqual(split, "train")
                self.assertNotEqual(seed % 10, 0)
                self.assertNotEqual(seed % 20, 0)
        self.assertEqual(seen_splits, {"train", "val"})

    def test_extract_game_outcome_won_lost_tied_unknown(self) -> None:
        art_p2_win = {
            "source": {"decisionPlayerId": 2},
            "events": [
                {
                    "op": "create_game",
                    "players": [{"entity": 2, "playerId": 1}, {"entity": 3, "playerId": 2}],
                },
                {"op": "tag_change", "entity": 2, "tag": 17, "value": 5},
                {"op": "tag_change", "entity": 3, "tag": 17, "value": 4},
            ],
        }
        winner, obs, mapping = extract_game_outcome(art_p2_win)
        self.assertEqual(winner, 2)
        self.assertEqual(obs, 2)
        self.assertEqual(mapping, {2: 1, 3: 2})

        art_tie = {
            "source": {"decisionPlayerId": 1},
            "events": [
                {"op": "tag_change", "entity": 2, "tag": 17, "value": 6},
                {"op": "tag_change", "entity": 3, "tag": 17, "value": 6},
            ],
        }
        self.assertEqual(extract_game_outcome(art_tie)[:2], (0, 1))

        art_unknown = {"source": {}, "events": []}
        self.assertEqual(extract_game_outcome(art_unknown)[:2], (-1, 0))

    def test_extract_known_deck(self) -> None:
        art = {
            "recordedDeck": [
                {"cardId": "BE_283", "count": 2},
                {"cardId": "GAME_005", "count": 1},
                {"cardId": "", "count": 1},
                {"cardId": "TLC_100", "count": 0},
            ]
        }
        self.assertEqual(
            extract_known_deck(art),
            [{"id": "BE_283", "count": 2}, {"id": "GAME_005", "count": 1}],
        )

    def test_build_human_action_dto_variants(self) -> None:
        view = {
            "context": {
                "players": [
                    {"side": "self", "hero": "e1", "power": "e2"},
                    {"side": "opponent", "hero": "e3"},
                ],
                "entities": [
                    {"ref": "e1", "id": "HERO_10c", "type": "HERO"},
                    {"ref": "e2", "id": "HERO_10cbp", "type": "HERO_POWER"},
                    {"ref": "e3", "id": "HERO_01", "type": "HERO"},
                    {"ref": "e4", "id": "TLC_100t2", "type": "LOCATION"},
                    {"ref": "e5", "id": "BE_013", "type": "MINION"},
                ],
            },
            "legal_actions": [],
        }
        id_to_ref = {101: "e1", 102: "e2", 103: "e3", 104: "e4", 105: "e5"}

        hp = build_human_action_dto(view, {"kind": "hero_power", "source": "e2", "target": None}, id_to_ref)
        self.assertEqual(hp["Type"], "HERO_POWER")
        self.assertEqual(hp["Source"], "HERO_10bp")
        self.assertEqual(hp["SourceEntityId"], 102)

        hero_atk = build_human_action_dto(view, {"kind": "attack", "source": "e1", "target": "e3"}, id_to_ref)
        self.assertEqual(hero_atk["Type"], "HERO_ATTACK")
        self.assertEqual(hero_atk["Source"], "__OWN_HERO__")
        self.assertEqual(hero_atk["Target"], "__ENEMY_HERO__")

        loc = build_human_action_dto(view, {"kind": "activate", "source": "e4", "target": "e3"}, id_to_ref)
        self.assertEqual(loc["Type"], "ACTIVATE_LOCATION")
        self.assertEqual(loc["Source"], "TLC_100t2")

        play_branch = build_human_action_dto(
            view,
            {"kind": "play", "source": "e5", "target": "e3", "placement": 2, "branch": 1},
            id_to_ref,
        )
        self.assertEqual(play_branch["Type"], "PLAY_CARD")
        self.assertEqual(play_branch["Position"], 2)
        self.assertEqual(play_branch["ChooseOne"], 2)

    def test_aggregate_audit_reports(self) -> None:
        reports = [
            {
                "replay_id": "r1",
                "split": "train",
                "provider": "hsreplay",
                "own_class": "DEMONHUNTER",
                "winner_seat": 2,
                "has_recorded_deck": True,
                "total_decisions": 10,
                "upstream_status_counts": {"normal:aligned": 8, "normal:limited": 2},
                "upstream_issue_counts": {"target_legality_metadata_missing": 2},
                "tiers": {
                    "aligned_normal": {
                        "total": 8,
                        "match_kinds": {"exact_match": 7, "illegal_in_fasterstone": 1},
                        "reject_reasons": {"mana_insufficient": 1},
                        "apply_tested": 7,
                        "apply_ok": 7,
                        "apply_errors": {},
                        "bridge_errors": 0,
                    },
                    "limited_normal": {
                        "total": 2,
                        "match_kinds": {"exact_match": 2},
                        "reject_reasons": {},
                        "apply_tested": 2,
                        "apply_ok": 1,
                        "apply_errors": {"Exception": 1},
                        "bridge_errors": 0,
                    },
                    "choice_and_mulligan": {"total": 1, "match_kinds": {"mulligan_checked": 1}},
                },
                "exported_game": True,
                "exported_steps": 7,
                "exported_eots": 3,
                "unimplemented_cards": {"SCH_232": 2},
                "failure_examples": [],
            }
        ]
        agg = aggregate_audit_reports(reports)
        self.assertEqual(agg["corpus"]["exported_replays"], 1)
        self.assertAlmostEqual(agg["fasterstone_normal_steps"]["aligned_normal"]["raw_legal_rate"], 7 / 8, places=5)
        self.assertAlmostEqual(agg["fasterstone_normal_steps"]["combined_normal"]["raw_legal_rate"], 9 / 10, places=5)
        self.assertAlmostEqual(agg["fasterstone_normal_steps"]["combined_normal"]["apply_ok_rate"], 8 / 9, places=5)
        self.assertEqual(agg["unique_unimplemented_cards"], 1)


@unittest.skipUnless(
    DEFAULT_EXPERIMENT_DLL.is_file() and DEFAULT_DEMO_XML.is_file(),
    "Requires built Experiment.dll and offline sample real-match.xml",
)
class TestOfflineDemoEndToEnd(unittest.TestCase):
    def test_demo_real_match_roundtrip(self) -> None:
        artifact, rid = load_ssr_from_xml(DEFAULT_DEMO_XML)
        with ReplayExportClient() as client:
            self.assertTrue(client.ping())
            game, rep = process_replay(artifact, rid, client, include_limited_normal=True, verify_apply=True)

        self.assertIsNotNone(game)
        assert game is not None
        self.assertEqual(rep["tiers"]["aligned_normal"]["total"], 20)
        self.assertEqual(rep["tiers"]["aligned_normal"]["match_kinds"].get("exact_match"), 20)
        self.assertEqual(rep["tiers"]["aligned_normal"]["apply_ok"], 20)
        self.assertEqual(rep["tiers"]["limited_normal"]["total"], 22)
        self.assertEqual(rep["tiers"]["limited_normal"]["match_kinds"].get("illegal_in_fasterstone", 0), 0)
        self.assertEqual(rep["tiers"]["limited_normal"]["apply_ok"], 22)
        self.assertIn(game["Winner"], (0, 1, 2))
        self.assertEqual(len(game["Steps"]), 20)
        self.assertGreaterEqual(len(game["EotSamples"]), 1)
        self.assertEqual(len(game["Turn0Samples"]), 1)
        for step in game["Steps"]:
            self.assertEqual(step["Seat"], game["Seat"])
            self.assertEqual(step["EventCursor"], 0)
            self.assertIn("State", step)
            self.assertIn("Actions", step)
            self.assertGreaterEqual(step["ChosenIdx"], 0)
            self.assertLess(step["ChosenIdx"], len(step["Actions"]))
        # Must round-trip through JSON cleanly
        roundtripped = json.loads(json.dumps(game, ensure_ascii=False))
        self.assertEqual(roundtripped["Seed"], game["Seed"])


if __name__ == "__main__":
    unittest.main()
