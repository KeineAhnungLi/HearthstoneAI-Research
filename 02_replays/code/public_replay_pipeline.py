"""Explicit public-link manifest -> cached XML -> standard policy dataset.

Does not log in, scrape a global replay inventory or retrain existing models.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from public_replay_download import batch
from public_replay_import import ingest, write, ROOT


def merge_indices(paths, output):
    rows=[];seen_ids=set();seen_hashes=set()
    for path in paths:
        for row in json.loads(Path(path).read_text('utf-8'))['replays']:
            if row.get('training_scope')!='standard' or row.get('status')!='exported':continue
            rid=row['replay_id'];digest=row.get('source_sha256')
            if rid in seen_ids or digest and digest in seen_hashes:continue
            seen_ids.add(rid)
            if digest:seen_hashes.add(digest)
            rows.append(row)
    write(output,{'replays':rows,'limits':['Different provider encodings of the same game still require cross-source identity checking.']})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('manifest',type=Path)
    p.add_argument('--downloads',type=Path,default=ROOT/'local/public-replays')
    p.add_argument('--output',type=Path,default=ROOT/'local/training-public')
    p.add_argument('--since',default='2026-11-01');p.add_argument('--limit',type=int,default=20)
    p.add_argument('--retry-failed',action='store_true');p.add_argument('--merge-index',type=Path)
    p.add_argument('--policies',type=Path)
    a=p.parse_args();batch(a.manifest,a.downloads,a.limit,a.retry_failed)
    results=ingest(a.downloads/'download-index.json',a.output,a.since,a.policies)
    if a.merge_index:merge_indices([a.merge_index,a.output/'standard-dataset-index.json'],a.output/'combined-standard-dataset-index.json')
    print(json.dumps({'status':dict(Counter(r['status'] for r in results)),
        'samples':sum(r.get('samples',0) for r in results),'mulligans':sum(r.get('mulligans',0) for r in results),
        'limited_decisions':sum(r.get('limited_decisions',0) for r in results)},ensure_ascii=False))
