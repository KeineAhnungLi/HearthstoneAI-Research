"""Loopback-only inbox for public listing rows copied through normal browser UI."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import json
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent / 'local/public-replays-overnight-1119'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def page(self, message=''):
        body = ('<!doctype html><meta charset="utf-8"><title>Public replay inbox</title>'
                '<h1>Public replay inbox</h1><p>' + message + '</p>'
                '<form method="post"><label for="payload">Listing pages JSON</label>'
                '<textarea id="payload" name="payload" rows="8" cols="80"></textarea>'
                '<button type="submit">Save listing pages</button></form>').encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.page()

    def do_POST(self):
        if self.headers.get('Origin') not in (None, f'http://127.0.0.1:{self.server.server_port}'):
            self.send_error(403)
            return
        n = int(self.headers.get('Content-Length', 0))
        if not 0 < n <= 8_000_000:
            self.send_error(413)
            return
        try:
            pages = json.loads(parse_qs(self.rfile.read(n).decode())['payload'][0])
            if not isinstance(pages, list):
                raise ValueError()
            dest = ROOT/'listing-pages.json'
            old = json.loads(dest.read_text('utf-8')) if dest.exists() else []
            known = {(x['url'], tuple(r['url'] for r in x['rows'])) for x in old}
            for page in pages:
                if urlparse(page['url']).hostname != 'www.hsguru.com':
                    raise ValueError()
                if any(urlparse(r['url']).hostname not in ('hsreplay.net','replays.firestoneapp.com') for r in page['rows']):
                    raise ValueError()
                key = page['url'], tuple(r['url'] for r in page['rows'])
                if key not in known:
                    old.append(dict(page, captured_at=datetime.now(timezone.utc).isoformat()))
                    known.add(key)
            dest.write_text(json.dumps(old, ensure_ascii=False, indent=2), 'utf-8')
            rows = {}
            for page in old:
                for row in page['rows']:
                    rows.setdefault(row['url'],dict(row,discovery_source=page['url'],discovered_at=page['captured_at']))
            (ROOT/'public-links.json').write_text(json.dumps({'replays':list(rows.values())},ensure_ascii=False,indent=2),'utf-8')
            self.page(f'Saved {len(old)} pages, {len(rows)} unique replay links.')
        except (ValueError,KeyError,TypeError):
            self.send_error(400, 'Invalid listing data')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT)
    parser.add_argument('--port', type=int, default=8771)
    args = parser.parse_args()
    ROOT = args.output.resolve()
    ROOT.mkdir(parents=True, exist_ok=True)
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
