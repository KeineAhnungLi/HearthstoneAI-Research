"""Offline runner for the frozen mixed Swiss league, one process per engine."""
import sys,os,json,hashlib,time,traceback,io,atexit
from pathlib import Path
from collections import Counter
from functools import lru_cache
HOME=Path(__file__).resolve().parent
L=HOME.parent
B=L/'burn-1213'
BUILD=L/'repair-1212/v3722r302'
BRIDGE=BUILD/'bridge'
RUN=BUILD/'.research/dotnet-10.0.402/dotnet.exe'
D=L/'druid-1213/search-dh/next/files'
BRIDGE=D
RULE='37.2.2-standard-260263-candidate1'
for k in ('TMP','TEMP','TMPDIR','DOTNET_CLI_HOME'):os.environ[k]=str(HOME/'temp')
for k in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','DOTNET_PROCESSOR_COUNT','DOTNET_CLI_TELEMETRY_OPTOUT'):os.environ[k]='1'
sys.path[:0]=[str(HOME),str(B),str(B/'model'),str(BUILD/'hearthstone/solostone'),str(D),str(B/'math')]
import arena
import orjson
arena.ROOT=BRIDGE
arena.HERO.update(rogue='HERO_03',deathknight='HERO_11',mage='HERO_08',priest='HERO_09',hunter='HERO_05',warlock='HERO_07',warrior='HERO_01',paladin='HERO_04')
def hashfile(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p):return orjson.loads(Path(p).read_bytes())
def save(p,obj):
    p=Path(p);p.parent.mkdir(exist_ok=True,parents=True);temp=p.with_suffix('.partial')
    temp.write_bytes(orjson.dumps(obj,option=orjson.OPT_NON_STR_KEYS|orjson.OPT_SERIALIZE_NUMPY))
    temp.replace(p)
def digest(x):return hashlib.sha256(orjson.dumps(x,option=orjson.OPT_SORT_KEYS)).hexdigest()
class Engine(arena.Bridge):
    def send(self,msg):
        self.proc.stdin.write(orjson.dumps(msg).decode('utf8')+'\n');self.proc.stdin.flush()
        line=self.q.get(timeout=50)
        if line is None:raise RuntimeError('engine exited')
        out=orjson.loads(line)
        if not out['ok']:raise ValueError(out.get('error','bridge error'))
        return out['state']
def mage_entries():
    rows=[]
    for x in load(B/'variants/targets.json'):
        pid=x['id'];f=B/'variants/weights'/pid/'best.pt'
        assert hashfile(f)==load(f.parent/'metrics.json')['checkpoint_sha256']
        rows.append(dict(id=pid,name='直伤法 '+pid+' '+x['name'],hero='mage',family='mage',cards=x['cards'],path=str(f),source='12/13 分构筑 BC',adapter='bc'))
    anchor=rows[0]
    for adapter,name in [('mage1','战术初版'),('mage2','战术修订'),('mage3','裂变实验')]:
        rows.append(dict(anchor,id='m01-'+adapter,name='直伤法 m01 '+name,source='12/14 策略对照',adapter=adapter))
    rows.append(dict(anchor,id='m00',name='直伤法 12/13 共享 BC',source='12/13 直伤法基线',path=str(B/'kaggle/specialist/result/bc/best.pt')))
    return rows
def signature(model):
    hh=hashlib.sha256()
    hh.update(json.dumps([model.get('model_config',model.get('config')),model['vocab']],sort_keys=True).encode())
    for n,t in sorted(model['model'].items()):
        hh.update(n.encode());hh.update(t.contiguous().numpy().tobytes())
    return hh.hexdigest()
def embedded(state):
    deck=state['deck']
    return sorted(x['cardId'] for x in deck.get('cards',[])for _ in range(x.get('count',1)))
