"""Publish newly downloaded Standard replays as GitHub Release assets.

Replay XML stays out of the code branch. Each batch is a tar.gz plus a manifest,
uploaded to the long-lived prerelease tag ``replays-standard``. Re-running with
the same files is a no-op.

The cloud and GitHub-hosted runners cannot currently discover new HSGuru or
HSReplay listings (Cloudflare challenge). This publisher only ships replays the
collector has already saved under ``--output-dir``.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TAG = "replays-standard"
DEFAULT_TITLE = "Standard replay batches (incremental assets)"


class PublishError(RuntimeError):
    pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def batch_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def repo_slug_from_origin(origin_url: str) -> str:
    text = origin_url.strip()
    if text.endswith(".git"):
        text = text[:-4]
    if text.startswith("git@github.com:"):
        return text.split(":", 1)[1]
    marker = "github.com/"
    if marker in text:
        return text.split(marker, 1)[1].strip("/")
    raise PublishError(f"cannot parse GitHub repo from origin URL: {origin_url}")


def default_repo() -> str:
    proc = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise PublishError(proc.stderr.strip() or "git remote get-url origin failed")
    return repo_slug_from_origin(proc.stdout.strip())


def head_sha() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise PublishError(proc.stderr.strip() or "git rev-parse HEAD failed")
    return proc.stdout.strip()


def load_state(path: Path) -> dict[str, Any]:
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("published", {})
            return data
    return {"schema_version": 1, "published": {}}


def iter_downloaded(output_dir: Path) -> list[dict[str, Any]]:
    root = output_dir / "replays"
    if not root.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for download_path in sorted(root.glob("*/*/download.json")):
        record = json.loads(download_path.read_text(encoding="utf-8"))
        if record.get("status") != "downloaded":
            continue
        xml_path = Path(record.get("xml_path") or download_path.with_name("source.xml"))
        if not xml_path.is_file():
            continue
        replay_key = str(record.get("replay_key") or "")
        sha = str(record.get("sha256") or "")
        if not replay_key or not sha:
            continue
        rows.append({
            "replay_key": replay_key,
            "provider": record.get("provider"),
            "external_id": record.get("external_id"),
            "sha256": sha,
            "build": record.get("build"),
            "played_at": record.get("played_at"),
            "bytes": record.get("bytes"),
            "url": record.get("url"),
            "xml_path": str(xml_path.resolve()),
            "metadata_path": record.get("metadata_path"),
            "import_verification": record.get("import_verification"),
        })
    return rows


def select_unpublished(records: list[dict[str, Any]], state: dict[str, Any]) -> list[dict[str, Any]]:
    published = state.get("published") or {}
    chosen: list[dict[str, Any]] = []
    for row in records:
        prior = published.get(row["replay_key"])
        if isinstance(prior, dict) and prior.get("sha256") == row["sha256"]:
            continue
        chosen.append(row)
    return chosen


def _import_summary(row: dict[str, Any]) -> dict[str, Any] | None:
    verification = row.get("import_verification")
    if not isinstance(verification, dict):
        return None
    keys = ("ok", "events", "decisions", "training_samples", "limited_or_rejected", "issue_categories")
    return {key: verification.get(key) for key in keys if key in verification}


def build_batch(records: list[dict[str, Any]], archive_path: Path, manifest_path: Path, *, created_at: str, collector_sha: str) -> dict[str, Any]:
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_rows = []
    with tarfile.open(archive_path, "w:gz") as archive:
        for row in records:
            provider = str(row["provider"])
            external_id = str(row["external_id"])
            prefix = f"{provider}/{external_id}"
            archive.add(row["xml_path"], arcname=f"{prefix}/source.xml")
            metadata_path = row.get("metadata_path")
            if metadata_path and Path(metadata_path).is_file():
                archive.add(metadata_path, arcname=f"{prefix}/review.json")
            manifest_rows.append({
                "replay_key": row["replay_key"],
                "provider": provider,
                "external_id": external_id,
                "sha256": row["sha256"],
                "build": row.get("build"),
                "played_at": row.get("played_at"),
                "bytes": row.get("bytes"),
                "url": row.get("url"),
                "import": _import_summary(row),
            })
    manifest = {
        "schema_version": 1,
        "created_at": created_at,
        "collector_commit": collector_sha,
        "count": len(manifest_rows),
        "archive": archive_path.name,
        "replays": manifest_rows,
    }
    atomic_write_json(manifest_path, manifest)
    return manifest


def gh_runner(args: list[str], *, repo: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gh", *args, "--repo", repo],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def ensure_release(tag: str, *, repo: str, target: str, title: str, runner: Callable[..., subprocess.CompletedProcess[str]]) -> str:
    viewed = runner(["release", "view", tag, "--json", "url,tagName"], repo=repo)
    if viewed.returncode == 0:
        payload = json.loads(viewed.stdout or "{}")
        return str(payload.get("url") or "")
    notes = (
        "Incremental Standard replay batches.\n\n"
        "Assets are compressed batches plus manifests. The git tag only marks the collector commit; "
        "replay XML is not part of the code branch.\n"
    )
    created = runner(
        [
            "release", "create", tag,
            "--target", target,
            "--title", title,
            "--notes", notes,
            "--latest=false",
            "--prerelease",
        ],
        repo=repo,
    )
    if created.returncode != 0:
        detail = (created.stderr or created.stdout or "").strip()
        raise PublishError(f"gh release create failed: {detail}")
    viewed = runner(["release", "view", tag, "--json", "url"], repo=repo)
    if viewed.returncode != 0:
        raise PublishError((viewed.stderr or viewed.stdout or "cannot read release url").strip())
    return str(json.loads(viewed.stdout or "{}").get("url") or "")


def upload_assets(tag: str, assets: list[Path], *, repo: str, runner: Callable[..., subprocess.CompletedProcess[str]]) -> None:
    uploaded = runner(["release", "upload", tag, "--clobber", *[str(path) for path in assets]], repo=repo)
    if uploaded.returncode != 0:
        detail = (uploaded.stderr or uploaded.stdout or "").strip()
        raise PublishError(f"gh release upload failed: {detail}")


def publish(
    *,
    output_dir: Path,
    repo: str,
    tag: str,
    title: str,
    target: str,
    dry_run: bool,
    runner: Callable[..., subprocess.CompletedProcess[str]] = gh_runner,
) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    state_path = output_dir / "github-release-state.json"
    state = load_state(state_path)
    pending = select_unpublished(iter_downloaded(output_dir), state)
    summary: dict[str, Any] = {
        "output_dir": str(output_dir),
        "repo": repo,
        "tag": tag,
        "pending": len(pending),
        "dry_run": dry_run,
    }
    if not pending:
        summary["status"] = "nothing_new"
        return summary

    stamp = batch_stamp()
    created_at = utc_now_iso()
    collector_sha = target or head_sha()
    with tempfile.TemporaryDirectory(prefix="replay-batch-") as tmp:
        folder = Path(tmp)
        archive_path = folder / f"standard-{stamp}.tar.gz"
        manifest_path = folder / f"standard-{stamp}.manifest.json"
        manifest = build_batch(pending, archive_path, manifest_path, created_at=created_at, collector_sha=collector_sha)
        summary["archive"] = archive_path.name
        summary["count"] = manifest["count"]
        summary["created_at"] = created_at
        if dry_run:
            summary["status"] = "dry_run"
            summary["replay_keys"] = [row["replay_key"] for row in pending]
            return summary
        release_url = ensure_release(tag, repo=repo, target=collector_sha, title=title, runner=runner)
        upload_assets(tag, [archive_path, manifest_path], repo=repo, runner=runner)
        for row in pending:
            state["published"][row["replay_key"]] = {
                "sha256": row["sha256"],
                "asset": archive_path.name,
                "published_at": created_at,
            }
        state["updated_at"] = created_at
        state["release_tag"] = tag
        state["release_url"] = release_url
        atomic_write_json(state_path, state)
        summary["status"] = "published"
        summary["release_url"] = release_url
        return summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="Collector output directory that contains replays/")
    parser.add_argument("--repo", default=None, help="GitHub owner/name. Defaults to origin.")
    parser.add_argument("--tag", default=DEFAULT_TAG, help="Long-lived prerelease tag that holds batch assets")
    parser.add_argument("--title", default=DEFAULT_TITLE)
    parser.add_argument("--target", default=None, help="Commit SHA for the release tag. Defaults to HEAD.")
    parser.add_argument("--dry-run", action="store_true", help="Build nothing remotely; report how many replays would upload")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    repo = args.repo or default_repo()
    target = args.target or head_sha()
    summary = publish(
        output_dir=args.output_dir,
        repo=repo,
        tag=args.tag,
        title=args.title,
        target=target,
        dry_run=args.dry_run,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
