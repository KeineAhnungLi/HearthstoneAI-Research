import json, re, os, secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler,HTTPServer
token=secrets.token_hex(12)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path!='/'+token:return self.send_error(404)
        self.send_response(200);self.send_header('Content-Type','text/html;charset=utf-8');self.end_headers()
        self.wfile.write(b'<html><title>Local replay index</title><form method=post><textarea aria-label="Public metadata" name="rows"></textarea><button>Save batch</button></form></html>')
    def do_POST(self):
        try:
            if self.path!='/'+token or self.headers.get('Origin')!='http://127.0.0.1:18745':raise ValueError('origin')
            n=int(self.headers['Content-Length'])
            if n>2500000:raise ValueError('size')
            arr=json.loads(parse_qs(self.rfile.read(n).decode())['rows'][0])
            assert 0<len(arr)<1500
            save=[]
            for r in arr:
                u=urlsplit(r['url'])
                assert u.scheme=='https' and u.hostname in ('replays.firestoneapp.com','hsreplay.net','www.hsreplay.net')
                assert all(isinstance(k,str) and len(k)<500 for k in r.values())
                save.append({k:v for k,v in r.items() if k in ('deck','mode','played','rank','url','code','catalog','opponent','turns')})
            path=Path(__file__).parent/('hsguru-'+secrets.token_hex(5)+'.json')
            path.with_suffix('.tmp').write_text(json.dumps(save,ensure_ascii=False),encoding='utf-8')
            os.replace(path.with_suffix('.tmp'),path)
        except Exception as e:
            return self.send_error(400, type(e).__name__)
        self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers()
        self.wfile.write(f'<p>Saved {len(save)} to {path.name}</p><form method=post><textarea aria-label="Public metadata" name="rows"></textarea><button>Save batch</button></form>'.encode())
print('http://127.0.0.1:18745/'+token,flush=True)
HTTPServer(('127.0.0.1',18745),Handler).serve_forever()

