"""Bounded parallel public downloads with per-replay checkpoints and aggregation."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from collections import Counter
import hashlib
import json
import time
from pathlib import Path
from datetime import datetime

from public_replay_month import collect, BEIJING


def write(path, data):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')
    for attempt in range(14):
        try:tmp.replace(path);break
        except PermissionError:
            if attempt==13:raise
            time.sleep(min(1,0.1*(attempt+1)))


def run(manifest, output, start, end, workers=4):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    entries=json.loads(Path(manifest).read_text('utf-8'))['replays']
    entries=list({e['url']:e for e in entries}.values())
    old=json.loads((output/'month-index.json').read_text('utf-8')) if (output/'month-index.json').exists() else {}
    completed={r['url']:r for r in old.get('replays',[]) if r['status'] not in ('network_error','http_429','browser_verification_required','worker_error')}
    lower=datetime.fromisoformat(start).replace(tzinfo=BEIJING).isoformat()
    upper=datetime.fromisoformat(end).replace(tzinfo=BEIJING).isoformat()
    if old and (old.get('window_start_beijing')!=lower or old.get('window_end_exclusive_beijing')!=upper):
        raise ValueError('Use a new output folder for a different date window')
    todo=iter(e for e in entries if e['url'] not in completed)
    halted=False
    def one(e):
        key=hashlib.sha256(e['url'].encode()).hexdigest()[:24]
        folder=output/'jobs'/key;folder.mkdir(parents=True,exist_ok=True)
        write(folder/'input.json',{'replays':[e]})
        report=collect(folder/'input.json',folder,start,end,delay=0.2)
        return report['replays'][0]
    def checkpoint():
        rows=[completed[e['url']] for e in entries if e['url'] in completed]
        report={'window_start_beijing':lower,'window_end_exclusive_beijing':upper,'manifest_links':len(entries),
                'processed':len(rows),'status_counts':dict(Counter(r['status'] for r in rows)),
                'halted_on_provider_limit':halted,'replays':rows}
        write(output/'month-index.json',report)
        write(output/'download-index.json',{'replays':[r['download'] for r in rows if r['status']=='downloaded']})
        return report
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending={}
        next_checkpoint=time.monotonic()+3
        def feed():
            while not halted and len(pending)<workers:
                e=next(todo,None)
                if e is None:break
                pending[pool.submit(one,e)]=e
        feed()
        while pending:
            done,_=wait(pending,return_when=FIRST_COMPLETED)
            for task in done:
                entry=pending.pop(task)
                try:r=task.result()
                except Exception as exc:r=dict(entry,status='worker_error',detail=type(exc).__name__)
                completed[entry['url']]=r
                if r['status'] in ('http_429','browser_verification_required'):halted=True
            if halted or time.monotonic()>=next_checkpoint:
                checkpoint()
                next_checkpoint=time.monotonic()+3
            feed()
    final=checkpoint()
    latest=json.loads(Path(manifest).read_text('utf-8'))['replays']
    if not halted and {e['url'] for e in latest}-{e['url'] for e in entries}:
        return run(manifest,output,start,end,workers)
    return final


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('manifest');p.add_argument('--output',required=True)
    p.add_argument('--start',required=True);p.add_argument('--end',required=True);p.add_argument('--workers',type=int,default=4)
    a=p.parse_args()
    if not 1<=a.workers<=4:raise ValueError('workers must be 1..4')
    r=run(a.manifest,a.output,a.start,a.end,a.workers)
    print(json.dumps({k:v for k,v in r.items() if k!='replays'}),flush=True)
