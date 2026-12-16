"""Offline entry point for the six PPO policies. No downloads or automatic long jobs."""
from pathlib import Path
import sys,os,json,subprocess,shutil,hashlib,datetime,uuid,argparse,gzip,platform
if not __debug__:raise SystemExit('Use Python without -O; safety checks require assertions.')
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
LIB=HERE/'common'
sys.dont_write_bytecode=True
sys.path[:0]=[str(HERE),str(LIB)]
for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','DOTNET_PROCESSOR_COUNT','DOTNET_CLI_TELEMETRY_OPTOUT','PYTHONDONTWRITEBYTECODE','DOTNET_NOLOGO'):os.environ[k]='1'
ROOT_WORK=ROOT/'.work'/'ppo-1216'
def load(p):return json.loads(p.read_bytes())
def write(p,v):
    tmp=p.with_suffix(p.suffix+'.writing')
    tmp.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf8',newline='\n')
    os.replace(tmp,p)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def require(b,msg):
    if not b:raise ValueError(msg)
def outdir(name):
    d=ROOT_WORK/(name+'-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    d.mkdir(parents=True,exist_ok=False)
    return d
def check():
    pins=load(HERE/'sha256.json')
    for n,v in pins.items():
        f=HERE/n
        require(f.is_file() and sha(f)==v,'Missing or modified '+n)
    exe=shutil.which('dotnet')
    require(exe,'Install .NET 10 runtime and set PATH')
    net=subprocess.check_output([exe,'--list-runtimes'],encoding='utf8')
    require('Microsoft.NETCore.App 10.' in net,'Missing .NET 10 runtime')
    return exe
RECORD=load(HERE/'registry.json')
CFG=load(HERE/'protocol.json')
RIVALS={'dh':'dh-v6-refit-fixed','dhDynamic':'dh-v6-refit-adaptive','dhB':'old-dh-90b8bd5b6ab8','blood':'old-blood-c21bc8aea3cb'}
KEYS=[*RECORD,'minionBC','student',*RIVALS]
def doctor(exe):
    import torch,deck_policy,arena
    torch.set_num_threads(1)
    print(platform.system(),platform.machine(),'Python',platform.python_version(),'Torch',torch.__version__,'CUDA',torch.cuda.is_available())
    if torch.cuda.is_available():print('Device',torch.cuda.get_device_name(0))
    for k,meta in RECORD.items():
        pp=HERE/'weights'/f'{k}.pt'; sp=HERE/'state'/f'{k}.pt'
        c=load(HERE/'configs'/f'{k}.json')
        require(meta['policy_sha256']==sha(pp) and meta['resume_sha256']==sha(sp),k)
        w=torch.load(pp,map_location='cpu',weights_only=True)
        st=torch.load(sp,map_location='cpu',weights_only=True)
        require(w['training']['completed_games']==st['completed']==10016 and st['policy_sha256']==sha(pp),k)
        require(st['next_seed']==c['training_seed_base']+10016 and len(st['optimizer']['param_groups'])==2,k)
        require(w['deck']['class_name']==c['decks'][meta['slug']]['deck']['class_name'] and w['supports_mulligan'],k)
        require(sha(HERE/'weights/student.pt' if k=='warm' else LIB/c['decks'][meta['slug']]['weight'])==w['training']['initial_sha256'],k)
        n=deck_policy.PolicyRunner(pp)
        require(sum(x.numel()for x in n.model.parameters())==meta['parameters'],k)
        require(all(torch.isfinite(v).all()for v in w['model'].values()),'non-finite checkpoint')
        require(all(c['weights'][info['weight']]['input_sha256']==sha(LIB/info['weight'])for info in c['decks'].values()),'base/opponent mismatch')
        require(not any(c['tools'].values()),'Tool contamination')
        print(k,meta['parameters'],st['completed'],'resume OK',sha(pp)[:12])
    for p in [HERE/'weights/student.pt',*LIB.glob('*.pt')]:deck_policy.PolicyRunner(p)
    for tag,files,rule in [('training',c['engine_sha256'],c['ruleset']),('hotfix',CFG['engine_files'],CFG['ruleset'])]:
        arena.ROOT=HERE/'engine'/tag
        for f,h in files.items():require(sha(arena.ROOT/f)==h,f)
        b=arena.Bridge(exe,sys.stderr)
        try:
            decks=[arena.bound(None,CFG['decks'][key]['hero'],CFG['decks'][key]['cards'])[1]for key in ['druid_cook','minion_shaman']]
            frame=b.send(dict(command='new',seed=76121502,decks=decks))
            require(frame['ruleset']==rule and not frame['faulted'] and frame['actions'],tag)
            print('Engine OK',rule,files['SabberStoneCore.dll'][:12])
        finally:b.close()
    print('OK 6 PPO, 60096 accepted training games. No training launched.')
def duel(args,exe):
    import league as m
    dest=outdir('duel')
    m.init(exe,dest)
    m.arena.ROOT=HERE/'engine/hotfix'
    def seat(key,override):
        if key in RIVALS:
            require(not override,'custom policy needs a PPO deck')
            return dict(CFG['rivals'][RIVALS[key]])
        slug=RECORD[dict(minionBC='minion',student='warm').get(key,key)]['slug']
        info=dict(CFG['decks'][slug],id=slug)
        ckpt=LIB/info['weight'] if key=='minionBC' else HERE/'weights'/f'{key}.pt'
        if override:
            ckpt=override.resolve()
            require(ckpt.is_file() and ckpt.is_relative_to(ROOT_WORK.resolve()),'Only use your locally trained .work/ppo-1216 outputs')
            data=m.torch.load(ckpt,map_location='cpu',weights_only=True)
            require(data['deck']==load(HERE/'configs'/f'{key}.json')['decks'][slug]['deck'],'custom deck mismatch')
        cache='checkpoint_'+sha(ckpt)
        if cache not in m.S['models']:m.S['models'][cache]=m.deck_policy.PolicyRunner(ckpt)
        info.update(weight=cache)
        if key in ('minion','minionBC','spell') and not args.raw:info.update(adapter='search')
        if key=='cthun' and not args.raw:info.update(id='dr-druid-planner',adapter='druid')
        return info
    try:
        sides=(seat(args.a,args.left_checkpoint),seat(args.b,None))
        if args.raw:
            for info in sides:info['adapter']='bc'
        def digest(info):
            name=info['weight']
            return name[len('checkpoint_'):] if name.startswith('checkpoint_') else sha(LIB/name)
        results=[]
        for j in range(args.pairs):
            seed=args.seed+j
            fixture=HERE/'report'/f'{seed}.json.gz'
            saved=json.loads(gzip.decompress(fixture.read_bytes())) if args.verify else None
            for rev in (False,True):
                order=[args.b,args.a] if rev else [args.a,args.b]
                actors=sides[::-1] if rev else sides
                g=m.play(actors,seed)
                g.update(actors=order,seed=seed,weights=list(map(digest,actors)),ruleset=CFG['ruleset'],
                         core=CFG['engine_files']['SabberStoneCore.dll'],planner=sha(LIB/'strategy.py'))
                path=dest/f'{seed}-{int(rev)}.json.gz'
                m.put(path,g)
                if saved:
                    baseline=next(x for x in saved['games'] if x['actors']==order)
                    fields=[k for k in baseline if k!='seconds' and baseline[k]!=g[k]]
                    require(not fields,'replay difference '+repr(fields)+' '+str(path))
                results.append(dict(order=order,seed=seed,outcome=g['outcomes'],first=g['first'],steps=g['steps'],cuts=g['cuts']))
                print(seed,*order,g['outcomes'],g['steps'],'actions','identical' if saved else '',flush=True)
                write(dest/'summary.json',results)
        print('Output',dest)
    finally:m.stop()
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='cmd',required=True)
    sub.add_parser('doctor')
    d=sub.add_parser('duel')
    d.add_argument('a',choices=KEYS);d.add_argument('b',choices=KEYS)
    d.add_argument('--seed',type=int,default=261216106)
    d.add_argument('--pairs',type=int,default=1)
    d.add_argument('--verify',action='store_true')
    d.add_argument('--raw',action='store_true',help='Disable move search and rule mulligan on both sides')
    d.add_argument('--left-checkpoint',type=Path)
    t=sub.add_parser('train')
    t.add_argument('key',choices=list(RECORD));t.add_argument('--start',choices=['base','published'],default='published')
    t.add_argument('--rules',choices=['hotfix','training'],default='hotfix')
    t.add_argument('--workers',type=int,default=2)
    t.add_argument('--device',choices=['cpu','cuda'],default='cpu')
    t.add_argument('--games',type=int,default=4)
    t.add_argument('--eval-pairs',type=int,default=1)
    t.add_argument('--full',action='store_true',help='Request 10016 additional terminals and 100 paired seed blocks per arm')
    t.add_argument('--confirm-long',action='store_true')
    t.add_argument('--pause-after',type=int,default=0,metavar='UPDATES',help='Pause after this many new optimizer batches, preserving last.pt')
    t.add_argument('--resume',type=Path,help='Resume this runner’s own interrupted output directory, never change settings')
    a=parser.parse_args()
    scratch=ROOT_WORK/'tmp';scratch.mkdir(exist_ok=True,parents=True)
    for k in ('TEMP','TMP','TMPDIR','DOTNET_CLI_HOME'):os.environ[k]=str(scratch)
    if a.cmd=='duel':
        require(1<=a.pairs<=1000 and a.a!=a.b,'two different configurations and 1 to 1000 pairs required')
        if a.verify:
            require(not a.raw and not a.left_checkpoint and a.pairs==1 and {a.a,a.b}=={261216106:{'cook','minion'},261216502:{'minion','dh'}}.get(a.seed),'use a provided fixture pair')
    exe=check()
    if a.cmd=='doctor':doctor(exe)
    elif a.cmd=='duel':duel(a,exe)
    else:
        from train_portable import train
        train(a,exe)
if __name__=='__main__':main()

