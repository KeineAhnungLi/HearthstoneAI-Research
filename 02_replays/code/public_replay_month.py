"""Verify exact game dates before downloading explicitly discovered public links.

No guessed replay IDs; inputs must come from public listings or shared links.
HSReplay upload URLs are retained as unresolved, never treated as replay IDs.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import json
import re
from pathlib import Path
import time
import xml.etree.ElementTree as ET

from public_replay_download import get, identity, fetch_one, FIRESTONE_REVIEW, DownloadFailure

BEIJING = timezone(timedelta(hours=8))


def verify_xml(row, lower, upper):
    download = row.get('download') or {}
    if download.get('status') != 'downloaded':
        return
    game = download.get('game')
    if game is None:
        game = ET.parse(download['xml_path']).getroot().find('Game').attrib
    fmt = game.get('formatType', game.get('format'))
    mode = game.get('gameType', game.get('type'))
    row['xml_ranked_standard'] = fmt == '2' and mode == '7'
    if not row['xml_ranked_standard']:
        row['status'] = 'not_ranked_standard'
    stamp = game.get('ts', '')
    if 'T' in stamp:
        date = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if date.tzinfo is None:
            row.update(status='unverified_xml_timezone', date_verified=False)
        elif not lower <= date < upper:
            row.update(status='outside_date_window', date_verified=False)
        else:
            row['played_beijing'] = date.astimezone(BEIJING).isoformat()
            row['date_evidence'] = 'XML Game.ts'
            row['date_verified'] = True
    else:
        if not row.get('date_verified'):
            row.update(status='needs_exact_game_date', date_verified=False)
        elif download.get('provider') == 'firestone':
            row['date_evidence'] = 'Firestone creationDate; XML has clock time only'
        else:
            row['date_evidence'] = 'HSReplay upload match_start; XML has clock time only'


def collect(manifest, output, start, end, *, delay=0.5):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    entries = json.loads(Path(manifest).read_text('utf-8-sig'))
    entries = entries.get('replays', []) if isinstance(entries, dict) else entries
    lower = datetime.fromisoformat(start).replace(tzinfo=BEIJING)
    upper = datetime.fromisoformat(end).replace(tzinfo=BEIJING)
    report = json.loads((output/'month-index.json').read_text('utf-8')) if (output/'month-index.json').exists() else {}
    cached = {r['url']:r for r in report.get('replays',[])} if report.get('window_start_beijing') == lower.isoformat() and report.get('window_end_exclusive_beijing') == upper.isoformat() else {}
    results, seen = [], set()
    for entry in entries:
        if entry['url'] in seen:
            continue
        seen.add(entry['url'])
        previous = cached.get(entry['url'])
        if previous and previous['status'] not in ('network_error','http_429','browser_verification_required','invalid_zip'):
            saved = previous.get('download') or {}
            if previous['status'] != 'downloaded' or Path(saved.get('xml_path','')).is_file():
                results.append(previous)
                continue
        row = dict(entry)
        try:
            if entry['url'].startswith('https://hsreplay.net/uploads/upload/'):
                page = get(entry['url']).decode('utf-8')
                context_match = re.search(r'<script[^>]*id="react_context"[^>]*>(.*?)</script>', page, re.S)
                context = json.loads(context_match.group(1)) if context_match else {}
                row['provider_context'] = {k:context[k] for k in ('status','error','canonical_url','build','game_type','match_start','shortid') if k in context}
                if context.get('canonical_url') and context.get('replay_url'):
                    date = datetime.fromisoformat(context['match_start'].replace('Z', '+00:00'))
                    if date.tzinfo is None:
                        raise ValueError('game date lacks timezone')
                    row['played_beijing'] = date.astimezone(BEIJING).isoformat()
                    if lower <= date < upper:
                        resolved = dict(entry, url=context['canonical_url'], download_url=context['replay_url'])
                        row['download'] = fetch_one(resolved, output, retry_failed=True)
                        row['date_verified'] = True
                        row['status'] = row['download']['status']
                    else:
                        row['status'] = 'outside_date_window'
                else:
                    row['status'] = 'provider_processing_error' if context.get('error') else 'unresolved_upload_link'
                provider = 'resolved_upload'
            else:
                provider, rid = identity(entry['url'])
            if provider == 'resolved_upload':
                pass
            elif provider == 'hsreplay':
                row['download'] = fetch_one(entry, output, retry_failed=True)
                row['status'] = row['download']['status']
            else:
                meta = json.loads(get(FIRESTONE_REVIEW + '/' + rid))
                row['metadata'] = {k:meta.get(k) for k in (
                    'creationDate', 'gameMode', 'gameFormat', 'playerClass',
                    'opponentClass', 'buildNumber')}
                if meta.get('allowGameShare') is False or meta.get('allowGameShare') == 0:
                    row['status'] = 'not_shared'
                else:
                    date = datetime.fromisoformat(meta['creationDate'].replace('Z', '+00:00'))
                    if date.tzinfo is None:
                        raise ValueError('game date lacks timezone')
                    row['played_beijing'] = date.astimezone(BEIJING).isoformat()
                    if not lower <= date < upper:
                        row['status'] = 'outside_date_window'
                    elif meta.get('gameFormat') != 'standard' or meta.get('gameMode') != 'ranked':
                        row['status'] = 'not_ranked_standard'
                    else:
                        row['date_verified'] = True
                        row['download'] = fetch_one(entry, output, retry_failed=True, review_metadata=meta)
                        row['status'] = row['download']['status']
        except ValueError as exc:
            row['status'] = 'unresolved_upload_link' if '/uploads/upload/' in entry['url'] else 'invalid_metadata_or_link'
        except (KeyError, TypeError):
            row['status'] = 'invalid_metadata'
        except DownloadFailure as exc:
            row.update(status=exc.status, detail=exc.detail)
        verify_xml(row, lower, upper)
        results.append(row)
        report = {'window_start_beijing': lower.isoformat(), 'window_end_exclusive_beijing':upper.isoformat(),
                  'discovered': len(results), 'status_counts':dict(Counter(r['status'] for r in results)),
                  'date_verified':sum(bool(r.get('date_verified')) for r in results),
                  'replays':results}
        (output/'month-index.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
        (output/'download-index.json').write_text(json.dumps({'replays':[r['download'] for r in results if r.get('download') and r['status'] == 'downloaded']}, ensure_ascii=False, indent=2), 'utf-8')
        print(json.dumps({k:row.get(k) for k in ('url','status','played_beijing')}, ensure_ascii=False), flush=True)
        if row['status'] in ('http_429','browser_verification_required'):
            break
        if delay:
            time.sleep(delay)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--start', required=True, help='Inclusive Beijing calendar date')
    parser.add_argument('--end', required=True, help='Exclusive Beijing calendar date')
    args = parser.parse_args()
    collect(args.manifest, args.output, args.start, args.end)
