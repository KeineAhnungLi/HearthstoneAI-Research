"""v0.1 offline experiments. All new decisions and receipts live in .work/."""
from __future__ import annotations
import argparse,hashlib,json,os,shutil,subprocess,sys,time,uuid
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parent
SWISS=ROOT/'07_evaluation/swiss'
ARENA=ROOT/'06_llm_agents/arena'
OUT=ROOT/'.work'
sys.dont_write_bytecode=True
sys.path[:0]=[str(SWISS),str(ARENA)]
def read(p):return json.loads(p.read_bytes())
FROZEN=read(SWISS/'frozen.json')
T=FROZEN['entrants']
PICKS=read(ROOT/'03_models/registry/recommended.json')
ALIASES=dict(zip(('dh','blood-dk','druid','shaman','spell-shaman','mage','rogue'),
                 [PICKS[k] for k in ('demonhunter_cthun','blood_deathknight','druid_cthun','minion_shaman','spell_shaman','burn_mage','coin_rogue')]))
ALIASES.update(PICKS)
ALIASES['dh-v6-fixed']=ALIASES['dh']
def resolve(name):
    k=ALIASES.get(name,name)
    if k not in T:raise SystemExit(f'未知模型 {name}，执行 python cli.py list --all 查看编号')
    return k
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def group(name):
    d=OUT/(name+'-'+time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    d.mkdir(parents=True)
    return d
def check(v,msg):
    if not v:raise RuntimeError(msg)
def doctor(args):
    import match as m
    import torch,numpy,orjson,networkx
    ver=subprocess.check_output([m.RUN,'--list-runtimes'],text=True,encoding='utf8',errors='replace')
    check('Microsoft.NETCore.App 10.' in ver,'.NET 10 runtime missing')
    print('Python',sys.version.split()[0],'torch',torch.__version__,'numpy',numpy.__version__,'orjson',orjson.__version__,'networkx',networkx.__version__)
    check(m.engine_hashes()==FROZEN['engine'],'engine mismatch')
    manifest=read(ROOT/'artifacts/manifests/checkpoints.json')
    for row in manifest:
        p=ROOT/row['path']
        check(p.is_file() and digest(p)==row['sha256'],str(p))
    refs={r['path']:r['sha256']for r in manifest}
    check(all(refs.get(r['path'])==r['sha'] for r in T.values()),'registry mismatch')
    check(digest(ROOT/'01_engine/data/catalog.sqlite')=='6f8247c7d3be8ced7ae2d716a8942fa58e053d33eaf53ff33e9a507cea4e0917','catalog mismatch')
    print(len(manifest),'weights,',len(T),'entries,',len(set(r['weights']for r in T.values())),'NN signatures,',len(set(r['deck_hash']for r in T.values())),'deck lists. OK',flush=True)
    m.init(T)
    with torch.inference_mode():
        for k in T if args.all else PICKS.values():
            runner=m.seated(k)[0];m.adapter(T[k])
            check(sum(p.numel()for p in runner.model.parameters())==T[k]['params'],k)
        # Check an actual new-game transaction without playing out the game.
        br=m.engine()
        try:
            snap=br.send(dict(command='new',seed=7271413,decks=[m.newdeck(T[resolve(k)])for k in ('dh','mage')]))
            check(snap['ruleset']==m.RULE and not snap['faulted'],'failed startup')
        finally:br.close()
    print('OK',len(T) if args.all else len(PICKS),'policies loaded + .NET bridge',m.RULE)
def duel(args):
    import match as m,torch
    a,b=resolve(args.a),resolve(args.b)
    if a==b or args.games<1:raise SystemExit('请使用两个不同编号，局数至少 1。')
    folder=group('duel');print(folder,flush=True);m.init(T)
    scores={a:0,b:0,None:0}
    with torch.inference_mode():
        for n in range(args.games):
            game=m.match_game(([a,b] if n%2==0 else [b,a]),args.seed+n//2)
            scores[game['winner']]+=1
            m.save(folder/f'{n:04}.json',game)
            print(n+1,'seed',game['seed'],'first',game['first'],'winner',game['winner'],'steps',game['steps'],flush=True)
    print(a,scores[a],b,scores[b],'draw',scores[None])
def swiss(args):
    import swiss as s
    if not (1<=args.workers<=32 and 1<=args.rounds<=FROZEN['rounds']):raise SystemExit('workers 1..32, rounds 1..10')
    folder=OUT/'swiss'/FROZEN['run'][:12];print(folder,flush=True)
    s.play_all(FROZEN,args.workers,args.rounds,folder)
def replay(args):
    import match as m,torch
    check(1<=args.round<=10 and args.seat in (0,1),'round/seat')
    folder=SWISS/'league'/f'r{args.round:02d}'
    choices=sorted(folder.glob(f'*-{args.seat}.json'))
    if args.seed is not None:choices=[f for f in choices if f.stem.split('-')[0]==str(args.seed)]
    if not choices:raise SystemExit('没有对应的录像，详见 07_evaluation/swiss/逐局对阵.csv')
    p=choices[0];ref=read(p);m.init(T)
    with torch.inference_mode():
        g=m.match_game(ref['order'],ref['seed'])
    for i,(x,y) in enumerate(zip(g['trace'],ref['trace'])):
        if x!=y:raise RuntimeError(f'first mismatch #{i+1}: {x} != {y}')
    check(all(g[k]==ref[k]for k in ('winner','first','steps','opening','turn')),str(p))
    print('MATCH',p.name,g['order'],g['winner'],g['steps'],'steps')
def agent(args):
    if not args.live:
        # No API key read, no transport created.
        path=ARENA/'api'/('g'+str(args.seat))/(args.deck+'.json')
        g=read(path)
        r=next(t for t in g['trace']if t['side']=='Astra' and len(t['options'])>1)
        print('历史录像，本次不调用 API。',g['deck'],g['result'])
        print(json.dumps({k:r[k] for k in ('public','options','reply')},ensure_ascii=False,indent=2))
        return
    if not args.budget or not args.budget.is_finite() or not 0<args.budget<=15:raise SystemExit('传入本轮预算 --budget 0.5 至多 15 美元，历史费率请先核对。')
    if not os.getenv('OPENAI_API_KEY'):raise SystemExit('OPENAI_API_KEY 缺失')
    import api_match as api
    folder=OUT/'live-astra';folder.mkdir(parents=True,exist_ok=True)
    api.F=folder;api.ledger=folder/'shared.sqlite3';api.BUDGET=str(args.budget)
    api.m.init(T)
    dest=folder/f'g{args.seat}';dest.mkdir(exist_ok=True)
    with api.torch.inference_mode():
        client=api.make()
        try:
            g=api.Game(args.deck,args.seat,dest)
            try:
                g.advance()
                while not g.done():
                    r=api.play(client,g)
                    if r is None:raise SystemExit('未获确认或超过预算，保留已有决策并停下，请核对账本。')
                    g.advance(r)
            finally:
                if not g.done():g.br.close()
        finally:
            print(client.summary());client.request.client.close()
def play(args):
    import battle as b
    b.m.init(T);b.OP=resolve(args.opponent)
    b.SEEDS[b.SUITES.index(args.deck)]=args.seed
    folder=group('human')
    print('本局记录',folder,'\n输入合法动作编号。? 查看卡文，q 退出。')
    with b.torch.inference_mode():
        g=b.Game(args.deck,args.seat,folder)
        try:
            g.advance();last=0
            while not g.done():
                for e in g.out['trace'][last:]:
                    rival=e['side']=='V6'
                    move=e['move']
                    if rival and (e['public']['phase']=='mulligan' or move.startswith(('choose','discover','select'))):
                        move='已完成选择'
                    print('  ',('对手' if rival else '自己'),move)
                last=len(g.out['trace'])
                x=g.pending;v=x['public']
                print('\n回合',v['turn'],v['phase'],*v['state'],sep='\n')
                for a in x['options']:print(a['action_id'],a['move'])
                while True:
                    s=input('> ').strip()
                    if s=='q':return
                    if s=='?':print(json.dumps(v['text'],ensure_ascii=False,indent=1));continue
                    if s.isdecimal() and int(s)<len(x['options']):break
                g.advance(dict(index=int(s),why='',source='human'))
            print(g.out['result'])
        finally:
            if not g.done():g.br.close()
def child(file,*args):
    raise SystemExit(subprocess.call([sys.executable,'-B',str(ROOT/file),*map(str,args)],cwd=ROOT))
def main():
    if not __debug__:raise SystemExit('禁止 python -O，评估依赖断言校验。')
    p=argparse.ArgumentParser(description='HearthstoneAI Research · offline by default')
    sub=p.add_subparsers(dest='cmd',required=True)
    for n in ['doctor','list']:
        sp=sub.add_parser(n);sp.add_argument('--all',action='store_true')
    sp=sub.add_parser('duel');sp.add_argument('--a',default='dh');sp.add_argument('--b',default='blood-dk');sp.add_argument('--games',type=int,default=2);sp.add_argument('--seed',type=int,default=7271415)
    sp=sub.add_parser('swiss');sp.add_argument('--rounds',type=int,default=1);sp.add_argument('--workers',type=int,default=2)
    sp=sub.add_parser('replay');sp.add_argument('--seed',type=int);sp.add_argument('--round',type=int,default=1);sp.add_argument('--seat',type=int,default=0)
    for n in ['agent','play']:
        sp=sub.add_parser(n);sp.add_argument('--deck',choices=('DH','K','M'),default='DH');sp.add_argument('--seat',type=int,choices=(0,1),default=0);sp.add_argument('--opponent',default='dh-v6-fixed')
        if n=='agent':
            sp.add_argument('--live',action='store_true');sp.add_argument('--budget',type=Decimal)
            sp.add_argument('--model',choices=('gpt-6.3-astra',),default='gpt-6.3-astra')
        else:sp.add_argument('--seed',type=int,default=7271413)
    sp=sub.add_parser('import-replay');sp.add_argument('--file',type=Path);sp.add_argument('--output',type=Path,default=OUT/'replay-demo')
    sp.add_argument('--provider',choices=('hsreplay','firestone','hsbox'),default='hsreplay')
    sp.add_argument('--id',dest='replay_alias',default=None)
    sp.add_argument('--metadata',type=Path,default=None)
    sp=sub.add_parser('train');sp.add_argument('kind',choices=['smoke','bc','rank','mage-heads']);sp.add_argument('--output',type=Path)
    sp.add_argument('--deck',default='dh',choices=list(PICKS)+['dh','mage','blood-dk','druid','shaman','spell-shaman','rogue'])
    sp.add_argument('--epochs',type=int,default=1);sp.add_argument('--device',choices=['cpu','cuda'],default='cpu')
    sub.add_parser('audit-astra')
    args=p.parse_args()
    if args.cmd=='list':
        for k in T if args.all else PICKS.values():print(k,T[k]['name'],T[k]['params'])
    elif args.cmd=='audit-astra':child('06_llm_agents/arena/check_api.py')
    elif args.cmd=='import-replay':
        extra=[]
        if args.file:
            extra.extend(['--source',args.file.resolve(),'--provider',args.provider])
            if args.replay_alias:extra.extend(['--id',args.replay_alias])
            if args.metadata:extra.extend(['--metadata',args.metadata.resolve()])
        else:
            extra.append('--demo')
        child('02_replays/import_replay.py',*extra,'--output',args.output.resolve())
    elif args.cmd=='train':
        if args.kind=='rank':child('04_search/dh-pilot-1212/refit_release.py')
        if args.epochs<1:p.error('epochs must be positive')
        folder=args.output.resolve() if args.output else group('train-'+args.kind)
        if folder==ROOT or (ROOT in folder.parents and OUT not in folder.parents):p.error('Inside the checkout use a subdirectory of .work/')
        if args.kind=='smoke':child('03_models/smoke_train.py','--output',folder)
        if args.kind=='mage-heads':child('04_search/burn_mage/variants/fit_heads.py',folder)
        card=next(k for k,v in PICKS.items()if v==resolve(args.deck))
        data=ROOT/'03_models/datasets'/card
        print('dataset',card,'output',folder,flush=True)
        if (data/'train.py').exists():child(data/'train.py','--data',data,'--out',folder,'--device',args.device,'--epochs',args.epochs)
        child('03_models/train_prepared.py','--dataset',data/'prepared.json.gz','--output',folder,'--device',args.device,'--epochs',args.epochs,'--threads','2')
    elif args.cmd=='agent' and resolve(args.opponent)!=resolve('dh'):raise SystemExit('冻结的 Astra 协议仅使用 V6 对手。')
    else:globals()[args.cmd](args)
if __name__=='__main__':main()
