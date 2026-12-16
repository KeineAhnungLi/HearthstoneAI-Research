"""Incremental Standard-mode replay collector for HSGuru / Firestone / HSReplay.

Supports two compliant discovery paths:
1. Direct HSGuru listing URL probing/fetching (halts cleanly on Cloudflare 403
   or HTTP 429; never attempts to bypass bot challenges or fabricate data).
2. Local listing files or a watched directory of HSGuru listing snapshots
   (`hsguru-*.json`, `listing-pages.json`, `public-links.json`, or saved HTML).

Downloaded replays are deduplicated by replay ID, file SHA-256, and cross-seat
match key, optionally verified end-to-end through `cli.py import-replay`, and
persisted under `.work/` (never committed to Git).
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
REPLAY_CODE = REPO_ROOT / "02_replays" / "code"
if str(REPLAY_CODE) not in sys.path:
    sys.path.insert(0, str(REPLAY_CODE))

import public_replay_download as replay_download  # noqa: E402

HSGURU_REPLAYS_URL = "https://www.hsguru.com/replays"
HSGURU_ROBOTS_URL = "https://www.hsguru.com/robots.txt"
DEFAULT_OUTPUT_DIR = REPO_ROOT / ".work" / "hsguru-replays"
DEFAULT_USER_AGENT = "SoloStone-Research/1.0 (+offline-standard-replay-collector)"
MIN_DELAY_SECONDS = 0.35
DEFAULT_DELAY_SECONDS = 1.0
MAX_LISTING_BYTES = 8 * 1024 * 1024

RETRYABLE_STATUSES = {
    "network_error",
    "http_429",
    "http_500",
    "http_502",
    "http_503",
    "http_504",
    "invalid_zip",
    "cloudflare_challenge_blocked",
    "browser_verification_required",
}
CIRCUIT_BREAKER_STATUSES = {
    "cloudflare_challenge_blocked",
    "browser_verification_required",
    "http_429",
}

# Known Hearthstone patch -> client build mappings documented in this repository.
KNOWN_PATCH_BUILDS: dict[str, set[str]] = {
    "37.2.2": {"260263", "258741"},
    "37.2": {"258741"},
}

REVIEW_UUID_RE = re.compile(r"^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$")
HSREPLAY_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
FIRESTONE_URL_RE = re.compile(
    r"https://replays\.firestoneapp\.com/\?[^\"'\s<>]*reviewId=([a-fA-F0-9-]{36})"
)
HSREPLAY_URL_RE = re.compile(
    r"https://(?:www\.)?hsreplay\.net/replay/([A-Za-z0-9]{10,40})/?"
)


@dataclass
class HttpResponse:
    url: str
    status: int
    body: bytes
    headers: dict[str, str]


class CollectorHttpError(Exception):
    def __init__(self, status_code: str, http_status: int | None, detail: str, headers: dict[str, str] | None = None):
        self.status_code = status_code
        self.http_status = http_status
        self.detail = detail
        self.headers = headers or {}
        super().__init__(detail)


class RateLimiter:
    def __init__(self, delay_seconds: float, *, sleep_fn: Callable[[float], None] = time.sleep, monotonic_fn: Callable[[], float] = time.monotonic):
        if delay_seconds < MIN_DELAY_SECONDS:
            raise ValueError(f"delay must be >= {MIN_DELAY_SECONDS}s (got {delay_seconds})")
        self.delay_seconds = delay_seconds
        self._sleep = sleep_fn
        self._monotonic = monotonic_fn
        self._next_allowed = 0.0

    def wait(self) -> None:
        now = self._monotonic()
        if now < self._next_allowed:
            self._sleep(self._next_allowed - now)
        self._next_allowed = self._monotonic() + self.delay_seconds


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def normalize_headers(headers: Any) -> dict[str, str]:
    if not headers:
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items()}


def is_cloudflare_challenge(http_status: int, headers: dict[str, str], body_preview: str) -> bool:
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if http_status in (403, 503):
        if "just a moment" in body_preview.lower() or "cf-chl-" in body_preview.lower():
            return True
    return False


def http_get(url: str, *, timeout: float = 25.0, user_agent: str = DEFAULT_USER_AGENT, max_bytes: int = MAX_LISTING_BYTES) -> HttpResponse:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise CollectorHttpError("invalid_url", None, f"HTTPS required: {url}")
    req = Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/html,application/json,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise CollectorHttpError("too_large", resp.status, f"response exceeds {max_bytes} bytes")
            return HttpResponse(url=url, status=resp.status, body=raw, headers=normalize_headers(resp.headers))
    except HTTPError as exc:
        headers = normalize_headers(exc.headers)
        preview = exc.read(4096).decode("utf-8", "replace")
        if is_cloudflare_challenge(exc.code, headers, preview):
            raise CollectorHttpError(
                "cloudflare_challenge_blocked",
                exc.code,
                f"HTTP {exc.code} Cloudflare challenge (cf-mitigated={headers.get('cf-mitigated', 'unknown')}, cf-ray={headers.get('cf-ray', 'unknown')})",
                headers=headers,
            ) from None
        raise CollectorHttpError(
            f"http_{exc.code}",
            exc.code,
            f"HTTP {exc.code} from {parsed.hostname}",
            headers=headers,
        ) from None
    except (URLError, TimeoutError, OSError) as exc:
        raise CollectorHttpError("network_error", None, f"network error: {type(exc).__name__}: {exc}") from None


def build_hsguru_url(
    base_url: str = HSGURU_REPLAYS_URL,
    *,
    format_id: int = 2,
    rank: str | None = "top_legend",
    patch: str | None = None,
    period: str | None = None,
    player_class: str | None = None,
    archetype: str | None = None,
    offset: int = 0,
) -> str:
    parsed = urlparse(base_url)
    existing = parse_qs(parsed.query, keep_blank_values=False)
    params: list[tuple[str, str]] = []
    for k, vals in existing.items():
        for v in vals:
            params.append((k, v))

    def set_if_absent(key: str, value: str | None) -> None:
        if value is not None and value != "" and key not in existing:
            params.append((key, value))

    set_if_absent("format", str(format_id))
    set_if_absent("rank", rank)
    resolved_period = period
    if not resolved_period and patch:
        # Patch labels like 37.2.2 map to HSGuru's period=patch_37.2.2 filter;
        # raw build numbers like 260263 are filtered post-fetch on metadata/XML.
        if re.fullmatch(r"\d+\.\d+(?:\.\d+)?", patch.strip()):
            resolved_period = f"patch_{patch.strip()}"
    set_if_absent("period", resolved_period)
    set_if_absent("player_class", player_class.upper() if player_class else None)
    if archetype and "player_deck_archetype[]" not in existing:
        params.append(("player_deck_archetype[]", archetype))
    if offset > 0 and "offset" not in existing:
        params.append(("offset", str(offset)))

    query = urlencode(params)
    return parsed._replace(query=query).geturl()


def canonicalize_replay_entry(row: dict[str, Any], *, default_source: str = "") -> dict[str, Any] | None:
    url = str(row.get("url") or "").strip()
    provider = str(row.get("provider") or "").strip().lower()
    external_id = str(row.get("external_id") or row.get("externalId") or "").strip()

    if url:
        parsed = urlparse(url)
        if parsed.scheme == "https" and parsed.hostname == "replays.firestoneapp.com":
            rid = parse_qs(parsed.query).get("reviewId", [""])[0].strip().lower()
            if REVIEW_UUID_RE.fullmatch(rid):
                provider = "firestone"
                external_id = rid
                url = f"https://replays.firestoneapp.com/?reviewId={rid}"
        elif parsed.scheme == "https" and parsed.hostname in ("hsreplay.net", "www.hsreplay.net"):
            m = re.fullmatch(r"/replay/([A-Za-z0-9]{10,40})/?", parsed.path)
            if m:
                provider = "hsreplay"
                external_id = m.group(1)
                url = f"https://hsreplay.net/replay/{external_id}/"
    elif provider == "firestone" and REVIEW_UUID_RE.fullmatch(external_id):
        external_id = external_id.lower()
        url = f"https://replays.firestoneapp.com/?reviewId={external_id}"
    elif provider == "hsreplay" and HSREPLAY_ID_RE.fullmatch(external_id):
        url = f"https://hsreplay.net/replay/{external_id}/"

    if provider not in ("firestone", "hsreplay") or not external_id or not url:
        return None

    return {
        "replay_key": f"{provider}:{external_id}",
        "provider": provider,
        "external_id": external_id,
        "url": url,
        "download_url": row.get("download_url"),
        "deck": row.get("deck"),
        "opponent": row.get("opponent"),
        "mode": row.get("mode"),
        "rank": row.get("rank"),
        "patch": row.get("patch"),
        "played": row.get("played"),
        "code": row.get("code"),
        "turns": row.get("turns"),
        "discovery_source": row.get("discovery_source") or row.get("catalog") or default_source,
        "discovered_at": row.get("discovered_at") or utc_now_iso(),
    }


class _AnchorExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            for k, v in attrs:
                if k == "href" and v:
                    self.hrefs.append(v)


def parse_hsguru_html(html_text: str, source_url: str) -> list[dict[str, Any]]:
    parser = _AnchorExtractor()
    parser.feed(html_text)
    candidates: list[str] = list(parser.hrefs)
    for m in FIRESTONE_URL_RE.finditer(html_text):
        candidates.append(f"https://replays.firestoneapp.com/?reviewId={m.group(1).lower()}")
    for m in HSREPLAY_URL_RE.finditer(html_text):
        candidates.append(f"https://hsreplay.net/replay/{m.group(1)}/")

    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for href in candidates:
        entry = canonicalize_replay_entry({"url": href}, default_source=source_url)
        if entry and entry["replay_key"] not in seen:
            seen.add(entry["replay_key"])
            rows.append(entry)
    return rows


def load_listing_file(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    raw = path.read_text(encoding="utf-8-sig")
    if suffix in (".html", ".htm"):
        return parse_hsguru_html(raw, source_url=str(path))

    data = json.loads(raw)
    raw_rows: list[dict[str, Any]] = []
    if isinstance(data, dict):
        items = data.get("replays", data.get("rows", [data]))
    elif isinstance(data, list):
        items = data
    else:
        return []

    for item in items:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("rows"), list):
            page_url = item.get("url") or str(path)
            captured = item.get("captured_at")
            for sub in item["rows"]:
                if isinstance(sub, dict):
                    merged = dict(sub)
                    merged.setdefault("discovery_source", page_url)
                    if captured:
                        merged.setdefault("discovered_at", captured)
                    raw_rows.append(merged)
        else:
            raw_rows.append(item)

    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for row in raw_rows:
        entry = canonicalize_replay_entry(row, default_source=str(path))
        if entry and entry["replay_key"] not in seen:
            seen.add(entry["replay_key"])
            entries.append(entry)
    return entries


def parse_robots_signals(robots_text: str) -> dict[str, Any]:
    content_signals: list[str] = []
    disallows: list[str] = []
    for raw_line in robots_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        lower = line.lower()
        if lower.startswith("content-signal:"):
            content_signals.append(line.split(":", 1)[1].strip())
        elif lower.startswith("disallow:"):
            rule = line.split(":", 1)[1].strip()
            if any(tok in rule for tok in ("/api", "?", "rank", "period", "offset", "page")):
                disallows.append(rule)
    return {
        "content_signals": content_signals,
        "relevant_disallows": sorted(set(disallows)),
    }


def probe_hsguru(
    source_url: str,
    *,
    http_get_fn: Callable[..., HttpResponse] = http_get,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "checked_at": utc_now_iso(),
        "source_url": source_url,
        "robots_url": HSGURU_ROBOTS_URL,
    }
    try:
        robots = http_get_fn(HSGURU_ROBOTS_URL)
        result["robots_status"] = robots.status
        result["robots"] = parse_robots_signals(robots.body.decode("utf-8", "replace"))
    except CollectorHttpError as exc:
        result["robots_status"] = exc.http_status
        result["robots_error"] = {"code": exc.status_code, "detail": exc.detail}

    try:
        resp = http_get_fn(source_url)
        text = resp.body.decode("utf-8", "replace")
        extracted = parse_hsguru_html(text, source_url)
        result["listing_probe"] = {
            "accessible": True,
            "http_status": resp.status,
            "server": resp.headers.get("server"),
            "content_type": resp.headers.get("content-type"),
            "bytes": len(resp.body),
            "replays_found_in_html": len(extracted),
            "dynamic_loading_placeholder": "Loading replays..." in text,
        }
    except CollectorHttpError as exc:
        result["listing_probe"] = {
            "accessible": False,
            "status_code": exc.status_code,
            "http_status": exc.http_status,
            "server": exc.headers.get("server"),
            "cf_mitigated": exc.headers.get("cf-mitigated"),
            "cf_ray": exc.headers.get("cf-ray"),
            "detail": exc.detail,
        }
    return result


def matches_patch_filter(
    patch_filter: str | None,
    *,
    build_number: str | int | None,
    listing_entry: dict[str, Any] | None = None,
) -> bool:
    if not patch_filter:
        return True
    tokens = [tok.strip() for tok in patch_filter.split(",") if tok.strip()]
    if not tokens:
        return True
    build_str = str(build_number).strip() if build_number is not None else ""
    allowed_builds: set[str] = set()
    patch_labels: set[str] = set()
    for tok in tokens:
        if tok in KNOWN_PATCH_BUILDS:
            allowed_builds.update(KNOWN_PATCH_BUILDS[tok])
            patch_labels.add(tok)
        elif tok.isdigit():
            allowed_builds.add(tok)
        else:
            patch_labels.add(tok)

    if build_str and build_str in allowed_builds:
        return True

    if listing_entry and patch_labels:
        listing_patch = str(listing_entry.get("patch") or "").strip()
        if listing_patch in patch_labels:
            return True
        source = str(listing_entry.get("discovery_source") or "")
        q = parse_qs(urlparse(source).query)
        periods = set(q.get("period", []))
        if any(p in periods or f"patch_{p}" in periods for p in patch_labels):
            return True
    return False


def extract_xml_identity(xml_data: bytes) -> dict[str, Any]:
    root = ET.fromstring(xml_data)
    game = root.find("Game")
    if root.tag != "HSReplay" or game is None:
        raise ValueError("not an HSReplay XML document")
    build = root.get("build") or game.get("buildNumber")
    seed_tag = game.find("GameEntity/Tag[@tag='2042']")
    seed = seed_tag.get("value") if seed_tag is not None else game.get("gameSeed")
    players = game.findall("Player")
    accounts = sorted(((p.get("accountHi"), p.get("accountLo")) for p in players), key=str)
    match_key = None
    if seed and len(accounts) == 2 and all(a not in (None, "", "0") and b not in (None, "", "0") for a, b in accounts):
        match_key = hashlib.sha256(json.dumps([build, seed, accounts]).encode("utf-8")).hexdigest()
    fmt = game.get("formatType", game.get("format"))
    game_type = game.get("gameType", game.get("type"))
    return {
        "build": str(build) if build else None,
        "format": str(fmt) if fmt is not None else None,
        "game_type": str(game_type) if game_type is not None else None,
        "ranked_standard_xml": str(fmt) == "2" and str(game_type) == "7",
        "game_seed": str(seed) if seed else None,
        "match_key": match_key,
        "game_ts": game.get("ts"),
        "game_attrib": dict(game.attrib),
    }


def load_state(state_path: Path) -> dict[str, Any]:
    if state_path.is_file():
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("schema_version", 1)
            data.setdefault("seen_ids", {})
            data.setdefault("seen_sha256", {})
            data.setdefault("seen_match_keys", {})
            data.setdefault("cycles", [])
            return data
    return {
        "schema_version": 1,
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "seen_ids": {},
        "seen_sha256": {},
        "seen_match_keys": {},
        "cycles": [],
    }


def verify_replay_import(
    xml_path: Path,
    *,
    provider: str,
    external_id: str,
    metadata_path: Path | None,
    import_output_dir: Path,
    python_executable: str = sys.executable,
) -> dict[str, Any]:
    cmd = [
        python_executable,
        "-B",
        str(REPO_ROOT / "cli.py"),
        "import-replay",
        "--file",
        str(xml_path.resolve()),
        "--provider",
        provider,
        "--id",
        external_id,
        "--output",
        str(import_output_dir.resolve()),
    ]
    if metadata_path and metadata_path.is_file():
        cmd.extend(["--metadata", str(metadata_path.resolve())])

    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
        return {
            "ok": False,
            "returncode": proc.returncode,
            "error": " | ".join(err_tail) if err_tail else f"exit code {proc.returncode}",
        }
    try:
        parsed = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return {
            "ok": False,
            "returncode": proc.returncode,
            "error": f"invalid_json_output: {exc}",
        }
    export_info = parsed.get("export") or {}
    return {
        "ok": True,
        "returncode": 0,
        "imported_replay_id": parsed.get("replay_id"),
        "events": parsed.get("events", 0),
        "control_kinds": parsed.get("control_kinds", {}),
        "decisions": export_info.get("decisions", 0),
        "training_samples": export_info.get("training_samples", 0),
        "limited_or_rejected": export_info.get("limited_or_rejected", 0),
        "sample_kinds": export_info.get("sample_kinds", {}),
        "issue_categories": export_info.get("issue_categories", {}),
    }


def _fetch_firestone_replay(
    entry: dict[str, Any],
    replay_dir: Path,
    *,
    limiter: RateLimiter,
    standard_only: bool,
    patch_filter: str | None,
    http_get_fn: Callable[..., HttpResponse],
) -> dict[str, Any]:
    external_id = entry["external_id"]
    review_url = replay_download.FIRESTONE_REVIEW.rstrip("/") + "/" + external_id
    limiter.wait()
    review_resp = http_get_fn(review_url, max_bytes=2 * 1024 * 1024)
    try:
        review = json.loads(review_resp.body.decode("utf-8"))
    except json.JSONDecodeError:
        return {"status": "invalid_metadata", "detail": "Firestone review endpoint did not return JSON"}

    if not isinstance(review, dict):
        return {"status": "not_found", "detail": "Firestone review metadata is null/unavailable"}

    meta_summary = {
        k: review.get(k)
        for k in (
            "gameFormat",
            "gameMode",
            "creationDate",
            "buildNumber",
            "playerClass",
            "opponentClass",
            "playerDecklist",
            "playerArchetypeId",
            "playerRank",
            "opponentRank",
            "result",
            "totalDurationTurns",
            "totalDurationSeconds",
            "coinPlay",
            "region",
            "allowGameShare",
        )
        if k in review
    }

    if review.get("allowGameShare") is False or review.get("allowGameShare") == 0:
        return {"status": "not_shared", "metadata": meta_summary, "detail": "allowGameShare disabled"}

    if standard_only and (
        str(review.get("gameFormat", "")).lower() != "standard"
        or str(review.get("gameMode", "")).lower() != "ranked"
    ):
        return {
            "status": "skipped_non_standard",
            "metadata": meta_summary,
            "detail": f"format={review.get('gameFormat')} mode={review.get('gameMode')}",
        }

    if not matches_patch_filter(patch_filter, build_number=review.get("buildNumber"), listing_entry=entry):
        return {
            "status": "skipped_patch_mismatch",
            "metadata": meta_summary,
            "detail": f"build={review.get('buildNumber')} does not match patch filter {patch_filter}",
        }

    replay_key = review.get("replayKey")
    if not replay_key or not isinstance(replay_key, str):
        return {"status": "missing_xml_key", "metadata": meta_summary, "detail": "no replayKey in metadata"}

    xml_url = "https://xml.firestoneapp.com/" + replay_key.lstrip("/")
    if urlparse(xml_url).hostname != "xml.firestoneapp.com":
        return {"status": "unsupported_download_host", "metadata": meta_summary, "detail": xml_url}

    limiter.wait()
    xml_resp = http_get_fn(xml_url, max_bytes=replay_download.MAX_BYTES)
    try:
        xml_data = replay_download.xml_bytes(xml_resp.body)
        xml_info = extract_xml_identity(xml_data)
    except replay_download.DownloadFailure as exc:
        return {"status": exc.status, "metadata": meta_summary, "detail": exc.detail}
    except (ET.ParseError, ValueError) as exc:
        return {"status": "invalid_xml", "metadata": meta_summary, "detail": str(exc)}

    if standard_only and not xml_info["ranked_standard_xml"]:
        return {
            "status": "skipped_non_standard_xml",
            "metadata": meta_summary,
            "xml_info": xml_info,
            "detail": f"xml format={xml_info['format']} gameType={xml_info['game_type']}",
        }

    replay_dir.mkdir(parents=True, exist_ok=True)
    xml_path = replay_dir / "source.xml"
    meta_path = replay_dir / "review.json"
    xml_path.write_bytes(xml_data)
    atomic_write_json(meta_path, meta_summary)

    return {
        "status": "downloaded",
        "metadata": meta_summary,
        "xml_path": str(xml_path.resolve()),
        "metadata_path": str(meta_path.resolve()),
        "bytes": len(xml_data),
        "sha256": sha256_bytes(xml_data),
        "build": xml_info["build"] or (str(review.get("buildNumber")) if review.get("buildNumber") is not None else None),
        "played_at": review.get("creationDate") or xml_info["game_ts"],
        "match_key": xml_info["match_key"],
        "xml_info": xml_info,
    }


def _fetch_hsreplay_replay(
    entry: dict[str, Any],
    replay_dir: Path,
    *,
    limiter: RateLimiter,
    standard_only: bool,
    patch_filter: str | None,
    http_get_fn: Callable[..., HttpResponse],
) -> dict[str, Any]:
    download_url = entry.get("download_url")
    if not download_url:
        limiter.wait()
        page_resp = http_get_fn(entry["url"], max_bytes=MAX_LISTING_BYTES)
        parser = replay_download.ReplayLinks()
        parser.feed(page_resp.body.decode("utf-8", "replace"))
        unique_links = sorted(set(parser.links))
        if len(unique_links) != 1:
            return {"status": "missing_download_link", "detail": f"found {len(unique_links)} XML links in page"}
        download_url = unique_links[0]

    host = urlparse(download_url).hostname
    if host != "hsreplaynet-replays.s3.amazonaws.com":
        return {"status": "unsupported_download_host", "detail": str(host)}

    limiter.wait()
    xml_resp = http_get_fn(download_url, max_bytes=replay_download.MAX_BYTES)
    try:
        xml_data = replay_download.xml_bytes(xml_resp.body)
        xml_info = extract_xml_identity(xml_data)
    except replay_download.DownloadFailure as exc:
        return {"status": exc.status, "detail": exc.detail}
    except (ET.ParseError, ValueError) as exc:
        return {"status": "invalid_xml", "detail": str(exc)}

    if standard_only and not xml_info["ranked_standard_xml"]:
        return {
            "status": "skipped_non_standard_xml",
            "xml_info": xml_info,
            "detail": f"xml format={xml_info['format']} gameType={xml_info['game_type']}",
        }

    if not matches_patch_filter(patch_filter, build_number=xml_info["build"], listing_entry=entry):
        return {
            "status": "skipped_patch_mismatch",
            "xml_info": xml_info,
            "detail": f"build={xml_info['build']} does not match patch filter {patch_filter}",
        }

    replay_dir.mkdir(parents=True, exist_ok=True)
    xml_path = replay_dir / "source.xml"
    xml_path.write_bytes(xml_data)
    return {
        "status": "downloaded",
        "metadata": {},
        "xml_path": str(xml_path.resolve()),
        "metadata_path": None,
        "bytes": len(xml_data),
        "sha256": sha256_bytes(xml_data),
        "build": xml_info["build"],
        "played_at": xml_info["game_ts"],
        "match_key": xml_info["match_key"],
        "xml_info": xml_info,
    }


def discover_entries(
    *,
    source_url: str,
    listing_files: list[Path],
    listing_dir: Path | None,
    max_pages: int,
    format_id: int,
    rank: str | None,
    patch: str | None,
    period: str | None,
    player_class: str | None,
    archetype: str | None,
    limiter: RateLimiter,
    http_get_fn: Callable[..., HttpResponse],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    entries_by_key: dict[str, dict[str, Any]] = {}
    discovery_events: list[dict[str, Any]] = []

    local_mode = bool(listing_files or listing_dir is not None)
    files: list[Path] = list(listing_files)
    if listing_dir is not None:
        if listing_dir.is_dir():
            for p in sorted(listing_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in (".json", ".html", ".htm"):
                    files.append(p)
        else:
            discovery_events.append({
                "source": str(listing_dir),
                "mode": "local_dir",
                "status": "missing_dir",
                "entries": 0,
            })

    if local_mode:
        if not files and listing_dir is not None and listing_dir.is_dir():
            discovery_events.append({
                "source": str(listing_dir),
                "mode": "local_dir",
                "status": "ok",
                "entries": 0,
            })
        for path in files:
            loaded = load_listing_file(path)
            discovery_events.append({
                "source": str(path),
                "mode": "local_file",
                "status": "ok",
                "entries": len(loaded),
            })
            for item in loaded:
                entries_by_key.setdefault(item["replay_key"], item)
        return list(entries_by_key.values()), discovery_events

    for page_idx in range(max_pages):
        url = build_hsguru_url(
            source_url,
            format_id=format_id,
            rank=rank,
            patch=patch,
            period=period,
            player_class=player_class,
            archetype=archetype,
            offset=page_idx * 20,
        )
        limiter.wait()
        try:
            resp = http_get_fn(url, max_bytes=MAX_LISTING_BYTES)
        except CollectorHttpError as exc:
            discovery_events.append({
                "source": url,
                "mode": "http",
                "status": exc.status_code,
                "http_status": exc.http_status,
                "detail": exc.detail,
            })
            break

        text = resp.body.decode("utf-8", "replace")
        if resp.headers.get("content-type", "").startswith("application/json"):
            payload = json.loads(text)
            rows_raw = payload.get("replays", payload) if isinstance(payload, dict) else payload
            page_entries = [
                e for r in (rows_raw if isinstance(rows_raw, list) else [])
                if isinstance(r, dict) and (e := canonicalize_replay_entry(r, default_source=url))
            ]
        else:
            page_entries = parse_hsguru_html(text, source_url=url)

        discovery_events.append({
            "source": url,
            "mode": "http",
            "status": "ok",
            "http_status": resp.status,
            "entries": len(page_entries),
            "dynamic_loading_placeholder": "Loading replays..." in text,
        })
        new_count = 0
        for item in page_entries:
            if item["replay_key"] not in entries_by_key:
                entries_by_key[item["replay_key"]] = item
                new_count += 1
        if new_count == 0:
            break

    return list(entries_by_key.values()), discovery_events


def run_collection_cycle(
    *,
    output_dir: Path,
    source_url: str = HSGURU_REPLAYS_URL,
    listing_files: list[Path] | None = None,
    listing_dir: Path | None = None,
    limit: int = 10,
    patch: str | None = None,
    period: str | None = None,
    rank: str | None = "top_legend",
    format_id: int = 2,
    player_class: str | None = None,
    archetype: str | None = None,
    max_pages: int = 1,
    delay: float = DEFAULT_DELAY_SECONDS,
    standard_only: bool = True,
    retry_failed: bool = False,
    verify_import: bool = False,
    http_get_fn: Callable[..., HttpResponse] = http_get,
    verify_import_fn: Callable[..., dict[str, Any]] = verify_replay_import,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    state_path = output_dir / "state.json"
    state = load_state(state_path)
    limiter = RateLimiter(delay, sleep_fn=sleep_fn)

    started_at = utc_now_iso()
    entries, discovery_events = discover_entries(
        source_url=source_url,
        listing_files=listing_files or [],
        listing_dir=listing_dir,
        max_pages=max_pages,
        format_id=format_id,
        rank=rank,
        patch=patch,
        period=period,
        player_class=player_class,
        archetype=archetype,
        limiter=limiter,
        http_get_fn=http_get_fn,
    )

    counts: Counter[str] = Counter()
    import_counts: Counter[str] = Counter()
    total_decisions = 0
    total_training_samples = 0
    issue_totals: Counter[str] = Counter()
    halted_providers: set[str] = set()
    cycle_replays: list[dict[str, Any]] = []
    attempted = 0

    for entry in entries:
        rkey = entry["replay_key"]
        provider = entry["provider"]
        external_id = entry["external_id"]

        if provider in halted_providers:
            counts["skipped_provider_halted"] += 1
            continue

        prior = state["seen_ids"].get(rkey)
        if prior:
            prior_status = prior.get("status")
            prior_xml_ok = prior_status != "downloaded" or (
                prior.get("xml_path") and Path(prior["xml_path"]).is_file()
            )
            needs_import = verify_import and prior_status == "downloaded" and prior_xml_ok and not prior.get("import_verification")
            can_retry = retry_failed and prior_status in RETRYABLE_STATUSES
            if prior_xml_ok and not can_retry and not needs_import:
                counts["skipped_already_seen"] += 1
                continue
            if needs_import:
                imp_dir = output_dir / "imported" / provider / external_id
                imp_res = verify_import_fn(
                    Path(prior["xml_path"]),
                    provider=provider,
                    external_id=external_id,
                    metadata_path=Path(prior["metadata_path"]) if prior.get("metadata_path") else None,
                    import_output_dir=imp_dir,
                )
                prior["import_verification"] = imp_res
                prior["updated_at"] = utc_now_iso()
                import_counts["ok" if imp_res.get("ok") else "failed"] += 1
                if imp_res.get("ok"):
                    total_decisions += int(imp_res.get("decisions", 0))
                    total_training_samples += int(imp_res.get("training_samples", 0))
                    issue_totals.update(imp_res.get("issue_categories") or {})
                counts["verified_cached"] += 1
                cycle_replays.append({"replay_key": rkey, "status": "verified_cached", "import_verification": imp_res})
                state["updated_at"] = utc_now_iso()
                atomic_write_json(state_path, state)
                continue

        if limit > 0 and attempted >= limit:
            break
        attempted += 1

        replay_dir = output_dir / "replays" / provider / external_id
        try:
            if provider == "firestone":
                outcome = _fetch_firestone_replay(
                    entry,
                    replay_dir,
                    limiter=limiter,
                    standard_only=standard_only,
                    patch_filter=patch,
                    http_get_fn=http_get_fn,
                )
            else:
                outcome = _fetch_hsreplay_replay(
                    entry,
                    replay_dir,
                    limiter=limiter,
                    standard_only=standard_only,
                    patch_filter=patch,
                    http_get_fn=http_get_fn,
                )
        except CollectorHttpError as exc:
            outcome = {"status": exc.status_code, "http_status": exc.http_status, "detail": exc.detail}

        status = outcome["status"]
        if status in CIRCUIT_BREAKER_STATUSES:
            halted_providers.add(provider)

        record: dict[str, Any] = {
            "replay_key": rkey,
            "provider": provider,
            "external_id": external_id,
            "url": entry["url"],
            "discovery_source": entry.get("discovery_source"),
            "listing_deck": entry.get("deck"),
            "listing_rank": entry.get("rank"),
            "checked_at": utc_now_iso(),
            **outcome,
        }

        if status == "downloaded":
            digest = outcome["sha256"]
            mkey = outcome.get("match_key")
            dup_of = state["seen_sha256"].get(digest) or (state["seen_match_keys"].get(mkey) if mkey else None)
            if dup_of and dup_of != rkey:
                record["status"] = "duplicate_match"
                record["duplicate_of"] = dup_of
                status = "duplicate_match"
            else:
                state["seen_sha256"][digest] = rkey
                if mkey:
                    state["seen_match_keys"][mkey] = rkey
                if verify_import:
                    imp_dir = output_dir / "imported" / provider / external_id
                    imp_res = verify_import_fn(
                        Path(outcome["xml_path"]),
                        provider=provider,
                        external_id=external_id,
                        metadata_path=Path(outcome["metadata_path"]) if outcome.get("metadata_path") else None,
                        import_output_dir=imp_dir,
                    )
                    record["import_verification"] = imp_res
                    import_counts["ok" if imp_res.get("ok") else "failed"] += 1
                    if imp_res.get("ok"):
                        total_decisions += int(imp_res.get("decisions", 0))
                        total_training_samples += int(imp_res.get("training_samples", 0))
                        issue_totals.update(imp_res.get("issue_categories") or {})

        if replay_dir.is_dir():
            atomic_write_json(replay_dir / "download.json", record)

        state["seen_ids"][rkey] = record
        state["updated_at"] = utc_now_iso()
        atomic_write_json(state_path, state)
        counts[status] += 1
        cycle_replays.append({
            "replay_key": rkey,
            "status": status,
            "build": record.get("build"),
            "played_at": record.get("played_at"),
            "detail": record.get("detail"),
            "import_verification": record.get("import_verification"),
        })

    summary = {
        "started_at": started_at,
        "finished_at": utc_now_iso(),
        "output_dir": str(output_dir),
        "patch_filter": patch,
        "standard_only": standard_only,
        "limit": limit,
        "discovered": len(entries),
        "attempted": attempted,
        "discovery_events": discovery_events,
        "halted_providers": sorted(halted_providers),
        "status_counts": dict(counts),
        "import_verification": {
            "enabled": verify_import,
            "counts": dict(import_counts),
            "total_decisions": total_decisions,
            "total_training_samples": total_training_samples,
            "issue_categories": dict(issue_totals),
        },
        "total_seen_ids": len(state["seen_ids"]),
        "total_unique_matches": len(state["seen_match_keys"]),
        "replays": cycle_replays,
    }

    state["cycles"].append({k: v for k, v in summary.items() if k != "replays"})
    state["cycles"] = state["cycles"][-100:]
    state["updated_at"] = utc_now_iso()
    atomic_write_json(state_path, state)
    atomic_write_json(output_dir / "latest-run.json", summary)
    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-url", default=HSGURU_REPLAYS_URL, help="HSGuru replays URL to probe/fetch when no local listing is supplied")
    parser.add_argument("--listing-file", action="append", type=Path, default=[], help="Local HSGuru listing JSON or HTML file (repeatable)")
    parser.add_argument("--listing-dir", type=Path, default=None, help="Directory of HSGuru listing JSON/HTML files to scan each cycle")
    parser.add_argument("--limit", type=int, default=10, help="Max new replays to process per cycle (0 = unlimited)")
    parser.add_argument("--patch", default=None, help="Patch label (e.g. 37.2.2) or client build number(s) (e.g. 260263,258741)")
    parser.add_argument("--period", default=None, help="Explicit HSGuru period query parameter (e.g. past_day, patch_37.2.2)")
    parser.add_argument("--rank", default="top_legend", help="HSGuru rank filter (default: top_legend)")
    parser.add_argument("--format-id", type=int, default=2, help="HSGuru format id (2=Standard, 1=Wild, 4=Twist)")
    parser.add_argument("--player-class", default=None, help="Optional HSGuru player_class filter (e.g. MAGE, DRUID)")
    parser.add_argument("--archetype", default=None, help="Optional HSGuru player_deck_archetype[] filter")
    parser.add_argument("--max-pages", type=int, default=1, help="Max HSGuru listing pages to fetch per cycle")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output directory (default: .work/hsguru-replays)")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY_SECONDS, help=f"Polite delay between HTTP requests in seconds (min {MIN_DELAY_SECONDS}s)")
    parser.add_argument("--allow-non-standard", action="store_true", help="Do not filter out non-Ranked-Standard replays")
    parser.add_argument("--retry-failed", action="store_true", help="Retry previously failed transient entries")
    parser.add_argument("--verify-import", action="store_true", help="Run cli.py import-replay on each newly downloaded replay")
    parser.add_argument("--daemon", action="store_true", help="Run continuously on a fixed interval")
    parser.add_argument("--interval-minutes", type=float, default=30.0, help="Minutes between cycles in --daemon mode")
    parser.add_argument("--max-cycles", type=int, default=0, help="Optional cycle limit in --daemon mode (0 = unlimited)")
    parser.add_argument("--probe-only", action="store_true", help="Only probe HSGuru URL and robots.txt, then exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.delay < MIN_DELAY_SECONDS:
        parser.error(f"--delay must be >= {MIN_DELAY_SECONDS} seconds")
    if args.limit < 0:
        parser.error("--limit must be >= 0")
    if args.max_pages < 1:
        parser.error("--max-pages must be >= 1")
    if args.interval_minutes < 0:
        parser.error("--interval-minutes must be >= 0")

    if args.probe_only:
        probe_url = build_hsguru_url(
            args.source_url,
            format_id=args.format_id,
            rank=args.rank,
            patch=args.patch,
            period=args.period,
            player_class=args.player_class,
            archetype=args.archetype,
        )
        result = probe_hsguru(probe_url)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 0 if result.get("listing_probe", {}).get("accessible") else 2

    stop_requested = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    if args.daemon:
        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

    cycle = 0
    while True:
        cycle += 1
        summary = run_collection_cycle(
            output_dir=args.output_dir,
            source_url=args.source_url,
            listing_files=args.listing_file,
            listing_dir=args.listing_dir,
            limit=args.limit,
            patch=args.patch,
            period=args.period,
            rank=args.rank,
            format_id=args.format_id,
            player_class=args.player_class,
            archetype=args.archetype,
            max_pages=args.max_pages,
            delay=args.delay,
            standard_only=not args.allow_non_standard,
            retry_failed=args.retry_failed,
            verify_import=args.verify_import,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)

        if not args.daemon:
            break
        if args.max_cycles > 0 and cycle >= args.max_cycles:
            break
        if stop_requested:
            break

        sleep_seconds = max(0.0, args.interval_minutes * 60.0)
        deadline = time.monotonic() + sleep_seconds
        while not stop_requested and time.monotonic() < deadline:
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
        if stop_requested:
            break

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
