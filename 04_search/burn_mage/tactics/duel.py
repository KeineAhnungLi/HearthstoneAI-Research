"""Offline matched pairs across registered Mage decks. The policy receives only actor observations."""
import os,sys,time,argparse,json,hashlib,traceback,subprocess
from pathlib import Path
from collections import Counter
H=Path(__file__).resolve().parent
R=H.parent
sys.path.insert(0,str(R/'variants'))
import arena_compare as ac
for k in ('TMP','TEMP','TMPDIR','DOTNET_CLI_HOME'):os.environ[k]=str(R/'temp')
for k in ('MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','DOTNET_PROCESSOR_COUNT','DOTNET_CLI_TELEMETRY_OPTOUT'):os.environ[k]='1'
sys.path[:0]=[str(R),str(R/'model'),str(ac.BUILD/'hearthstone/solostone'),str(ac.OTHER),str(R/'math')]
def read(p):return json.loads(p.read_bytes())
def write(p,x):
    p.parent.mkdir(exist_ok=True,parents=True);tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(x,ensure_ascii=False,separators=(',',':')),encoding='utf8');os.replace(tmp,p)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def screen(v):
    c=v['context'];e={x['ref']:x for x in c['entities']}
    def player(p):
        x=e[p['hero']];wp=e.get(p.get('weapon'),{})
        d=dict(hp=x['health']+(x.get('armor')or 0),mana=p['mana'],maxmana=p['maxMana'],size=p['handCount'],
           weapon=wp.get('id'),secret=p.get('secretCount'),deck=p['deck'])
        d['board']=[[e[r]['id'],e[r].get('atk'),e[r].get('health'),[f for f in ('taunt','frozen','shield','dormant','lifesteal') if e[r].get(f)]]for r in p['field']]
        return d
    us,them=c['players']
    return dict(us=player(us),them=player(them),hand=[[e[k].get('id'),e[k].get('cost')]for k in us['hand']])
def play(br,arena,session_class,spec,mage,other,policy,mode,only=None):
    seat=spec['seat']; pair=(mage,other)if seat==1 else (other,mage)
    raw=br.send(dict(command='new',seed=spec['seed'],decks=[d[1]for d in pair]))
    seatmap={pl['entity']:j+1 for j,pl in enumerate(raw['players'])}
    start=arena.digest([[c.get('id')for c in pl['hand']]for pl in raw['players']])
    trace=[];first=None;ss=session_class(br);cost=0
    tool=policy(mode) if policy else None
    while not raw['over']:
        assert raw['ruleset']==spec['rule'] and not raw['faulted'] and len(trace)<580
        pos=seatmap[raw['current']]
        obs=ss.observe(snapshot=raw)
        assert not obs['turn_layer']['context_limitations']
        model,_,known=pair[pos-1]
        v=arena.project(obs['input'],known)
        c=v['context'];acts=v['legal_actions'];e={b['ref']:b['id'] for b in c['entities']}
        if c['phase']!='mulligan' and first is None:first=seatmap[raw['turnOwner']]
        proposal=model.choose(v) if len(acts)>1 else {'action_index':0,'ranking':[{'action_index':0,'probability':1.}]}
        base=proposal['action_index']
        decision={'index':base,'reason':'bc'}
        if tool and pos==seat:
            t=time.perf_counter()
            decision=tool.choose({'input':v,'schema_version':1,'turn_layer':{'context_limitations':[]}},proposal)
            cost+=time.perf_counter()-t
            if only is not None and only!=len(trace)+1:decision={'index':base,'reason':'bc'}
        idx=decision['index']
        assert isinstance(idx,int) and idx>=0 and v['legal_mask'][idx]
        item=dict(turn=c['turn'],seat=pos,phase=c['phase'],view=arena.digest(v),count=len(acts),
           action=ac.action_record(v,idx,e),bc=ac.action_record(v,base,e) if idx!=base else None,meta=decision)
        if pos==seat:
            item['state']=screen(v)
            item['bcprob']=round(proposal['ranking'][0]['probability'],4)
        trace.append(item)
        raw=br.send(dict(command='act',revision=raw['revision'],index=idx))
    result=raw['players'][seat-1]['result']
    assert first and not raw['faulted'] and result in arena.POINTS
    return dict(spec=spec,opening=start,first=first,result=result,last=raw['turn'],trace=trace,planner_s=round(cost,4))
