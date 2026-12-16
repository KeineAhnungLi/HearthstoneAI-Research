"""Unit tests for scripts/collect_hsguru_replays.py and deckstring fallback."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "02_replays" / "code"))

import collect_hsguru_replays as col  # noqa: E402
import public_replay_import as pub_imp  # noqa: E402


def make_hsreplay_xml(*, build: str = "260263", seed: str = "999111", fmt: str = "2", gtype: str = "7", p1_lo: str = "101", p2_lo: str = "202") -> bytes:
    xml = (
        f'<HSReplay version="1.7" build="{build}">'
        f'<Game buildNumber="{build}" formatType="{fmt}" gameType="{gtype}" gameSeed="{seed}" ts="2026-12-15T12:00:00Z">'
        f'<GameEntity id="1"><Tag tag="2042" value="{seed}"/></GameEntity>'
        f'<Player id="2" playerID="1" accountHi="144115198130930503" accountLo="{p1_lo}" isMainPlayer="true"/>'
        f'<Player id="3" playerID="2" accountHi="144115198130930503" accountLo="{p2_lo}"/>'
        f'</Game></HSReplay>'
    )
    return xml.encode("utf-8")


def zip_xml(xml_bytes: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("replay.xml", xml_bytes)
    return buf.getvalue()


class TestCollectHsguruReplays(unittest.TestCase):
    def test_build_hsguru_url(self) -> None:
        url = col.build_hsguru_url(
            format_id=2,
            rank="top_legend",
            patch="37.2.2",
            player_class="mage",
            archetype="Burn Mage",
            offset=20,
        )
        self.assertIn("format=2", url)
        self.assertIn("rank=top_legend", url)
        self.assertIn("period=patch_37.2.2", url)
        self.assertIn("player_class=MAGE", url)
        self.assertIn("player_deck_archetype%5B%5D=Burn+Mage", url)
        self.assertIn("offset=20", url)

        # Numeric build number should not invent period=patch_<build>.
        url_build = col.build_hsguru_url(patch="260263", rank="legend")
        self.assertNotIn("period=", url_build)
        self.assertIn("rank=legend", url_build)

    def test_parse_hsguru_html_and_listing_formats(self) -> None:
        rid1 = "11111111-2222-3333-4444-555555555555"
        rid2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        html = (
            f'<html><body>'
            f'<a href="https://replays.firestoneapp.com/?reviewId={rid1}&amp;turn=0">Watch</a>'
            f'<a href="https://replays.firestoneapp.com/?reviewId={rid1}">Dup</a>'
            f'<a href="https://hsreplay.net/replay/AbCdEf1234567890/">HSReplay</a>'
            f'</body></html>'
        )
        parsed = col.parse_hsguru_html(html, "https://www.hsguru.com/replays?format=2")
        self.assertEqual([r["replay_key"] for r in parsed], [f"firestone:{rid1}", "hsreplay:AbCdEf1234567890"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_arr = root / "hsguru-batch.json"
            p_arr.write_text(json.dumps([{"url": f"https://replays.firestoneapp.com/?reviewId={rid1}", "deck": "Burn Mage", "rank": "Legend 12"}]), encoding="utf-8")
            p_pages = root / "listing-pages.json"
            p_pages.write_text(json.dumps([{"url": "https://www.hsguru.com/replays?format=2", "rows": [{"url": f"https://replays.firestoneapp.com/?reviewId={rid2}"}]}]), encoding="utf-8")
            p_links = root / "public-links.json"
            p_links.write_text(json.dumps({"replays": [{"provider": "firestone", "external_id": rid1}]}), encoding="utf-8")

            self.assertEqual(len(col.load_listing_file(p_arr)), 1)
            self.assertEqual(col.load_listing_file(p_pages)[0]["replay_key"], f"firestone:{rid2}")
            self.assertEqual(col.load_listing_file(p_links)[0]["replay_key"], f"firestone:{rid1}")

    def test_probe_hsguru_cloudflare_403(self) -> None:
        robots_txt = (
            "User-agent: *\n"
            "Content-Signal: search=yes,ai-train=no,use=reference\n"
            "Disallow: /api/*\n"
            "Disallow: /*?*\n"
        ).encode("utf-8")

        def fake_get(url: str, **_kwargs) -> col.HttpResponse:
            if url.endswith("/robots.txt"):
                return col.HttpResponse(url=url, status=200, body=robots_txt, headers={"server": "cloudflare"})
            raise col.CollectorHttpError(
                "cloudflare_challenge_blocked",
                403,
                "HTTP 403 Cloudflare challenge",
                headers={"server": "cloudflare", "cf-mitigated": "challenge", "cf-ray": "abc-IAD"},
            )

        res = col.probe_hsguru("https://www.hsguru.com/replays?format=2", http_get_fn=fake_get)
        self.assertEqual(res["robots_status"], 200)
        self.assertIn("search=yes,ai-train=no,use=reference", res["robots"]["content_signals"])
        self.assertFalse(res["listing_probe"]["accessible"])
        self.assertEqual(res["listing_probe"]["status_code"], "cloudflare_challenge_blocked")
        self.assertEqual(res["listing_probe"]["http_status"], 403)
        self.assertEqual(res["listing_probe"]["cf_mitigated"], "challenge")

    def test_matches_patch_filter(self) -> None:
        self.assertTrue(col.matches_patch_filter(None, build_number=250339))
        self.assertTrue(col.matches_patch_filter("37.2.2", build_number=260263))
        self.assertTrue(col.matches_patch_filter("37.2.2", build_number="258741"))
        self.assertFalse(col.matches_patch_filter("37.2.2", build_number="250339"))
        self.assertTrue(col.matches_patch_filter("250339,260263", build_number=250339))
        self.assertTrue(
            col.matches_patch_filter(
                "37.2.2",
                build_number=None,
                listing_entry={"discovery_source": "https://www.hsguru.com/replays?period=patch_37.2.2"},
            )
        )

    def test_cycle_dedup_filtering_and_idempotency(self) -> None:
        rid_ok = "11111111-1111-1111-1111-111111111111"
        rid_dup_match = "22222222-2222-2222-2222-222222222222"
        rid_wild = "33333333-3333-3333-3333-333333333333"
        rid_old_patch = "44444444-4444-4444-4444-444444444444"
        rid_transient = "55555555-5555-5555-5555-555555555555"

        xml_match_a = make_hsreplay_xml(build="260263", seed="777", p1_lo="101", p2_lo="202")
        # Different XML bytes (swapped player order/isMainPlayer perspective) but SAME match_key!
        xml_match_b = make_hsreplay_xml(build="260263", seed="777", p1_lo="202", p2_lo="101")

        meta_by_id = {
            rid_ok: {
                "gameFormat": "standard", "gameMode": "ranked", "buildNumber": 260263,
                "creationDate": "2026-12-15T12:00:00Z", "playerClass": "mage",
                "opponentClass": "druid", "result": "won", "allowGameShare": 1,
                "replayKey": f"hearthstone/replay/{rid_ok}.xml.zip",
            },
            rid_dup_match: {
                "gameFormat": "standard", "gameMode": "ranked", "buildNumber": 260263,
                "creationDate": "2026-12-15T12:00:00Z", "playerClass": "druid",
                "opponentClass": "mage", "result": "lost", "allowGameShare": 1,
                "replayKey": f"hearthstone/replay/{rid_dup_match}.xml.zip",
            },
            rid_wild: {
                "gameFormat": "wild", "gameMode": "ranked", "buildNumber": 260263,
                "allowGameShare": 1, "replayKey": f"hearthstone/replay/{rid_wild}.xml.zip",
            },
            rid_old_patch: {
                "gameFormat": "standard", "gameMode": "ranked", "buildNumber": 203120,
                "allowGameShare": 1, "replayKey": f"hearthstone/replay/{rid_old_patch}.xml.zip",
            },
        }
        zip_by_key = {
            f"hearthstone/replay/{rid_ok}.xml.zip": zip_xml(xml_match_a),
            f"hearthstone/replay/{rid_dup_match}.xml.zip": zip_xml(xml_match_b),
        }

        calls = {"count": 0, "transient_fail": True}

        def fake_get(url: str, **_kwargs) -> col.HttpResponse:
            calls["count"] += 1
            if url.startswith(col.replay_download.FIRESTONE_REVIEW.rstrip("/")):
                rid = url.rsplit("/", 1)[-1]
                if rid == rid_transient:
                    if calls["transient_fail"]:
                        raise col.CollectorHttpError("network_error", None, "simulated timeout")
                    return col.HttpResponse(url=url, status=200, body=b"null", headers={})
                return col.HttpResponse(url=url, status=200, body=json.dumps(meta_by_id[rid]).encode("utf-8"), headers={})
            if url.startswith("https://xml.firestoneapp.com/"):
                key = url.split("https://xml.firestoneapp.com/", 1)[1]
                return col.HttpResponse(url=url, status=200, body=zip_by_key[key], headers={})
            raise AssertionError(f"unexpected URL {url}")

        def fake_verify(_xml_path: Path, **_kwargs) -> dict:
            return {"ok": True, "decisions": 40, "training_samples": 18, "limited_or_rejected": 22, "issue_categories": {"target_legality_metadata_missing": 20}}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            listing = root / "listing.json"
            listing.write_text(
                json.dumps([
                    {"url": f"https://replays.firestoneapp.com/?reviewId={rid_ok}"},
                    {"url": f"https://replays.firestoneapp.com/?reviewId={rid_dup_match}"},
                    {"url": f"https://replays.firestoneapp.com/?reviewId={rid_wild}"},
                    {"url": f"https://replays.firestoneapp.com/?reviewId={rid_old_patch}"},
                    {"url": f"https://replays.firestoneapp.com/?reviewId={rid_transient}"},
                ]),
                encoding="utf-8",
            )
            out_dir = root / "out"

            # Cycle 1
            s1 = col.run_collection_cycle(
                output_dir=out_dir,
                listing_files=[listing],
                limit=10,
                patch="37.2.2",
                delay=0.35,
                verify_import=True,
                http_get_fn=fake_get,
                verify_import_fn=fake_verify,
                sleep_fn=lambda _s: None,
            )
            self.assertEqual(s1["status_counts"].get("downloaded"), 1)
            self.assertEqual(s1["status_counts"].get("duplicate_match"), 1)
            self.assertEqual(s1["status_counts"].get("skipped_non_standard"), 1)
            self.assertEqual(s1["status_counts"].get("skipped_patch_mismatch"), 1)
            self.assertEqual(s1["status_counts"].get("network_error"), 1)
            self.assertEqual(s1["import_verification"]["counts"], {"ok": 1})
            self.assertEqual(s1["import_verification"]["total_training_samples"], 18)

            # Cycle 2 without retry_failed: completely idempotent (0 new network calls!)
            calls_before = calls["count"]
            s2 = col.run_collection_cycle(
                output_dir=out_dir,
                listing_files=[listing],
                limit=10,
                patch="37.2.2",
                delay=0.35,
                verify_import=True,
                http_get_fn=fake_get,
                verify_import_fn=fake_verify,
                sleep_fn=lambda _s: None,
            )
            self.assertEqual(calls["count"], calls_before)
            self.assertEqual(s2["status_counts"].get("skipped_already_seen"), 5)

            # Cycle 3 with retry_failed: retries only rid_transient
            calls["transient_fail"] = False
            s3 = col.run_collection_cycle(
                output_dir=out_dir,
                listing_files=[listing],
                limit=10,
                patch="37.2.2",
                delay=0.35,
                retry_failed=True,
                verify_import=True,
                http_get_fn=fake_get,
                verify_import_fn=fake_verify,
                sleep_fn=lambda _s: None,
            )
            self.assertEqual(s3["status_counts"].get("not_found"), 1)
            self.assertEqual(s3["status_counts"].get("skipped_already_seen"), 4)

    def test_daemon_mode_max_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            watch_dir = root / "watch"
            watch_dir.mkdir()
            out_dir = root / "out"
            with patch.object(col, "http_get", side_effect=AssertionError("empty --listing-dir must not hit network")):
                rc = col.main([
                    "--listing-dir", str(watch_dir),
                    "--output-dir", str(out_dir),
                    "--daemon",
                    "--interval-minutes", "0",
                    "--max-cycles", "2",
                    "--delay", "0.35",
                ])
            self.assertEqual(rc, 0)
            state = col.load_state(out_dir / "state.json")
            self.assertEqual(len(state["cycles"]), 2)
            self.assertEqual(state["cycles"][0]["discovery_events"][0]["mode"], "local_dir")

    def test_stdlib_deckstring_fallback(self) -> None:
        deckstring = "AAECAf0GBNC/B5vUB63ZB9vgBw2PnwTnoATTngaEmQeTvgfYvgfgvgex2Qe32QeN3AeO3AfR4AfS4AcAAA=="
        with patch.dict(sys.modules, {"hearthstone": None, "hearthstone.deckstrings": None}):
            cards = pub_imp._decode_deckstring_cards(deckstring)
        self.assertEqual(sum(cnt for _dbf, cnt in cards), 30)
        self.assertEqual(len(cards), 17)


if __name__ == "__main__":
    unittest.main()
