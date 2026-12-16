"""Strong-opponent benchmark. Actor-visible inference. One record per seat/arm.
Run physically separate engine processes; no paired information reaches either policy.
"""
from pathlib import Path
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
from hashlib import sha256
import sys,os,atexit,gzip,time,json,io,shutil,argparse,traceback,multiprocessing as mp
ROOT=Path(__file__).resolve().parent
LIB=ROOT/'common'
sys.path.insert(0,str(LIB))
for k in ('MKL_NUM_THREADS','OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','DOTNET_PROCESSOR_COUNT','DOTNET_CLI_TELEMETRY_OPTOUT','PYTHONDONTWRITEBYTECODE'):os.environ[k]='1'
import torch
import arena,ai_contract,deck_policy,policy,druid_adapter,dh_search_adapter
arena.HERO.update(deathknight='HERO_11',warlock='HERO_07')
S={}
def read(f):return json.loads(Path(f).read_bytes())
def digest(f):return sha256(Path(f).read_bytes()).hexdigest()
def put(path,x):
    path=Path(path);tmp=path.with_suffix('.partial')
    raw=json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()
    tmp.write_bytes(gzip.compress(raw,compresslevel=4,mtime=0) if path.suffix=='.gz' else raw)
    tmp.replace(path)
def stop():
    b=S.pop('br',None)
    if b:b.close()
def init(exe,out):
    torch.set_num_interop_threads(1);torch.set_num_threads(1)
    protocol=read(ROOT/'protocol.json')
    log=(out/('bridge-%d.log'%os.getpid())).open('a',encoding='utf8')
    S.update(cfg=protocol,exe=exe,out=out,models={},log=log)
    atexit.register(stop)
    # Historical V6 imports only its own frozen code, initialized per process.
    dh_search_adapter.PILOT=LIB/'dh'
    sys.path.insert(0,str(LIB/'dh'))
    import tempo_search
    names=read(LIB/'names.json')
    tempo_search.cn=lambda cid:names.get(cid,'')
    sys.path.pop(0)
def seat_policy(spec):
    name=spec['weight']
    if name not in S['models']:
        S['models'][name]=deck_policy.PolicyRunner(LIB/name)
    n=S['models'][name]
    pilot=arena.bound(n,spec['hero'],spec['cards'])
    kind=spec.get('adapter','bc')
    tool=None
    if kind=='druid':tool=druid_adapter.make(spec)
    elif kind=='dh-search':tool=dh_search_adapter.make(spec)
    elif kind=='search':tool=policy.Search(spec['id'])
    else:assert kind=='bc',kind
    return (*pilot,kind,tool)
def model_for(deck,arm):
    info=dict(S['cfg']['decks'][deck],id=deck)
    variant=arm.removesuffix('_search')
    if variant!='base':info['weight']=variant+'.pt'
    if arm.endswith('_search'):info['adapter']='druid' if deck=='druid_cthun' else 'search'
    if info.get('adapter')=='druid':info['id']='dr-druid-planner'
    return info
@torch.inference_mode()
def play(actors,seed):
    bound=[seat_policy(d) for d in actors]
    if 'br' not in S:S['br']=arena.Bridge(S['exe'],S['log'])
    br=S['br'];start=time.monotonic()
    raw=br.send(dict(command='new',seed=seed,decks=[v[1] for v in bound]))
    seats={x['entity']:i for i,x in enumerate(raw['players'])}
    session=ai_contract.EngineSession(br)
    opening={};first=None;trace=[];changes=[Counter(),Counter()];cuts=[Counter(),Counter()]
    while not raw['over']:
        assert not raw['faulted'] and raw['ruleset']==S['cfg']['ruleset'] and len(trace)<900
        i=seats[raw['current']]
        runner,_,known,kind,tool=bound[i]
        raw_obs=session.observe(snapshot=raw)
        if raw_obs['turn_layer']['context_limitations']:raise ValueError(raw_obs['turn_layer']['context_limitations'])
        v=arena.project(raw_obs['input'],known)
        c=v['context'];acts=v['legal_actions']
        if c['phase']=='mulligan':
            opening.setdefault(i,arena.digest([e['id'] for e in c['entities'] if e['zone']=='hand' and e['owner']=='self']))
        elif first is None:first=seats[raw['turnOwner']]
        if len(acts)>1:proposal=runner.choose(v)
        else:proposal=dict(action_index=0,action=acts[0],ranking=[dict(action_index=0,probability=1.)],deck_fingerprint=runner.deck.get('fingerprint',''))
        base=j=int(proposal['action_index'])
        reason='model'
        if tool:
            obs=dict(input=v,schema_version=1,turn_layer=dict(context_limitations=[]))
            orig=(dh_search_adapter if kind=='dh-search' else druid_adapter).preview_for(br,raw,known)
            def preview(path):
                status,child=orig(path)
                if status not in ('progress','win','tie','self_loss'):cuts[i][status]+=1
                return status,child
            if hasattr(orig,'fatigue'):preview.fatigue=orig.fatigue
            answer=tool.choose(obs,proposal,preview=preview,runner=runner)
            j=int(answer['index']);reason=answer['reason']
            if j!=base:changes[i][reason]+=1
        assert 0<=j<len(acts) and v['legal_mask'][j]
        e={z['ref']:z for z in c['entities']}
        def act(index):
            a=acts[index]
            def ident(r):return e.get(r,{}).get('id')
            return [index,a['kind'],ident(a.get('source')),ident(a.get('target')),
                    [ident(z) for z in a.get('selected',[])],a.get('placement'),a.get('branch'),a['key']]
        player,enemy=c['players']
        assert player['side']=='self'
        def hp(p):
            h=e[p['hero']];return h['health']+(h.get('armor')or 0)
        trace.append([c['turn'],i,c['phase'],act(j),act(base) if base!=j else None,reason,
                      hp(player),hp(enemy),player['mana'],len(acts),arena.digest(v)[:20]])
        raw=br.send(dict(command='act',revision=raw['revision'],index=j))
        if tool and hasattr(tool,'observe'):tool.observe(obs,j)
    end=[p['result']for p in raw['players']]
    assert not raw['faulted'] and raw['ruleset']==S['cfg']['ruleset'] and first in (0,1) and set(opening)=={0,1}
    assert len(end)==2 and sum(arena.POINTS[x]for x in end)==1
    return dict(outcomes=end,first=first,opening=[opening[0],opening[1]],turn=raw['turn'],
                steps=len(trace),trace=trace,changes=changes,cuts=cuts,seconds=round(time.monotonic()-start,3))
