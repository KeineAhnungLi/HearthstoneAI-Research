"""Same-deck rank comparison with identical seeds and swaps for every pairing."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import combinations
from pathlib import Path
import json

import torch

from swiss_league import entrants, fixture, write


def run(args):
    torch.set_num_threads(1)
    roster,runners=entrants(args.models)
    groups={}
    for i,r in roster.items():
        groups.setdefault(r['class_name'],{})[r['rank_cohort']]=i
    if len(groups)!=3 or any(set(g)!={'top1000','legend','all'} for g in groups.values()):
        raise ValueError('Expected all nine ranked checkpoints.')
    config=dict(roster=roster,seeds=args.seeds,lethal_ms=args.lethal_ms,turn_safety=True,swapped=True)
    args.output.mkdir(parents=True,exist_ok=True)
    path=args.output/'config.json'
    if path.exists() and json.loads(path.read_text('utf-8'))!=config:
        raise ValueError('Existing matrix configuration differs.')
    write(path,config)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        todo={}
        for cls,group in groups.items():
            for left,right in combinations(('top1000','legend','all'),2):
                for seed in args.seeds:
                    folder=args.output/cls/f'{left}-vs-{right}'/f'seed-{seed}'
                    folder.mkdir(parents=True,exist_ok=True)
                    path=folder/'result.json'
                    if not path.exists():
                        todo[pool.submit(fixture,group[left],group[right],seed,runners,args.bridge.resolve(),
                                         folder,True,True,args.lethal_ms,True)]=path
        for task in as_completed(todo):
            path=todo[task];result=task.result()
            write(path,result)
            print(path.parent.relative_to(args.output),result['status'],[g['winner'] for g in result.get('games',[])],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('--models',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--bridge',type=Path,required=True)
    p.add_argument('--seeds',nargs='+',type=int,default=[314221,315221,316221,317221])
    p.add_argument('--workers',type=int,default=4)
    p.add_argument('--lethal-ms',type=int,default=120)
    run(p.parse_args())
