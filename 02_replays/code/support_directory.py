"""Fixed-snapshot membership and runtime support are separate facts."""
import json
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SupportDirectory:
    def __init__(self, catalog=None):
        self.engine = {c['id']: c for c in json.loads((ROOT/'data/engine-catalog.json').read_text('utf-8'))}
        catalog = Path(catalog or ROOT.parent/'01_engine/data/catalog.sqlite').resolve()
        with sqlite3.connect(catalog.as_uri() + '?mode=ro', uri=True) as db:
            self.cards = {c['id']: c for (s,) in db.execute('SELECT data FROM cards') for c in [json.loads(s)]}
        self.rows = {cid: self.describe(cid) for cid in self.cards}
        self.supported = {cid for cid, row in self.rows.items() if row['deckable']}

    def describe(self, cid):
        c, e = self.cards.get(cid), self.engine.get(cid)
        if c is None: reason = 'catalog_missing'
        elif cid == 'TIME_052': reason = 'excluded_by_user'
        elif not c['collectible']: reason = 'not_collectible'
        elif not c['standardPool']: reason = 'outside_fixed_standard'
        elif c['bannedInStandard']: reason = 'banned_in_snapshot'
        elif e is None: reason = 'engine_definition_missing'
        elif not e['implemented']: reason = 'effect_not_implemented'
        else: reason = 'supported'
        return {'id':cid, 'name':c['name'] if c else cid, 'status':reason,
                'catalogPresent':c is not None, 'standardPool':bool(c and c['standardPool']),
                'standardLegal':bool(c and c['standardLegal']), 'enginePresent':e is not None,
                'implemented':bool(e and e['implemented']), 'deckable':reason == 'supported',
                'runtimeVerified':False}

    def report(self):
        rows = [r for r in self.rows.values() if r['standardPool']]
        return {'scope':'fixed standard snapshot; runtime definitions, not full card playtests',
                'counts':dict(Counter(r['status'] for r in rows)), 'standardPoolCount':len(rows),
                'standardLegalCount':sum(r['standardLegal'] for r in rows),
                'supportedCount':len(self.supported), 'cards':rows}


if __name__ == '__main__':
    report = SupportDirectory().report()
    (ROOT/'data/support-directory.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='cards'},ensure_ascii=False))
