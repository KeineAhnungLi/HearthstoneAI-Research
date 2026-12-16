"""Use the frozen worker, score-only references, and a new seed schedule.
A failed training slot uses a new seed but retains the planned seat and opponent.
Evaluation retains complete same-seed four-game blocks only; no replacement by outcome.
"""
import argparse, time, json, os, shutil, multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from collections import Counter
import pilot as p
import warm,update

def main():
    arg=argparse.ArgumentParser()
    arg.add_argument('--runtime',type=Path,required=True)
    arg.add_argument('--out',type=Path,required=True)
    arg.add_argument('--workers',type=int,default=4)
    arg.add_argument('--smoke',action='store_true')
    a=arg.parse_args()
    specs=json.loads((p.ROOT/'five-protocol.json').read_bytes())
    slug,=specs['train_decks']
    if a.smoke: specs.update(games_by_stage=[4],rollout_batch=4,eval_pairs=1)
    t0=time.monotonic()
    out=a.out.resolve();work=out.parent/(out.name+'-rollouts')
    for folder in (out,work):folder.mkdir(exist_ok=True,parents=True)
    p.save_json(out/'five-protocol.json',specs)
    p.torch.set_num_threads(1);p.torch.set_num_interop_threads(1)
    run=p.create_run(slug,specs,work)
    warm.prepare(run,specs,out,a.smoke)
    seed=specs['training_seed_base']; opp=specs['opponents']
    target=sum(specs['games_by_stage'])
    audit=out/(slug+'-games.jsonl')
    def write(obj):
        with audit.open('a',encoding='utf8') as f:f.write(json.dumps(obj,separators=(',',':'))+'\n')
    with ProcessPoolExecutor(a.workers,mp_context=mp.get_context('spawn'),initializer=p.setup_worker,initargs=(a.runtime.resolve(),work,specs)) as pool:
        reason='complete'
        for st,amount in enumerate(specs['games_by_stage']):
            finish=run.completed+amount
            while run.completed<finish:
                if time.monotonic()-t0>18100:
                    reason='wall_budget'
                    break
                old=run.completed
                n=min(specs['rollout_batch'],finish-old)
                payload=warm.checkpoint(run,run.base,st+1)
                payload['pilot_value']=run.critic.state_dict()
                snap=work/'snapshot.pt'
                p.save_weights(snap,payload)
                todo=[dict(slot=i,seed=seed+i,seat=i%2,opponent=opp[(i//2)%len(opp)]) for i in range(old,old+n)]
                chunk=[];batch=[];bad=[]
                for retry in range(4):
                    games,faults,samples=p.gather(pool,slug,f'train-{old}-{retry}',snap,todo,a.workers)
                    chunk+=games;batch+=samples;bad+=faults
                    if not faults:break
                    todo=[dict(slot=g['slot'],seat=g['seat'],opponent=g['opponent'],seed=seed+20000*(retry+1)+g['slot']) for g in faults]
                if len(chunk)!=n or len(batch)!=n:
                    write(dict(faults=bad));reason='repeated_engine_failure'
                    break
                if len(set(x['slot'] for x in chunk))!=n:raise ValueError('duplicated slots')
                run.faults.extend(bad);run.receipts.extend(chunk);run.completed+=n
                stats=update.optimize(run.policy,run.critic,run.reference,run.optimizer,batch,specs,seed+old,run.dev)
                run.updates.append(dict(stats,first=old,n=n,failed=len(bad)))
                write(dict(samples=chunk,faults=bad))
                progress=dict(target=target,slug=slug,accepted=run.completed,discarded=len(run.faults),updates=run.updates,
                    elapsed=round(time.monotonic()-t0,1),phases=dict(sum((Counter(x['learned']) for x in run.receipts),Counter())))
                p.save_json(out/'progress.json',progress)
                print(slug,run.completed,'of',target,'faults',len(run.faults),'minutes',round(progress['elapsed']/60,2),flush=True)
            if run.completed:
                weights=warm.checkpoint(run,run.base,st+1)
                p.save_weights(out/(slug+'-ppo.pt'),weights)
                p.save_weights(out/(slug+'-'+str(run.completed)+'.pt'),weights)
                p.save_weights(out/'resume.pt',dict(critic=run.critic.state_dict(),optimizer=run.optimizer.state_dict(),completed=run.completed,model=weights['model'],next_seed=seed+run.completed))
            if reason!='complete':break
        if run.completed:
            p.evaluate(pool,run,specs,out,a.workers)
            jobs=[dict(seed=specs["evaluation_seed_base"]+i,slot=i*2+s,seat=s,
                       opponent=opp[i%len(opp)],arm="student") for i in range(specs["eval_pairs"]) for s in (0,1)]
            studied,student_faults,_=p.gather(pool,slug,"eval-student",out/"teacher-student.pt",jobs,a.workers)
            p.save_json(out/"student-evaluation.json",dict(games=studied,faults=student_faults,
                        checkpoint_sha256=p.digest(out/"teacher-student.pt")))
        p.save_json(out/'receipt.json' ,dict(slug=slug,accepted=run.completed,discarded=len(run.faults),seconds=time.monotonic()-t0,reason=reason,target=target))
if __name__=='__main__':main()