def worker(args):
    import torch,arena
    from ai_contract import EngineSession
    from deck_policy import PolicyRunner
    torch.set_num_threads(1);arena.ROOT=ac.BUILD/'bridge';arena.HERO['mage']='HERO_08'
    policy=None
    if args.mode!='plain':
        from tactics.policy import Decision
        policy=Decision
    base=read(ac.OUT/'manifest.json')
    assert all(sha(arena.ROOT/k)==v for k,v in base['engine'].items())
    protocol=read(ac.OTHER/'protocol.json')
    rivals={}
    for name,(hero,slug)in ac.RIVALS.items():
        f=ac.OTHER/(slug+'.pt')
        assert sha(f)==base['opponents'][name]['checkpoint_sha256']
        rivals[name]=arena.bound(PolicyRunner(f),hero,base['opponents'][name]['cards'])
    scripts=[H/'duel.py',R/'model/deck_policy.py',ac.OTHER/'arena.py']
    if policy:scripts+=[H/f for f in ('policy.py','instant.py','horizon.py')]+[R/'math/burn_planner.py',R/'math/finish_window.py']
    checks={f.name:sha(f)for f in scripts if f.exists()}
    out=H/args.label/args.mode;out.mkdir(exist_ok=True,parents=True)
    with (out/f'engine-{args.slot}.log').open('a',encoding='utf8') as log,torch.inference_mode():
        br=None;errors=[]
        try:
            for j,t in enumerate(read(R/'variants/targets.json')):
                if j%args.workers!=args.slot or args.ids and t['id'] not in args.ids:continue
                ident=t['id'];runner,mhash,why=ac.candidate_checkpoint(ident,PolicyRunner)
                assert why is None
                mage=arena.bound(runner,'mage',t['cards'])
                for i,opp in enumerate(rivals):
                    if args.opp and opp not in args.opp:continue
                    for offset in range(args.n):
                        seed=args.start+100*j+20*i+offset
                        for seat in [1,2]:
                            spec=dict(deck=ident,opponent=opp,seed=seed,seat=seat,mode=args.mode,rule=protocol['version'],
                              files=checks,mage=mhash,deck_hash=arena.digest(t['cards']),base=arena.digest(base))
                            f=out/f'{ident}-{opp}-{seed}-{seat}.json'
                            if f.exists():
                                old=read(f);assert old['spec']==spec
                                continue
                            try:
                                if br is None:br=arena.Bridge(ac.RUNTIME,log)
                                g=play(br,arena,EngineSession,spec,mage,rivals[opp],policy,args.mode)
                                write(f,g)
                                print(f.name,g['result'],len(g['trace']),round(g['planner_s'],3),flush=True)
                            except Exception as err:
                                errors.append(f.name);traceback.print_exc()
                                if br:br.close();br=None
                                if len(errors)>=3:raise
        finally:
            if br:br.close()
        if errors:raise RuntimeError(errors)
def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['plain','full','tempo','burst','safe'])
    p.add_argument('--start',type=int,default=91700000)
    p.add_argument('--label',default='confirmation')
    p.add_argument('--n',type=int,default=2,choices=range(1,21))
    p.add_argument('--ids',nargs='+')
    p.add_argument('--opp',nargs='+')
    p.add_argument('--workers',type=int,default=3,choices=[1,2,3,4])
    p.add_argument('--slot',type=int,default=-1)
    a=p.parse_args()
    if a.slot>=0:return worker(a)
    out=H/a.label/a.mode;out.mkdir(parents=True,exist_ok=True)
    jobs=[]
    for i in range(a.workers):
        stream=(out/f'worker-{i}.log').open('a',encoding='utf8')
        job=subprocess.Popen([sys.executable,'-B','-u',*sys.argv,'--slot',str(i)],stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        jobs.append((job,stream))
    statuses=[]
    for job,f in jobs:statuses.append(job.wait());f.close()
    print(statuses,len(list(out.glob('m*.json'))))
    if any(statuses):raise SystemExit(1)
if __name__=='__main__':main()
