"""Unit tests for scripts/publish_replay_release.py."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import publish_replay_release as pub  # noqa: E402


def write_replay(root: Path, provider: str, external_id: str, sha: str, body: bytes) -> None:
    folder = root / "replays" / provider / external_id
    folder.mkdir(parents=True)
    xml = folder / "source.xml"
    xml.write_bytes(body)
    (folder / "review.json").write_text('{"gameFormat":"standard"}\n', encoding="utf-8")
    record = {
        "status": "downloaded",
        "replay_key": f"{provider}:{external_id}",
        "provider": provider,
        "external_id": external_id,
        "sha256": sha,
        "build": "260263",
        "played_at": "2026-12-17T00:00:00Z",
        "bytes": len(body),
        "url": f"https://replays.firestoneapp.com/?reviewId={external_id}",
        "xml_path": str(xml.resolve()),
        "metadata_path": str((folder / "review.json").resolve()),
        "import_verification": {"ok": True, "events": 10, "decisions": 4, "training_samples": 2},
    }
    (folder / "download.json").write_text(json.dumps(record), encoding="utf-8")


class TestPublishReplayRelease(unittest.TestCase):
    def test_repo_slug(self) -> None:
        self.assertEqual(pub.repo_slug_from_origin("https://github.com/KeineAhnungLi/HearthstoneAI-Research.git"), "KeineAhnungLi/HearthstoneAI-Research")
        self.assertEqual(pub.repo_slug_from_origin("git@github.com:KeineAhnungLi/HearthstoneAI-Research.git"), "KeineAhnungLi/HearthstoneAI-Research")

    def test_dry_run_packs_only_new_replays(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_replay(root, "firestone", "11111111-1111-1111-1111-111111111111", "a" * 64, b"<HSReplay/>")
            write_replay(root, "firestone", "22222222-2222-2222-2222-222222222222", "b" * 64, b"<HSReplay></HSReplay>")
            state = {
                "published": {
                    "firestone:11111111-1111-1111-1111-111111111111": {"sha256": "a" * 64},
                }
            }
            (root / "github-release-state.json").write_text(json.dumps(state), encoding="utf-8")

            calls: list[list[str]] = []

            def runner(args: list[str], *, repo: str) -> subprocess.CompletedProcess[str]:
                calls.append(args)
                return subprocess.CompletedProcess(args, 0, stdout="{}", stderr="")

            summary = pub.publish(
                output_dir=root,
                repo="example/repo",
                tag="replays-standard",
                title="t",
                target="abc123",
                dry_run=True,
                runner=runner,
            )
            self.assertEqual(summary["status"], "dry_run")
            self.assertEqual(summary["pending"], 1)
            self.assertEqual(summary["replay_keys"], ["firestone:22222222-2222-2222-2222-222222222222"])
            self.assertEqual(calls, [])

    def test_publish_uploads_archive_and_records_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            external = "33333333-3333-3333-3333-333333333333"
            write_replay(root, "firestone", external, "c" * 64, b"<HSReplay><Game/></HSReplay>")
            uploaded_names: list[str] = []
            archive_members: set[str] = set()

            def runner(args: list[str], *, repo: str) -> subprocess.CompletedProcess[str]:
                self.assertEqual(repo, "example/repo")
                if args[:3] == ["release", "view", "replays-standard"] and "--json" in args and "tagName" in args[-1]:
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr="release not found")
                if args[:2] == ["release", "create"]:
                    self.assertIn("--latest=false", args)
                    self.assertIn("--prerelease", args)
                    self.assertIn("--target", args)
                    self.assertEqual(args[args.index("--target") + 1], "abc123")
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
                if args[:3] == ["release", "view", "replays-standard"]:
                    return subprocess.CompletedProcess(args, 0, stdout='{"url":"https://github.com/example/repo/releases/tag/replays-standard"}', stderr="")
                if args[:3] == ["release", "upload", "replays-standard"]:
                    for item in args[4:]:
                        path = Path(item)
                        uploaded_names.append(path.name)
                        if path.name.endswith(".tar.gz"):
                            with tarfile.open(path, "r:gz") as bundle:
                                archive_members.update(bundle.getnames())
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
                raise AssertionError(args)

            summary = pub.publish(
                output_dir=root,
                repo="example/repo",
                tag="replays-standard",
                title="t",
                target="abc123",
                dry_run=False,
                runner=runner,
            )
            self.assertEqual(summary["status"], "published")
            self.assertEqual(summary["count"], 1)
            self.assertEqual(summary["release_url"], "https://github.com/example/repo/releases/tag/replays-standard")
            self.assertEqual(len(uploaded_names), 2)
            self.assertTrue(any(name.endswith(".tar.gz") for name in uploaded_names))
            self.assertIn(f"firestone/{external}/source.xml", archive_members)
            self.assertIn(f"firestone/{external}/review.json", archive_members)
            saved = json.loads((root / "github-release-state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["published"][f"firestone:{external}"]["sha256"], "c" * 64)

            again = pub.publish(
                output_dir=root,
                repo="example/repo",
                tag="replays-standard",
                title="t",
                target="abc123",
                dry_run=False,
                runner=runner,
            )
            self.assertEqual(again["status"], "nothing_new")


if __name__ == "__main__":
    unittest.main()
