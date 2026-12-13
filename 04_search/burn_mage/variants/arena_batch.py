import argparse,os,sys,json,subprocess
from pathlib import Path
base=Path(__file__).resolve().parent
def run():
    p=argparse.ArgumentParser()
    p.add_argument('--base-only',action='store_true')
    p.add_argument('--workers',type=int,default=3,choices=[1,2,3,4])
    p.add_argument('--count',type=int,default=2)
    args=p.parse_args()
    entries=json.loads((base/'targets.json').read_bytes())
    ids=[t['id'] for t in entries]
    batch='baseline' if args.base_only else 'paired'
    procs=[]
    for i in range(args.workers):
        output=(base/f'{batch}-{i}.log').open('w',encoding='utf8')
        cmd=[sys.executable,'-B','-u',str(base/'arena_compare.py'),'--count',str(args.count),'--ids',*ids[i::args.workers]]
        if args.base_only:cmd+=['--base-only']
        procs.append((subprocess.Popen(cmd,stdout=output,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)),output))
    codes=[]
    for proc,out in procs:codes.append(proc.wait());out.close()
    failures=[]
    for g in ids:
        f=base/'arena_results'/('deck-'+g)/('baseline.json' if args.base_only else 'summary.json')
        if not f.exists() or json.loads(f.read_bytes())['all']['baseline' if args.base_only else 'variant']['games']!=6*args.count:failures.append(g)
    print('exit codes',codes,'missing',failures)
    if any(codes) or failures:raise SystemExit(1)
if __name__=='__main__':run()