def scan(entries):
    import torch,deck_policy
    torch.set_num_threads(1)
    kept={};aliases=[];invalid=[];seen={}
    for row in entries:
        r=dict(row);k=r['id']
        try:
            r['adapter']=r.get('adapter') or 'bc'
            assert k not in kept,k
            assert r['hero']in arena.HERO and len(r['cards'])==30,(r['hero'],len(r['cards']))
            r['cards']=sorted(r['cards'])
            f=Path(r['path']);r['sha']=hashfile(f)
            state=torch.load(f,weights_only=True,map_location='cpu')
            if k=='m00':r['cards']=embedded(state)
            assert (state.get('supports_mulligan') or r['adapter']=='legacy-tempo') and len(r['cards'])==30,'mulligan/deck'
            if state['deck'].get('policy_scope')!='recorded_deck_conditioned' and state['deck'].get('cards'):
                if k.startswith('dr-druid-') and r['hero']=='druid':
                    assert r['cards']==sorted(load(D/'protocol.json')['decks']['druid']['cards'])
                    r['binding']='实战固定 6c44775c6ff0，与专精训练代表牌表有两个卡位差异'
                else:
                    assert embedded(state)==r['cards'] and r['hero']==state['deck']['class_name'],('binding',r['hero'],state['deck'].get('class_name'))
            if r['adapter'].startswith('legacy-'):
                from legacy import load_runner
                runner=load_runner(r)
            else:runner=deck_policy.PolicyRunner(f)
            r['params']=sum(x.numel()for x in runner.model.parameters());r['consequence']=str(getattr(runner.model,'consequences','tempo'))
            r['weights']=signature(state);r['deck_hash']=digest([r['hero'],r['cards']])
            key=(r['weights'],k if r['adapter'] in ('druid','dh-search') else ('bc' if r['adapter']=='legacy-shared' else r['adapter']),r['deck_hash'])
            if key in seen:
                aliases.append(dict(id=k,name=r['name'],same=seen[key],path=r['path']));continue
            kept[k]=r;seen[key]=k
        except Exception as exc:
            invalid.append(dict(id=k,name=r['name'],error=repr(exc),path=r.get('path')))
    return kept,aliases,invalid
def engine_hashes():
    files={k:v for k,v in load(D/'checksums.json').items() if k.endswith(('.dll','.json'))}
    assert all(hashfile(BRIDGE/k)==h for k,h in files.items())
    return files
def engine():return Engine(RUN,open(HOME/f'temp/bridge-{os.getpid()}.log','a',encoding='utf8'))
def adapter(r):
    mode=r['adapter']
    if mode=='bc' or mode.startswith('legacy-'):return None
    if mode=='mage1':
        from tactics.policy import Decision
        return Decision()
    if mode=='mage2':
        from tactics.precise import Precise
        return Precise()
    if mode=='mage3':
        from tactics.shatter import Merge
        return Merge('full')
    if mode=='druid':
        import druid_adapter
        return druid_adapter.make(r)
    if mode=='dh':
        import dh_adapter
        return dh_adapter.make(r)
    if mode=='dh-search':
        import dh_search_adapter
        return dh_search_adapter.make(r)
    raise RuntimeError(mode)
def newdeck(r):return dict(name=r['hero'],hero=arena.HERO[r['hero']],cards=r['cards'])
ROSTER={};br=None
@lru_cache(maxsize=12)
def seated(k):
    from deck_policy import PolicyRunner
    r=ROSTER[k];buf=Path(r['path']).read_bytes()
    assert hashlib.sha256(buf).hexdigest()==r['sha']
    if r['adapter'].startswith('legacy-'):
        from legacy import load_runner
        runner=load_runner(r)
    else:runner=PolicyRunner(io.BytesIO(buf))
    return arena.bound(runner,r['hero'],r['cards'])
def close():
    global br
    if br:br.close()
    br=None
def init(roster):
    global ROSTER
    ROSTER=roster
    import torch
    torch.set_num_threads(1);torch.set_num_interop_threads(1)
    engine_hashes()
    atexit.register(close)
