"""Run the original PPO loss and sampler with a portable optimizer, explicit rules and atomic resumes."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
import time,os,multiprocessing as mp,sys,platform,hashlib
from run import HERE,LIB,ROOT_WORK,RECORD,CFG,outdir,load,write,require,sha
import pilot as p, update, warm
import torch

def setup(exe,scratch,spec,rules):
    p.arena.ROOT=HERE/'engine'/rules
    p.setup_worker(Path(exe),scratch,spec)

def cpu(s):
    if torch.is_tensor(s):return s.detach().cpu()
    if isinstance(s,dict):return {k:cpu(v)for k,v in s.items()}
    if isinstance(s,list):return [cpu(v)for v in s]
    if isinstance(s,tuple):return tuple(cpu(v)for v in s)
    return s

def knobs(a):
    require(a.pause_after>=0,"--pause-after must be nonnegative")
    if a.full:
        require(a.games==4 and a.eval_pairs==1,'--full sets both counts, omit --games and --eval-pairs')
        a.games,a.eval_pairs=10016,100
    require(2<=a.games<=10016 and a.games%2==0,'use an even count from 2 to 10016')
    require(1<=a.workers<=64 and 1<=a.eval_pairs<=1000,'bad worker or evaluation size')
    require(a.confirm_long or (a.games<=16 and a.eval_pairs<=4),'long training requires --confirm-long')
    # The original training folds and evaluation seeds remain untouched. Non-archival runs get fresh ranges.
    key=a.key;spec=load(HERE/'configs'/f'{key}.json')
    archive=(a.rules=='training' and a.start=='base')
    if a.rules=='hotfix':spec.update(ruleset=CFG['ruleset'],engine_sha256=CFG['engine_files'])
    if not archive:
        offset=(1000000 if a.start=='published' else 0)+(2000000 if a.rules=='hotfix' else 0)
        spec['training_seed_base']+=40000000+offset
        spec['evaluation_seed_base']+=40000000+offset
    spec['eval_pairs']=a.eval_pairs
    return dict(key=key,slug=RECORD[key]['slug'],start=a.start,workers=a.workers,rules=a.rules,device=a.device,
                games=a.games,eval_pairs=a.eval_pairs,spec=spec,python=platform.python_version(),torch=str(torch.__version__),
                source=sha(HERE/'sha256.json'),full_teacher=(a.games>16))
def train(a,exe):
    torch.set_num_threads(1);torch.set_num_interop_threads(1)
    torch.backends.cuda.matmul.allow_tf32=False
    settings=knobs(a)
    if a.resume:
        dest=a.resume.resolve()
        require(dest.is_relative_to(ROOT_WORK.resolve()) and (dest/'run.json').is_file(),'Need an existing .work/ppo-1216 training directory')
        require(load(dest/'run.json')==settings,'Repeat original flags and environment for resume')
        require(not (dest/'receipt.json').exists(),'Run already closed. Read receipt.json')
    else:
        dest=outdir('train-'+a.key)
    require(a.device=='cpu' or torch.cuda.is_available(),'CUDA unavailable. Use a CUDA PyTorch build, or select --device cpu explicitly.')
    print('Output',dest,flush=True)
    # One writer per run even if a remote session or another agent retries.
    with (dest/'writer.lock').open('a+b') as lock:
        if sys.platform=='win32':
            import msvcrt
            lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not a.resume:write(dest/'run.json',settings)
        _run(a,exe,settings,dest)

def _run(a,exe,z,dest):
    scratch=dest/'rollouts';scratch.mkdir(exist_ok=True)
    key=a.key;slug=z['slug'];spec=z['spec'];opp=spec['opponents']
    assert not any(spec['tools'].values()) and len(opp)==4
    require(all(sha(HERE/'engine'/a.rules/n)==v for n,v in spec['engine_sha256'].items()),'engine mismatched')
    run=p.create_run(slug,spec,scratch)
    prior=10016 if a.start=='published' else 0
    original=LIB/run.info['weight']
    parent=HERE/'weights'/f'{key}.pt' if prior else original
    state=dest/'last.pt';trained=dest/(slug+'-ppo.pt')
    device=a.device
    if a.resume and state.is_file():
        check=p.load_weights(state)
        require(check['settings']==z,'Resume state/config mismatch')
        weights=check['model'];run.completed=check['local_completed']
        run.receipts,run.faults,run.updates=check['games'],check['faults'],check['updates']
        require([g['slot']for g in run.receipts]==list(range(run.completed)),'Noncontiguous history')
    elif prior:
        check=p.load_weights(HERE/'state'/f'{key}.pt')
        require(check['completed']==prior and sha(parent)==check['policy_sha256'],'Resume identity mismatch')
        weights=p.load_weights(parent)['model']
    else:
        check=None
        if key=='warm':
            if z['full_teacher'] and device!='cuda':raise ValueError('Historical full teacher training requires CUDA. Use --start published to skip distillation.')
            warm.prepare(run,spec,dest,smoke=not z['full_teacher'])
        weights=run.policy.model.state_dict()
    run.policy.model.load_state_dict(weights,strict=True)
    for net in (run.policy.model,run.reference.model,run.critic):net.to(device).eval()
    run.reference.model.requires_grad_(False)
    run.optimizer=torch.optim.AdamW([dict(params=run.policy.model.parameters(),lr=spec['policy_lr']),
        dict(params=run.critic.parameters(),lr=spec['value_lr'])],weight_decay=0.)
    if check is not None:
        run.critic.load_state_dict(check['critic'],strict=True)
        run.optimizer.load_state_dict(check['optimizer'])
    del weights,check
    initial=(dest/'teacher-student.pt') if key=='warm' and not prior else parent
    initial_hash=sha(initial)
    ref_hash=sha(original)
    def checkpoint(stage):
        w=p.make_checkpoint(run,run.base,stage)
        w['model']=cpu(w['model'])
        w['training'].update(method='portable_ppo',parent=initial.name,initial_sha256=initial_hash,
          reference_sha256=ref_hash,completed_games=prior+run.completed,new_games=run.completed,
          ruleset=spec['ruleset'],core=spec['engine_sha256']['SabberStoneCore.dll'],start=a.start)
        return w
    tic=time.monotonic()
    workers=a.workers
    begin_updates=len(run.updates)
    with ProcessPoolExecutor(workers,mp_context=mp.get_context('spawn'),initializer=setup,initargs=(exe,scratch,spec,a.rules))as pool:
        for stage,threshold in enumerate([512,2048,5008,10016],start=1):
            limit=min(a.games,threshold)
            while run.completed<limit:
                old=run.completed;n=min(spec['rollout_batch'],limit-old)
                snap=scratch/'snapshot.pt'
                p.save_weights(snap,dict(checkpoint(stage),pilot_value=cpu(run.critic.state_dict())))
                seed=spec['training_seed_base']
                todo=[dict(slot=i,seed=seed+i,seat=i%2,opponent=opp[(i//2)%len(opp)])for i in range(old,old+n)]
                batch=[];rows=[];errors=[]
                for retry in range(4):
                    games,bad,traj=p.gather(pool,slug,f'train-{old}-{retry}',snap,todo,workers)
                    batch.extend(games);rows.extend(traj);errors.extend(bad)
                    if not bad:break
                    todo=[dict(slot=q['slot'],seed=seed+20000*(retry+1)+q['slot'],seat=q['seat'],opponent=q['opponent'])for q in bad]
                if len(batch)!=n or len(rows)!=n or sorted(g['slot']for g in batch)!=list(range(old,old+n)):
                    write(dest/'unresolved.json',errors)
                    raise RuntimeError('Missing terminal, see unresolved.json. No optimizer step for this batch.')
                update_args=(run.policy,run.critic,run.reference,run.optimizer,rows,spec,seed+old)
                metrics=(p.optimize(*update_args) if device=='cpu' else update.optimize(*update_args,device))
                require(metrics['decisions']>0 and metrics['gradient_steps']>0,'Empty update')
                run.receipts+=sorted(batch,key=lambda g:g['slot']);run.completed+=n
                run.updates.append(dict(metrics,first=old,n=n,failed=len(errors)));run.faults.extend(errors)
                progress=dict(new_games=run.completed,target=a.games,total_games=prior+run.completed,
                  updates=len(run.updates),failed_attempts=len(run.faults),last=metrics,
                  phases=dict(sum((Counter(g['learned'])for g in run.receipts),Counter())),
                  sample_seconds_since_launch=round(time.monotonic()-tic,2))
                p.save_weights(state,dict(settings=z,local_completed=run.completed,
                    model=cpu(run.policy.model.state_dict()),optimizer=cpu(run.optimizer.state_dict()),
                    critic=cpu(run.critic.state_dict()),games=run.receipts,faults=run.faults,updates=run.updates))
                write(dest/'progress.json',progress)
                print(key,run.completed,'/',a.games,'decisions',metrics['decisions'],'discarded',len(run.faults),flush=True)
                if a.pause_after and len(run.updates)-begin_updates>=a.pause_after:
                    print('PAUSED before final evaluation. Use --resume',dest,'with the same training flags and omit --pause-after.',flush=True)
                    return
            if run.completed==limit:
                p.save_weights(trained,checkpoint(stage))
                p.save_weights(dest/f'policy-{prior+limit}.pt',checkpoint(stage))
            if a.games<=threshold:break
        # Do not change opponent weights (even when a frozen opponent shares the learner's deck).
        run.info=dict(run.info,weight=str(parent.resolve()))
        p.evaluate(pool,run,spec,dest,workers)
    ev=load(dest/(slug+'-evaluation.json'))
    ok=ev['stats']['complete_pairs']==a.eval_pairs and not ev['opening_mismatches']
    receipt=dict(key=key,additional=run.completed,prior=prior,discarded=len(run.faults),model=trained.name,
                 sha256=sha(trained),eval_base=parent.name,eval_base_sha=sha(parent),
                 eval_complete=ok,paired_stats=ev['stats'],rules=spec['ruleset'],device=device)
    write(dest/'receipt.json',receipt)
    print('Receipt',dest/'receipt.json',flush=True)
    require(ok and run.completed==a.games,'Incomplete paired evaluation. Inspect receipt.json and evaluation telemetry.')

