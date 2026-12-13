"""Resumable downloads from explicitly shared public replay links. No ID discovery.

HSReplay may require its normal browser page to obtain the download link. In that
case provide the page's current XML link as download_url; never fabricate keys.
Signed URLs are used in memory and are not copied into result manifests.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import time
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 64 * 1024 * 1024
FIRESTONE_REVIEW = 'https://itkmxena7k2kkmkgpevc6skcie0tlwmk.lambda-url.us-west-2.on.aws/'


class DownloadFailure(Exception):
    def __init__(self, status, detail):
        self.status, self.detail = status, detail
        super().__init__(detail)


def get(url):
    if urlparse(url).scheme != 'https':
        raise DownloadFailure('invalid_url', 'HTTPS required')
    try:
        with urlopen(Request(url, headers={'User-Agent': 'SoloStone-Research/1.0', 'Accept-Encoding': 'gzip'}), timeout=30) as response:
            body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES: raise DownloadFailure('too_large', 'download exceeds 64 MiB')
        if body.startswith(b'\x1f\x8b'):
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as f: body = f.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES: raise DownloadFailure('too_large', 'expanded download exceeds 64 MiB')
        return body
    except HTTPError as exc:
        body = exc.read(4096).decode('utf-8', 'replace')
        status = 'browser_verification_required' if 'Just a moment' in body or 'cf-chl-' in body else 'http_' + str(exc.code)
        detail = 'HTTP ' + str(exc.code)
        match = re.search(r'<Code>([^<]+)</Code>', body)
        if match: detail += ' ' + match.group(1)
        raise DownloadFailure(status, detail) from None
    except (URLError, TimeoutError, OSError):
        raise DownloadFailure('network_error', 'connection failed; retry explicitly') from None


def xml_bytes(body):
    if body.startswith(b'PK'):
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                files = [f for f in z.infolist() if not f.is_dir()]
                if len(files) != 1 or files[0].file_size > MAX_BYTES:
                    raise DownloadFailure('unsupported_zip', 'expected one bounded replay file')
                body = z.read(files[0])
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise DownloadFailure('invalid_zip', 'provider returned an unreadable replay ZIP') from None
    if b'<!ENTITY' in body.upper(): raise DownloadFailure('invalid_xml', 'entity declarations are not supported')
    try: root = ET.fromstring(body)
    except ET.ParseError: raise DownloadFailure('invalid_xml', 'not parseable XML') from None
    if root.tag != 'HSReplay' or root.find('Game') is None:
        raise DownloadFailure('invalid_xml', 'not an HSReplay document')
    return body


class ReplayLinks(HTMLParser):
    def __init__(self): super().__init__(); self.links = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs); href = a.get('href', '')
        if tag == 'a' and '.hsreplay.xml' in urlparse(href).path:
            self.links.append(href)


def identity(url):
    p = urlparse(url)
    if p.scheme != 'https': raise ValueError('public replay must use HTTPS')
    if p.hostname == 'hsreplay.net':
        m = re.fullmatch(r'/replay/([A-Za-z0-9]{10,40})/?', p.path)
        if m: return 'hsreplay', m.group(1)
    if p.hostname == 'replays.firestoneapp.com':
        rid = parse_qs(p.query).get('reviewId', [''])[0]
        if re.fullmatch(r'[a-f0-9-]{36}', rid): return 'firestone', rid
    raise ValueError('unsupported public replay URL')


def fetch_one(entry, folder, retry_failed=False, *, review_metadata=None):
    provider, external = identity(entry['url'])
    folder = Path(folder) / provider / external; folder.mkdir(parents=True, exist_ok=True)
    result = {'provider': provider, 'external_id': external, 'url': entry['url'],
              'discovered_at': entry.get('discovered_at'), 'discovery_source': entry.get('discovery_source'),
              'checked_at': datetime.now(timezone.utc).isoformat()}
    xml = folder / 'source.xml'; meta = folder / 'download.json'
    if meta.is_file() and not retry_failed and not entry.get('download_url'):
        old = json.loads(meta.read_text('utf-8'))
        if old.get('status') != 'downloaded': return old | {'cached':True}
    if xml.is_file() and meta.is_file():
        old = json.loads(meta.read_text('utf-8'))
        if old.get('status') == 'downloaded' and old.get('sha256') == hashlib.sha256(xml.read_bytes()).hexdigest():
            return old | {'cached': True}
    try:
        download = entry.get('download_url')
        if provider == 'firestone':
            review = review_metadata if review_metadata is not None else json.loads(get(FIRESTONE_REVIEW + '/' + external))
            if not isinstance(review, dict): raise DownloadFailure('missing_review', 'metadata unavailable')
            result['metadata'] = {k: review[k] for k in ('gameFormat', 'gameMode', 'creationDate', 'buildNumber',
                'playerClass', 'opponentClass', 'playerDecklist', 'playerArchetypeId') if k in review}
            if review.get('allowGameShare') is False:
                raise DownloadFailure('not_shared', 'sharing disabled')
            key = review.get('replayKey')
            if not key or not isinstance(key, str): raise DownloadFailure('missing_xml_key', 'no replayKey')
            download = 'https://xml.firestoneapp.com/' + key.lstrip('/')
        elif not download:
            parser = ReplayLinks(); parser.feed(get(entry['url']).decode('utf-8'))
            if len(set(parser.links)) != 1: raise DownloadFailure('missing_download_link', 'no unique XML link in public page')
            download = parser.links[0]
        host = urlparse(download).hostname
        if host not in ('xml.firestoneapp.com', 'hsreplaynet-replays.s3.amazonaws.com'):
            raise DownloadFailure('unsupported_download_host', 'not a verified provider download host')
        data = xml_bytes(get(download)); xml.write_bytes(data)
        r = ET.fromstring(data); g = r.find('Game')
        result.update(status='downloaded', xml_path=str(xml.resolve()), bytes=len(data),
                      sha256=hashlib.sha256(data).hexdigest(), build=r.get('build'), game=dict(g.attrib),
                      xml_counts=dict(Counter(x.tag for x in r.iter())))
    except DownloadFailure as exc:
        result.update(status=exc.status, detail=exc.detail)
    meta.write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf-8')
    return result


def batch(manifest, output, limit=20, retry_failed=False):
    entries = json.loads(Path(manifest).read_text('utf-8-sig'))
    entries = entries.get('replays', []) if isinstance(entries, dict) else entries
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    results = []; seen = set()
    for entry in entries:
        key = identity(entry['url'])
        if key in seen: continue
        seen.add(key)
        if len(results) >= limit: break
        result = fetch_one(entry, output, retry_failed); results.append(result)
        print(json.dumps({k:result.get(k) for k in ('provider','external_id','status','bytes','detail')}, ensure_ascii=False), flush=True)
        (output/'download-index.json').write_text(json.dumps({'replays':results}, ensure_ascii=False, indent=2), 'utf-8')
        if result['status'] in ('browser_verification_required', 'http_429') and not result.get('cached'): break
        if not result.get('cached'): time.sleep(1)
    return results


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('manifest', type=Path)
    p.add_argument('--output', type=Path, default=ROOT/'local/public-replays'); p.add_argument('--limit', type=int, default=20)
    p.add_argument('--retry-failed',action='store_true')
    a = p.parse_args(); batch(a.manifest, a.output, a.limit, a.retry_failed)
