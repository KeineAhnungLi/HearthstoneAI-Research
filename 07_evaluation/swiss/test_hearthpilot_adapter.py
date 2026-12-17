"""Unit tests for the HearthPilot cross-repository adapter."""
from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

SWISS = Path(__file__).resolve().parent
if str(SWISS) not in sys.path:
    sys.path.insert(0, str(SWISS))

import hearthpilot_adapter as hp


def _sample_action_view():
    return {
        "context": {
            "turn": 5,
            "phase": "action",
            "activeSide": "self",
            "knownDeck": [
                {"id": "BE_013", "count": 1},
                {"id": "CORE_EX1_169", "count": 2},
                {"id": "BE_014", "count": 2},
                {"id": "TIME_701", "count": 2},
            ],
            "players": [
                {
                    "side": "self",
                    "mana": 6,
                    "maxMana": 5,
                    "deck": 4,
                    "handCount": 3,
                    "secretCount": 0,
                    "corpses": 0,
                    "overloadPending": 0,
                    "overloadLocked": 0,
                    "hero": "e0",
                    "power": "e1",
                    "weapon": "e2",
                    "field": ["e3", "e4"],
                    "hand": ["e5", "e6", "e7"],
                    "secrets": [],
                },
                {
                    "side": "opponent",
                    "mana": 4,
                    "maxMana": 4,
                    "deck": 20,
                    "handCount": 5,
                    "secretCount": 1,
                    "corpses": 2,
                    "overloadPending": 0,
                    "overloadLocked": 0,
                    "hero": "e8",
                    "power": "e9",
                    "weapon": None,
                    "field": ["e10"],
                },
            ],
            "entities": [
                {"ref": "e0", "id": "HERO_06", "type": "HERO", "zone": "hero", "owner": "self",
                 "health": 27, "maxHealth": 30, "damage": 3, "armor": 4, "atk": 2, "exhausted": False, "attacksThisTurn": 0},
                {"ref": "e1", "id": "HERO_06bp", "type": "HERO_POWER", "zone": "power", "owner": "self",
                 "cost": 2, "exhausted": False, "passive": False},
                {"ref": "e2", "id": "BE_349", "type": "WEAPON", "zone": "weapon", "owner": "self",
                 "atk": 2, "durability": 2, "damage": 0},
                {"ref": "e3", "id": "BE_014", "type": "MINION", "zone": "field", "owner": "self",
                 "cost": 4, "atk": 4, "health": 3, "maxHealth": 4, "damage": 1, "exhausted": False, "attacksThisTurn": 0, "taunt": True},
                {"ref": "e4", "id": "FIR_907", "type": "LOCATION", "zone": "field", "owner": "self",
                 "cost": 5, "durability": 2, "exhausted": False},
                {"ref": "e5", "id": "TIME_701", "type": "SPELL", "zone": "hand", "owner": "self", "cost": 1},
                {"ref": "e6", "id": "BE_014", "type": "MINION", "zone": "hand", "owner": "self", "cost": 4, "atk": 4, "health": 4},
                {"ref": "e7", "id": "GAME_005", "type": "SPELL", "zone": "hand", "owner": "self", "cost": 0},
                {"ref": "e8", "id": "HERO_10", "type": "HERO", "zone": "hero", "owner": "opponent",
                 "health": 25, "maxHealth": 30, "damage": 5, "armor": 0, "atk": 0, "exhausted": True, "attacksThisTurn": 0},
                {"ref": "e9", "id": "HERO_10bp", "type": "HERO_POWER", "zone": "power", "owner": "opponent",
                 "cost": 1, "exhausted": True, "passive": False},
                {"ref": "e10", "id": "BE_566", "type": "MINION", "zone": "field", "owner": "opponent",
                 "cost": 1, "atk": 1, "health": 2, "maxHealth": 2, "damage": 0, "exhausted": True, "attacksThisTurn": 0},
            ],
            "offers": [],
            "history": [
                {"turn": 1, "side": "self", "kind": "play", "card": "CORE_EX1_169"},
                {"turn": 2, "side": "opponent", "kind": "play", "card": "BE_566"},
            ],
        },
        "legal_actions": [
            {"kind": "end_turn", "source": None, "target": None, "placement": None, "branch": None, "selected": [], "key": "k0"},
            {"kind": "play", "source": "e5", "target": None, "placement": None, "branch": "TIME_701a", "selected": [], "key": "k1"},
            {"kind": "play", "source": "e5", "target": None, "placement": None, "branch": "TIME_701b", "selected": [], "key": "k2"},
            {"kind": "play", "source": "e6", "target": None, "placement": 0, "branch": None, "selected": [], "key": "k3"},
            {"kind": "play", "source": "e6", "target": None, "placement": 2, "branch": None, "selected": [], "key": "k4"},
            {"kind": "attack", "source": "e3", "target": "e10", "placement": None, "branch": None, "selected": [], "key": "k5"},
            {"kind": "attack", "source": "e0", "target": "e8", "placement": None, "branch": None, "selected": [], "key": "k6"},
            {"kind": "hero_power", "source": "e1", "target": None, "placement": None, "branch": None, "selected": [], "key": "k7"},
            {"kind": "activate", "source": "e4", "target": None, "placement": None, "branch": None, "selected": [], "key": "k8"},
        ],
        "legal_mask": [True] * 9,
    }


