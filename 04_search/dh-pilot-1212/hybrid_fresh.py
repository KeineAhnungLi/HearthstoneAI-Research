"""Predeclare an independent paired block after the first four seeds."""
import hybrid_match as runner
import argparse,traceback,time,sys,json
from hybrid_selective import Selective
from hybrid_build import BIN
from pilot_entry import load_pilot,HERE,CHECKPOINTS,VERSION
from watfin_faces import rules
from run_pilot import write,code_id,read
from hybrid_development import inspect
import hybrid_development as dev
from hybrid_proof import token

SEEDS=[12128201,12128202,12128203,12128204,12128205,12128206]
ARMS=['base','proof','hybrid','selective']
folder=runner.OUT/'pair2'
def lock():
    folder.mkdir(parents=True,exist_ok=True)
    prior=read(runner.OUT/'pair1/protocol.json')
    original=code_id([BIN]+[HERE/k for k in prior['inputs'] if k!='Bridge.dll'])
    assert original==prior['inputs']
    meta=dict(prior,seeds=SEEDS,arms=ARMS,inputs={**original,**code_id([HERE/'hybrid_selective.py',HERE/'hybrid_fresh.py'])})
    if (folder/'protocol.json').exists():assert meta==read(folder/'protocol.json')
    else:write(folder/'protocol.json',meta)
def main():
    lock()
    parser=argparse.ArgumentParser()
    parser.add_argument('--shard',type=int,default=0)
    parser.add_argument('--shards',type=int,default=1)
    parser.add_argument('--init',action='store_true')
    parser.add_argument('--dev',action='store_true')
    args=parser.parse_args()
    if args.init:return
    m,_,be=load_pilot(); runner.sim.DLL=BIN;runner.Strategy=Selective
    with runner.sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        if args.dev:
            dev.Strategy=Selective;dev.OUT=folder
            for case in ['Q01','Q02','Q02b','Q03','Q06','Q06b','Q04']:inspect(b,m,case,cat)
            return
        for k,seed in enumerate(SEEDS):
            if k%args.shards!=args.shard:continue
            for seat in (1,2):
                for arm in ARMS:
                    if (folder/f'{seed}_{seat}_{arm}.json').exists():continue
                    try:runner.play(b,m,cat,seed,seat,arm,folder)
                    except Exception as exc:
                        traceback.print_exc(limit=5)
                        write(folder/f'{seed}_{seat}_{arm}.fault',dict(error=repr(exc)[:320]))
if __name__=='__main__':main()