def match_game(order,seed):
    from ai_contract import EngineSession
    global br
    if br is None:br=engine()
    bound=[seated(k)for k in order];tools=[adapter(ROSTER[k])for k in order]
    t0=time.monotonic();raw=br.send(dict(command='new',seed=seed,decks=[p[1]for p in bound]))
    seats={p['entity']:i for i,p in enumerate(raw['players'])}
    openhash=digest([[c.get('id')for c in p['hand']]for p in raw['players']])
    ss=EngineSession(br);trace=[];first=None
    while not raw['over']:
        assert raw['ruleset']==RULE and not raw['faulted'] and len(trace)<900
        i=seats[raw['current']];runner,_,known=bound[i]
        observed=ss.observe(snapshot=raw)
        assert not observed['turn_layer']['context_limitations'],observed['turn_layer']['context_limitations']
        v=arena.project(observed['input'],known);c=v['context'];acts=v['legal_actions']
        if first is None and c['phase']!='mulligan':first=seats[raw['turnOwner']]
        if len(acts)>1:proposal=runner.choose(v)
        else:proposal=dict(action_index=0,action=acts[0],ranking=[dict(action_index=0,probability=1.)],deck_fingerprint=runner.deck.get('fingerprint',''))
        base=int(proposal['action_index']);j=base;reason='bc'
        tool=tools[i]
        if tool:
            obs=dict(input=v,schema_version=1,turn_layer=dict(context_limitations=[]))
            kw={}
            if ROSTER[order[i]]['adapter']=='druid':
                from druid_adapter import preview_for
                kw=dict(preview=preview_for(br,raw,known),runner=runner)
            if ROSTER[order[i]]['adapter']=='dh-search':
                from dh_search_adapter import preview_for
                kw=dict(preview=preview_for(br,raw,known),runner=runner)
            decision=tool.choose(obs,proposal,**kw)
            j=int(decision['index']);reason=decision['reason']
        assert 0<=j<len(acts) and v['legal_mask'][j]
        e={z['ref']:z for z in c['entities']}
        def action(k):
            a=acts[k]
            def name(ref):return e.get(ref,{}).get('id')
            return [k,a['kind'],name(a.get('source')),name(a.get('target')),[name(z) for z in a.get('selected',[])],a.get('placement'),a.get('branch'),a['key']]
        sides={p['side']:p for p in c['players']}
        def life(side):
            h=e[sides[side]['hero']]
            return h['health']+(h.get('armor')or 0)
        trace.append([c['turn'],i,c['phase'],action(j),(action(base) if base!=j else None),reason,
                     life('self'),life('opponent'),sides['self']['mana'],len(acts),digest(v)[:20]])
        raw=br.send(dict(command='act',revision=raw['revision'],index=j))
        if tool and hasattr(tool,'observe'):tool.observe(obs,j)
    end=[p['result']for p in raw['players']]
    assert first in (0,1) and sum(arena.POINTS[x]for x in end)==1 and not raw['faulted']
    winner=order[end.index('WON')]if 'WON' in end else None
    return dict(order=order,seed=seed,first=order[first],winner=winner,turn=raw['turn'],steps=len(trace),opening=openhash,trace=trace,seconds=round(time.monotonic()-t0,3))
def work(task):
    import torch
    a,b,seed,folder,run_id=task;folder=Path(folder)
    with torch.inference_mode():
        records=[]
        for i,pair in enumerate(([a,b],[b,a])):
            f=folder/f'{seed}-{i}.json'
            try:
                if not f.exists():
                    g=match_game(pair,seed);g['run']=run_id;save(f,g)
                else:g=load(f)
                assert g['run']==run_id and g['seed']==seed and g['order']==pair
                records.append({k:v for k,v in g.items()if k!='trace'}|{'file':f.name,'overrides':[sum(t[1]==side and t[4]is not None for t in g['trace'])for side in (0,1)]})
            except Exception as exc:
                close();return dict(a=a,b=b,error=traceback.format_exc(),seat=i,seed=seed)
        # JAIL_504 always goes second against a deck without that card.
        forced=[x for x in (a,b) if 'JAIL_504' in ROSTER[x]['cards']]
        if len(forced)==1:
            assert all(g['first']!=forced[0] for g in records)
        else:
            assert records[0]['first']!=records[1]['first']
        return dict(a=a,b=b,seed=seed,games=records)