class TestHearthPilotAdapter(unittest.TestCase):
    def test_rejects_private_opponent_leak(self):
        view = _sample_action_view()
        view["context"]["entities"].append(
            {"ref": "e99", "id": "BE_013", "type": "MINION", "zone": "hand", "owner": "opponent"}
        )
        with self.assertRaises(ValueError):
            hp.assert_actor_visible_only(view)

    def test_build_advise_request_state_conversion(self):
        view = _sample_action_view()
        tracker = hp.PublicMatchTracker("克苏恩德", "druid", view["context"]["knownDeck"], "DECKCODE")
        tracker.observe_view(view)
        req, id_to_ref = hp.build_advisor_request(view, tracker)

        self.assertEqual(req["Type"], "advise")
        self.assertEqual(req["Turn"], 5)
        self.assertTrue(req["WeWentFirst"])
        self.assertTrue(req["OwnDeckStartedWithCthun"])
        self.assertEqual(req["OwnHero"]["Class"], "DRUID")
        self.assertEqual(req["EnemyHero"]["Class"], "DEMONHUNTER")
        # 6 remaining mana vs 5 base mana -> 0 used + 1 temp mana.
        self.assertEqual(req["OwnHero"]["BaseMana"], 5)
        self.assertEqual(req["OwnHero"]["UsedMana"], 0)
        self.assertEqual(req["OwnHero"]["TempMana"], 1)
        # Hero power normalized back to SabberStone card ID.
        self.assertEqual(req["OwnHero"]["HeroPowerId"], "CS2_017")
        self.assertEqual(req["OwnHero"]["Weapon"]["CardId"], "BE_349")
        self.assertEqual(req["EnemySecretCount"], 1)
        self.assertEqual(req["EnemyHandCount"], 5)
        self.assertEqual(req["EnemyDeckCount"], 20)
        self.assertEqual(len(req["OwnDeckRemaining"]), 4)
        self.assertEqual(req["OppPlayed"], ["BE_566"])
        # Minion health uses maxHealth + damage, location flagged as IsLocation.
        self.assertEqual(req["OwnBoard"][0]["Health"], 4)
        self.assertEqual(req["OwnBoard"][0]["Damage"], 1)
        self.assertTrue(req["OwnBoard"][1]["IsLocation"])
        self.assertEqual(req["OwnBoard"][1]["Health"], 2)
        # Entity ID round-trip is positive and unique.
        self.assertEqual(len(id_to_ref), len(set(id_to_ref.values())))
        self.assertTrue(all(eid > 0 for eid in id_to_ref))

    def test_map_advise_actions_exact_and_choose_one(self):
        view = _sample_action_view()
        tracker = hp.PublicMatchTracker("克苏恩德", "druid", view["context"]["knownDeck"])
        tracker.observe_view(view)
        _, id_to_ref = hp.build_advisor_request(view, tracker)
        ref_to_id = {v: k for k, v in id_to_ref.items()}

        # ChooseOne branch 2 on e5 -> index 2.
        res = hp.map_advisor_response(
            view,
            {"ok": True, "line": [{"type": "PLAY_CARD", "source": "TIME_701", "sourceEntityId": ref_to_id["e5"], "targetEntityId": 0, "chooseOne": 2, "position": -1}]},
            id_to_ref,
        )
        self.assertEqual(res.index, 2)
        self.assertIsNone(res.mismatch_kind)

        # Minion placement at slot 2 on e6 -> index 4.
        res = hp.map_advisor_response(
            view,
            {"ok": True, "line": [{"type": "PLAY_CARD", "source": "BE_014", "sourceEntityId": ref_to_id["e6"], "targetEntityId": 0, "chooseOne": 0, "position": 2}]},
            id_to_ref,
        )
        self.assertEqual(res.index, 4)
        self.assertIsNone(res.mismatch_kind)

        # Minion attack e3 -> e10 -> index 5.
        res = hp.map_advisor_response(
            view,
            {"ok": True, "line": [{"type": "MINION_ATTACK", "source": "BE_014", "sourceEntityId": ref_to_id["e3"], "target": "BE_566", "targetEntityId": ref_to_id["e10"]}]},
            id_to_ref,
        )
        self.assertEqual(res.index, 5)
        self.assertIsNone(res.mismatch_kind)

        # Hero attack -> enemy hero -> index 6.
        res = hp.map_advisor_response(
            view,
            {"ok": True, "line": [{"type": "HERO_ATTACK", "source": "__OWN_HERO__", "sourceEntityId": ref_to_id["e0"], "target": "__ENEMY_HERO__", "targetEntityId": ref_to_id["e8"]}]},
            id_to_ref,
        )
        self.assertEqual(res.index, 6)
        self.assertIsNone(res.mismatch_kind)

        # Location activate -> index 8.
        res = hp.map_advisor_response(
            view,
            {"ok": True, "line": [{"type": "USE_LOCATION", "source": "FIR_907", "sourceEntityId": ref_to_id["e4"], "targetEntityId": 0}]},
            id_to_ref,
        )
        self.assertEqual(res.index, 8)
        self.assertIsNone(res.mismatch_kind)

    def test_candidate_fallback_and_hard_fallback_are_explicitly_recorded(self):
        view = _sample_action_view()
        tracker = hp.PublicMatchTracker("克苏恩德", "druid", view["context"]["knownDeck"])
        tracker.observe_view(view)
        _, id_to_ref = hp.build_advisor_request(view, tracker)
        ref_to_id = {v: k for k, v in id_to_ref.items()}

        # line[0] is illegal (nonexistent card), candidate[0] is legal hero power.
        res = hp.map_advisor_response(
            view,
            {
                "ok": True,
                "line": [{"type": "PLAY_CARD", "source": "FAKE_999", "sourceEntityId": 999, "targetEntityId": 0}],
                "candidates": [
                    {"step": {"type": "HERO_POWER", "source": "CS2_017", "sourceEntityId": ref_to_id["e1"], "targetEntityId": 0}}
                ],
            },
            id_to_ref,
        )
        self.assertEqual(res.index, 7)
        self.assertEqual(res.mismatch_kind, "candidate_fallback")
        self.assertIn("FAKE_999", res.detail)

        # Neither line[0] nor candidates match on an active 6-mana turn -> hard_fallback rescues with safe play (BE_014, index 3).
        res2 = hp.map_advisor_response(
            view,
            {
                "ok": True,
                "line": [{"type": "PLAY_CARD", "source": "FAKE_999", "sourceEntityId": 999}],
                "candidates": [],
            },
            id_to_ref,
        )
        self.assertEqual(res2.index, 3)
        self.assertEqual(res2.mismatch_kind, "hard_fallback")

        # When only end_turn is legal, hard_fallback falls back to end_turn (index 0).
        end_only = copy.deepcopy(view)
        end_only["legal_actions"] = [view["legal_actions"][0]]
        end_only["legal_mask"] = [True]
        res3 = hp.map_advisor_response(
            end_only,
            {
                "ok": True,
                "line": [{"type": "PLAY_CARD", "source": "FAKE_999", "sourceEntityId": 999}],
                "candidates": [],
            },
            id_to_ref,
        )
        self.assertEqual(res3.index, 0)
        self.assertEqual(res3.mismatch_kind, "hard_fallback")

    def test_hard_fallback_redirects_same_source_attack_to_taunt(self):
        view = copy.deepcopy(_sample_action_view())
        # Enemy minion e10 has Taunt, so hero e0 can only attack e10 (not enemy hero e8).
        view["context"]["entities"][-1]["taunt"] = True
        view["legal_actions"] = [
            {"kind": "end_turn", "source": None, "target": None, "placement": None, "branch": None, "selected": [], "key": "k0"},
            {"kind": "attack", "source": "e0", "target": "e10", "placement": None, "branch": None, "selected": [], "key": "k_taunt"},
        ]
        view["legal_mask"] = [True, True]
        tracker = hp.PublicMatchTracker("寻罪克瞎", "demonhunter", view["context"]["knownDeck"])
        tracker.observe_view(view)
        _, id_to_ref = hp.build_advisor_request(view, tracker)
        ref_to_id = {v: k for k, v in id_to_ref.items()}

        res = hp.map_advisor_response(
            view,
            {
                "ok": True,
                "line": [{"type": "HERO_ATTACK", "source": "__OWN_HERO__", "sourceEntityId": ref_to_id["e0"], "target": "__ENEMY_HERO__", "targetEntityId": ref_to_id["e8"]}],
                "candidates": [],
            },
            id_to_ref,
        )
        self.assertEqual(res.index, 1)
        self.assertEqual(res.mismatch_kind, "hard_fallback")

    def test_infer_enemy_stealth_and_own_cant_attack_from_legal_actions(self):
        view = copy.deepcopy(_sample_action_view())
        # Add stealthed TIME_047 without a `stealth` tag (frozen Bridge.dll omits it), plus a 0-atk own minion and a cant-attack 4-atk own minion.
        view["context"]["entities"].extend([
            {"ref": "e11", "id": "TIME_047", "type": "MINION", "zone": "field", "owner": "opponent",
             "cost": 2, "atk": 3, "health": 2, "maxHealth": 2, "damage": 0, "exhausted": True, "attacksThisTurn": 0},
            {"ref": "e12", "id": "CORE_EX1_009", "type": "MINION", "zone": "field", "owner": "self",
             "cost": 1, "atk": 0, "health": 4, "maxHealth": 4, "damage": 0, "exhausted": False, "attacksThisTurn": 0},
            {"ref": "e13", "id": "CORE_EX1_045", "type": "MINION", "zone": "field", "owner": "self",
             "cost": 2, "atk": 4, "health": 5, "maxHealth": 5, "damage": 0, "exhausted": False, "attacksThisTurn": 0},
        ])
        view["context"]["players"][1]["field"].append("e11")
        view["context"]["players"][0]["field"].extend(["e12", "e13"])
        # Hero e0 can attack enemy hero e8 and e10, NOT e11 -> e11 must be inferred as Stealth.
        view["legal_actions"].append(
            {"kind": "attack", "source": "e0", "target": "e10", "placement": None, "branch": None, "selected": [], "key": "k_e0_e10"}
        )
        view["legal_mask"].append(True)

        tracker = hp.PublicMatchTracker("克苏恩德", "druid", view["context"]["knownDeck"])
        tracker.observe_view(view)
        req, _ = hp.build_advisor_request(view, tracker)

        enemy_by_cid = {b["CardId"]: b for b in req["EnemyBoard"]}
        self.assertTrue(enemy_by_cid["TIME_047"]["Stealth"])
        self.assertFalse(enemy_by_cid["BE_566"]["Stealth"])

        own_by_cid = {b["CardId"]: b for b in req["OwnBoard"]}
        self.assertFalse(own_by_cid["CORE_EX1_009"]["CantAttack"])
        self.assertTrue(own_by_cid["CORE_EX1_045"]["CantAttack"])

        # Same-turn persistence even after attackers are spent.
        step2 = copy.deepcopy(view)
        step2["legal_actions"] = [a for a in step2["legal_actions"] if a["kind"] != "attack"]
        step2["legal_mask"] = [True] * len(step2["legal_actions"])
        tracker.observe_view(step2)
        req2, _ = hp.build_advisor_request(step2, tracker)
        self.assertTrue({b["CardId"]: b for b in req2["EnemyBoard"]}["TIME_047"]["Stealth"])

        # Next turn clears inferred stealth until re-observed.
        next_turn = copy.deepcopy(step2)
        next_turn["context"]["turn"] = 7
        tracker.observe_view(next_turn)
        req3, _ = hp.build_advisor_request(next_turn, tracker)
        self.assertFalse({b["CardId"]: b for b in req3["EnemyBoard"]}["TIME_047"]["Stealth"])

    def test_hand_cant_play_fatigue_and_dormant_turns_sync(self):
        view = copy.deepcopy(_sample_action_view())
        # Add EDR_234 locked spell, unplayable affordable minion (without explicit effect), and a normal untargeted-blocked spell.
        view["context"]["entities"].extend([
            {"ref": "e20", "id": "CATA_565", "type": "MINION", "zone": "hand", "owner": "self", "cost": 5, "atk": 4, "health": 5,
             "effects": [{"id": "EDR_234e2", "name": "Locked"}]},
            {"ref": "e21", "id": "CORE_GIL_531", "type": "MINION", "zone": "hand", "owner": "self", "cost": 3, "atk": 3, "health": 4},
            {"ref": "e22", "id": "CORE_CS2_029", "type": "SPELL", "zone": "hand", "owner": "self", "cost": 4},
            {"ref": "e23", "id": "EDR_840t2", "type": "MINION", "zone": "field", "owner": "opponent",
             "cost": 3, "atk": 4, "health": 6, "maxHealth": 6, "damage": 0, "taunt": False, "dormant": True},
        ])
        view["context"]["players"][0]["hand"].extend(["e20", "e21", "e22"])
        view["context"]["players"][1]["field"].append("e23")

        tracker = hp.PublicMatchTracker("随从萨", "shaman", view["context"]["knownDeck"])
        tracker.observe_public_fatigue(4, 2)
        tracker.observe_view(view)
        req, _ = hp.build_advisor_request(view, tracker)

        # Fatigue synced from nextFatigue (4 -> 3, 2 -> 1).
        self.assertEqual(req["OwnHero"]["Fatigue"], 3)
        self.assertEqual(req["EnemyHero"]["Fatigue"], 1)

        # CantPlay + LockEnchantment synced without false positives on spells.
        hand_by_cid = {h["CardId"]: h for h in req["OwnHand"]}
        self.assertTrue(hand_by_cid["CATA_565"]["CantPlay"])
        self.assertEqual(hand_by_cid["CATA_565"]["LockEnchantment"], "EDR_234e2")
        self.assertTrue(hand_by_cid["CORE_GIL_531"]["CantPlay"])
        self.assertFalse(hand_by_cid["CORE_CS2_029"]["CantPlay"])
        self.assertFalse(hand_by_cid["BE_014"]["CantPlay"])

        # DormantTurns initialized to 3 for EDR_840t2, ticks down on next own turn, and clears when awake.
        enemy_by_cid = {b["CardId"]: b for b in req["EnemyBoard"]}
        self.assertEqual(enemy_by_cid["EDR_840t2"]["Dormant"], 1)
        self.assertEqual(enemy_by_cid["EDR_840t2"]["DormantTurns"], 3)

        t7 = copy.deepcopy(view)
        t7["context"]["turn"] = 7
        tracker.observe_view(t7)
        req_t7, _ = hp.build_advisor_request(t7, tracker)
        self.assertEqual({b["CardId"]: b for b in req_t7["EnemyBoard"]}["EDR_840t2"]["DormantTurns"], 2)

        t9 = copy.deepcopy(view)
        t9["context"]["turn"] = 9
        for ent in t9["context"]["entities"]:
            if ent["ref"] == "e23":
                ent["dormant"] = False
                ent["taunt"] = True
        tracker.observe_view(t9)
        req_t9, _ = hp.build_advisor_request(t9, tracker)
        awake = {b["CardId"]: b for b in req_t9["EnemyBoard"]}["EDR_840t2"]
        self.assertEqual(awake["Dormant"], 0)
        self.assertEqual(awake["DormantTurns"], 0)
        self.assertTrue(awake["Taunt"])

    def test_mulligan_and_choose_roundtrip(self):
        mull_view = {
            "context": {
                "turn": 0,
                "phase": "mulligan",
                "activeSide": "self",
                "knownDeck": [{"id": "BE_014", "count": 2}, {"id": "TIME_701", "count": 2}],
                "players": [
                    {"side": "self", "mana": 0, "maxMana": 0, "deck": 27, "handCount": 3, "secretCount": 0,
                     "hero": "e0", "power": "e1", "weapon": None, "field": [], "hand": ["e2", "e3", "e4"], "secrets": []},
                    {"side": "opponent", "mana": 0, "maxMana": 0, "deck": 26, "handCount": 4, "secretCount": 0,
                     "hero": "e5", "power": "e6", "weapon": None, "field": []},
                ],
                "entities": [
                    {"ref": "e0", "id": "HERO_06", "type": "HERO", "zone": "hero", "owner": "self", "health": 30, "maxHealth": 30},
                    {"ref": "e1", "id": "HERO_06bp", "type": "HERO_POWER", "zone": "power", "owner": "self", "cost": 2},
                    {"ref": "e2", "id": "BE_014", "type": "MINION", "zone": "hand", "owner": "self", "cost": 4},
                    {"ref": "e3", "id": "TIME_701", "type": "SPELL", "zone": "hand", "owner": "self", "cost": 1},
                    {"ref": "e4", "id": "BE_013", "type": "MINION", "zone": "hand", "owner": "self", "cost": 10},
                    {"ref": "e5", "id": "HERO_10", "type": "HERO", "zone": "hero", "owner": "opponent", "health": 30, "maxHealth": 30},
                    {"ref": "e6", "id": "HERO_10bp", "type": "HERO_POWER", "zone": "power", "owner": "opponent", "cost": 1},
                ],
                "offers": ["e2", "e3", "e4"],
                "history": [],
            },
            "legal_actions": [
                {"kind": "mulligan", "source": None, "target": None, "placement": None, "branch": None, "selected": [], "key": "m0"},
                {"kind": "mulligan", "source": None, "target": None, "placement": None, "branch": None, "selected": ["e4"], "key": "m1"},
                {"kind": "mulligan", "source": None, "target": None, "placement": None, "branch": None, "selected": ["e2", "e4"], "key": "m2"},
            ],
            "legal_mask": [True, True, True],
        }
        tracker = hp.PublicMatchTracker("克苏恩德", "druid", mull_view["context"]["knownDeck"])
        tracker.observe_view(mull_view)
        req, id_to_ref = hp.build_advisor_request(mull_view, tracker)
        self.assertEqual(req["Type"], "mulligan")
        self.assertFalse(req["HasCoin"])
        ref_to_id = {v: k for k, v in id_to_ref.items()}

        res = hp.map_advisor_response(
            mull_view,
            {"ok": True, "type": "mulligan", "replace": [{"entityId": ref_to_id["e4"], "cardId": "BE_013", "cost": 10}]},
            id_to_ref,
        )
        self.assertEqual(res.index, 1)
        self.assertIsNone(res.mismatch_kind)

        # Choice phase + folded Old God ability follow-up.
        choose_view = copy.deepcopy(_sample_action_view())
        choose_view["context"]["phase"] = "choice"
        choose_view["context"]["entities"].extend([
            {"ref": "e20", "id": "BE_013t1", "type": "SPELL", "zone": "offer", "owner": "self", "cost": 0},
            {"ref": "e21", "id": "BE_013t3", "type": "SPELL", "zone": "offer", "owner": "self", "cost": 0},
        ])
        choose_view["context"]["offers"] = ["e20", "e21"]
        choose_view["legal_actions"] = [
            {"kind": "choose", "source": None, "target": None, "placement": None, "branch": None, "selected": ["e20"], "key": "c0"},
            {"kind": "choose", "source": None, "target": None, "placement": None, "branch": None, "selected": ["e21"], "key": "c1"},
        ]
        choose_view["legal_mask"] = [True, True]

        folded = hp.try_apply_folded_followup(choose_view, {"ability": "BE_013t3", "target_ref": "e8", "target_card": "HERO_10"})
        self.assertIsNotNone(folded)
        self.assertEqual(folded.index, 1)
        self.assertEqual(folded.folded_followup, {"target_ref": "e8", "target_card": "HERO_10"})

        req_c, id_map_c = hp.build_advisor_request(choose_view, tracker)
        self.assertEqual(req_c["Type"], "choose")
        self.assertEqual(req_c["ChoiceType"], "GENERAL")
        ref_to_id_c = {v: k for k, v in id_map_c.items()}
        res_c = hp.map_advisor_response(
            choose_view,
            {"ok": True, "type": "choose", "options": [{"entityId": ref_to_id_c["e20"], "cardId": "BE_013t1", "recommended": True}]},
            id_map_c,
        )
        self.assertEqual(res_c.index, 0)
        self.assertIsNone(res_c.mismatch_kind)

    def test_old_god_folded_target_and_location_cooldown_sync(self):
        view = copy.deepcopy(_sample_action_view())
        # Put BE_013 on board alongside an unactivatable location TLC_100t3.
        view["context"]["entities"].extend([
            {"ref": "e15", "id": "BE_013", "type": "MINION", "zone": "field", "owner": "self", "cost": 10, "atk": 12, "health": 12, "maxHealth": 12},
            {"ref": "e16", "id": "TLC_100t3", "type": "LOCATION", "zone": "field", "owner": "self", "cost": 10, "durability": 2, "exhausted": False},
        ])
        view["context"]["players"][0]["field"].extend(["e15", "e16"])
        # Only BE_013 has an `activate` legal action (target=None); TLC_100t3 does not.
        view["legal_actions"].append(
            {"kind": "activate", "source": "e15", "target": None, "placement": None, "branch": None, "selected": [], "key": "act_cthun"}
        )
        view["legal_mask"].append(True)

        tracker = hp.PublicMatchTracker("克苏恩德", "druid", view["context"]["knownDeck"])
        tracker.observe_view(view)
        tracker.own_cthun_board_used_abilities = ["BE_013t6"]
        tracker.own_cthun_activations_this_turn = 1
        req, id_to_ref = hp.build_advisor_request(view, tracker)
        ref_to_id = {v: k for k, v in id_to_ref.items()}

        board_by_cid = {b["CardId"]: b for b in req["OwnBoard"]}
        self.assertEqual(board_by_cid["BE_013"]["UsedAbilities"], ["BE_013t6"])
        self.assertEqual(board_by_cid["BE_013"]["OldGodActivationsThisTurn"], 1)
        # TLC_100t3 had no legal activate action -> Cooldown must be marked 1.
        self.assertEqual(board_by_cid["TLC_100t3"]["Cooldown"], 1)

        # AdvisorEngine returns folded ACTIVATE_OLD_GOD with non-zero targetEntityId.
        res = hp.map_advisor_response(
            view,
            {
                "ok": True,
                "line": [
                    {
                        "type": "ACTIVATE_OLD_GOD",
                        "source": "BE_013",
                        "ability": "BE_013t1",
                        "target": "BE_014",
                        "sourceEntityId": ref_to_id["e15"],
                        "targetEntityId": ref_to_id["e10"],
                    }
                ],
            },
            id_to_ref,
        )
        self.assertEqual(res.index, len(view["legal_actions"]) - 1)
        self.assertIsNone(res.mismatch_kind)
        self.assertEqual(
            res.folded_followup,
            {"ability": "BE_013t1", "target_ref": "e10", "target_card": "BE_014"},
        )

    def test_resolve_ppo1216_opponent_adapter_override(self):
        class _DummyLeague:
            S = {"models": {}}

            @staticmethod
            def digest(path):
                return "deadbeef"

            class deck_policy:
                @staticmethod
                def PolicyRunner(path):
                    return f"runner:{path.name}"

        record = {"cook": {"slug": "druid_cook"}}
        protocol = {
            "decks": {
                "druid_cook": {"hero": "druid", "cards": ["BE_193"] * 30, "weight": "cook.pt"},
            },
            "rivals": {
                "dh-v6-refit-fixed": {"hero": "demonhunter", "cards": ["BE_013"] * 30, "weight": "dh.pt", "adapter": "dh-search"},
            },
        }
        ppo_root = Path("/tmp/dummy-ppo")

        default_id, default_spec = hp._resolve_ppo1216_spec(
            "cook", ppo_root=ppo_root, record=record, protocol=protocol, league_mod=_DummyLeague
        )
        self.assertEqual(default_id, "ppo1216:cook")
        self.assertNotIn("adapter", default_spec)

        search_id, search_spec = hp._resolve_ppo1216_spec(
            "cook",
            ppo_root=ppo_root,
            record=record,
            protocol=protocol,
            league_mod=_DummyLeague,
            opponent_adapter="search",
        )
        self.assertEqual(search_id, "ppo1216:cook:search")
        self.assertEqual(search_spec["adapter"], "search")

        raw_dh_id, raw_dh_spec = hp._resolve_ppo1216_spec(
            "dh",
            ppo_root=ppo_root,
            record=record,
            protocol=protocol,
            league_mod=_DummyLeague,
            opponent_adapter="bc",
        )
        self.assertEqual(raw_dh_id, "ppo1216:dh:bc")
        self.assertEqual(raw_dh_spec["adapter"], "bc")


class TestPolicySearchVisibleRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ppo_common = Path(__file__).resolve().parents[2] / "03_models" / "ppo-1216" / "common"
        if str(ppo_common) not in sys.path:
            sys.path.insert(0, str(ppo_common))
        import policy as ppo_policy
        cls.policy = ppo_policy

    def _search_root_view(self):
        view = copy.deepcopy(_sample_action_view())
        # Ensure opponent has 0 secrets so Search does not short-circuit.
        view["context"]["players"][1]["secretCount"] = 0
        # Keep only end_turn (0), minion attack e3->e10 (1), hero attack e0->e8 (2).
        view["legal_actions"] = [
            view["legal_actions"][0],
            view["legal_actions"][5],
            view["legal_actions"][6],
        ]
        view["legal_mask"] = [True, True, True]
        return view

    def test_active_action_not_overridden_to_end_turn_by_visible_route(self):
        root = self._search_root_view()
        search = self.policy.Search("druid_cook")

        # Child after attack (1): our hero lost 10 HP so static score dips well below root_score.
        dipped = copy.deepcopy(root)
        dipped["context"]["entities"][0]["health"] = 17
        dipped["context"]["entities"][0]["damage"] = 13
        dipped["legal_actions"] = [root["legal_actions"][0]]
        dipped["legal_mask"] = [True]

        def preview(path):
            if path == (1,):
                return "progress", dipped
            return "chance", None

        res = search.choose(
            {"input": root},
            {"action_index": 1},
            preview=preview,
            runner=None,
        )
        self.assertEqual(res["index"], 1)
        self.assertEqual(res["reason"], "model")

    def test_active_action_still_overridden_by_better_active_route(self):
        root = self._search_root_view()
        search = self.policy.Search("druid_cook")

        dipped = copy.deepcopy(root)
        dipped["context"]["entities"][0]["health"] = 17
        dipped["context"]["entities"][0]["damage"] = 13
        dipped["legal_actions"] = [root["legal_actions"][0]]
        dipped["legal_mask"] = [True]

        better = copy.deepcopy(root)
        # Enemy hero takes heavy damage without costing our HP -> much higher static score.
        better["context"]["entities"][8]["health"] = 5
        better["context"]["entities"][8]["damage"] = 25
        better["legal_actions"] = [root["legal_actions"][0]]
        better["legal_mask"] = [True]

        def preview(path):
            if path == (1,):
                return "progress", dipped
            if path == (2,):
                return "progress", better
            return "chance", None

        res = search.choose(
            {"input": root},
            {"action_index": 1},
            preview=preview,
            runner=None,
        )
        self.assertEqual(res["index"], 2)
        self.assertEqual(res["reason"], "visible_route")

    def test_self_loss_still_falls_back_to_end_turn(self):
        root = self._search_root_view()
        search = self.policy.Search("druid_cook")

        def preview(path):
            if path == (1,):
                return "self_loss", None
            return "chance", None

        res = search.choose(
            {"input": root},
            {"action_index": 1},
            preview=preview,
            runner=None,
        )
        self.assertEqual(res["index"], 0)
        self.assertEqual(res["reason"], "avoid_proved_self_loss")


if __name__ == "__main__":
    unittest.main()
