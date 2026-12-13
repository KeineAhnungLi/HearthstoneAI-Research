"""Headless paired matches. Frozen engine, no external requests or search tools."""
import argparse, hashlib, json, os, queue, subprocess, sys, threading, time, traceback
from pathlib import Path
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from statistics import mean,stdev
from math import sqrt
ROOT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text('utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def write(p,x):
    tmp=p.with_suffix('.partial')
    tmp.write_text(json.dumps(x,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    tmp.replace(p)
POINTS={'WON':1,'LOST':0,'TIED':.5}
HERO={'demonhunter':'HERO_10','shaman':'HERO_02','druid':'HERO_06'}
POWER={'CS1h_001':'HERO_09bp','CS2_017':'HERO_06bp','CS2_034':'HERO_08bp',
 'CS2_049':'HERO_02bp','CS2_056':'HERO_07bp','CS2_083b':'HERO_03bp',
 'CS2_101':'HERO_04bp','CS2_102':'HERO_01bp','DS1h_292':'HERO_05bp'}
class Bridge:
    def __init__(self,exe,log):
        self.proc=subprocess.Popen([str(exe),str(ROOT/'Bridge.dll')],cwd=ROOT,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=log,text=True,encoding='utf-8',bufsize=1,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.q=queue.Queue()
        def collect():
            try:
                for line in self.proc.stdout:self.q.put(line)
            finally:self.q.put(None)
        threading.Thread(target=collect,daemon=True).start()
    def send(self,msg):
        self.proc.stdin.write(json.dumps(msg)+'\n');self.proc.stdin.flush()
        line=self.q.get(timeout=35)
        if line is None:raise RuntimeError('engine exited')
        r=json.loads(line)
        if not r['ok']:raise ValueError(r.get('error','bridge error'))
        return r['state']
    def close(self):
        if self.proc.poll() is None:self.proc.terminate()
        try:self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait()
def bound(model,cls,cards):
    assert len(cards)==30
    known=[dict(id=k,count=n) for k,n in sorted(Counter(cards).items())]
    return model,dict(name=cls,hero=HERO[cls],cards=cards),known
def project(inp,known):
    ctx=inp['context'];ctx['knownDeck']=known
    for item in ctx['entities']:
        assert not (item['owner']=='opponent' and item['zone'] in ('hand','deck','secret','offer'))
        if item['zone'] in ('power','secondaryPower') and item.get('id') in POWER:item['id']=POWER[item['id']]
        if item.get('assembleRecipe') and not item.get('assembled'):item['assembleRecipe']=[0,0,0]
        item.pop('darkGifts',None)
        if item.get('owner')!='self':
            item.pop('effects',None);item.pop('illusionStatus',None)
    return inp
def game(b,info,policies,seed,label,rival,seat):
    from ai_contract import EngineSession
    order=[policies[label],policies['opp_'+rival]]
    if seat==2:order.reverse()
    started=time.monotonic()
    state=b.send(dict(command='new',seed=seed,decks=[d[1] for d in order]))
    raw_seats={v['entity']:i for i,v in enumerate(state['players'])}
    turn_first=None
    root=digest([[c.get('id') for c in v['hand']] for v in state['players']])
    sess=EngineSession(b); trace=[]
    while not state['over']:
        if len(trace)>=700:raise RuntimeError('step ceiling')
        if state['faulted'] or state.get('ruleset')!=info['version']:raise ValueError('engine fault or version')
        obs=sess.observe(snapshot=state)
        if obs['turn_layer']['context_limitations']:raise ValueError(obs['turn_layer']['context_limitations'])
        actor=raw_seats[state['current']]
        runner,spec,known=order[actor]
        inp=project(obs['input'],known)
        if inp['context']['phase']!='mulligan' and turn_first is None:turn_first=raw_seats[state['turnOwner']]+1
        i=runner.choose(inp)['action_index']
        assert inp['legal_mask'][i]
        a=inp['legal_actions'][i]
        entities={c['ref']:c.get('id') for c in inp['context']['entities']}
        trace.append([state['turn'],actor+1,i,len(inp['legal_actions']),a['key'],a['kind'],
                     entities.get(a.get('source')),entities.get(a.get('target')),
                     [entities.get(ref) for ref in a.get('selected',[])]])
        state=b.send(dict(command='act',revision=state['revision'],index=i))
    assert not state['faulted']
    ends=[v['result'] for v in state['players']]
    assert sum(POINTS[v] for v in ends)==1 and turn_first in [1,2]
    return dict(seed=seed,seat=seat,first=turn_first,opening=root,label=label,rival=rival,
                result=ends[seat-1],points=POINTS[ends[seat-1]],steps=len(trace),turn=state['turn'],
                trace=trace,seconds=round(time.monotonic()-started,3))
def worker(job):
    import torch
    torch.set_num_threads(1)
    from deck_policy import PolicyRunner
    exe,out,info,specs,labels,shard=job
    model={k:PolicyRunner(ROOT/(k+'.pt')) for k in set(labels+['old','dh'])}
    policies={k:bound(model[k],'druid',info['decks']['druid']['cards']) for k in labels}
    for n,deck in info['decks'].items():policies['opp_'+n]=bound(model['old'],n,deck['cards'])
    for n in ('joint','general'):
        if n in labels:policies['opp_direct_'+n]=policies[n]
    policies['opp_dh']=bound(model['dh'],'demonhunter',[c['cardId'] for c in model['dh'].deck['cards'] for _ in range(c['count'])])
    b=None
    with (out/f'engine-{shard}.log').open('a',encoding='utf8') as log:
        try:
            for seed,rival in specs:
                for seat in [1,2]:
                    for label in (['specialist'] if rival.startswith('direct_') else labels):
                        path=out/f'{seed}-{rival}-{seat}-{label}.json'
                        if path.exists():continue
                        try:
                            if b is None:b=Bridge(exe,log)
                            item=game(b,info,policies,seed,label,rival,seat)
                            write(path,item)
                            if path.with_suffix('.fault').exists():path.with_suffix('.fault').unlink()
                            print(seed,rival,seat,label,item['result'],item['seconds'],flush=True)
                        except Exception:
                            fault=traceback.format_exc(limit=5)
                            print(path.name,fault,flush=True)
                            write(path.with_suffix('.fault'),dict(error=fault))
                            if b:b.close();b=None
        finally:
            if b:b.close()
def summarize(out,specs,labels):
    direct=[pair for pair in specs if pair[1].startswith('direct_')]
    specs=[pair for pair in specs if pair not in direct]
    total=[];results={}
    def stat(rows):
        x={'complete_seeds':len(rows)}
        if not rows:return x
        for label in labels:
            games=[g for row in rows for g in row if g['label']==label]
            x[label]=dict(Counter(g['result'] for g in games),
                points_per_game=mean(g['points'] for g in games),games=len(games),
                first=sum(g['seat']==g['first'] for g in games))
        for i,left in enumerate(labels):
            for right in labels[i+1:]:
                paired=[sum(g['points']*(1 if g['label']==left else -1) for g in row if g['label'] in (left,right))/2 for row in rows]
                x[left+'_minus_'+right]=dict(delta=mean(paired),seed_se=stdev(paired)/sqrt(len(paired)) if len(paired)>1 else None)
        return x
    for rival in sorted(set(x[1] for x in specs)):
        rows=[]
        for seed,opp in specs:
            if opp!=rival:continue
            block=[out/f'{seed}-{rival}-{seat}-{label}.json' for seat in [1,2] for label in labels]
            if not all(p.is_file() for p in block):continue
            games=[read(p) for p in block]
            for seat in [1,2]:
                assert len({(g['opening'],g['first']) for g in games if g['seat']==seat})==1,'Opening diverged between arms'
            assert games[0]['first']==games[-1]['first'],'Seat swap did not preserve initiative'
            rows.append(games)
        results[rival]=stat(rows)
        total.extend(rows)
    results['all']=stat(total)
    results['planned_games']=len(specs)*len(labels)*2
    results['faults']=[p.stem for p in out.glob('*.fault') if '-direct_' not in p.stem]
    if direct:
        challenger=direct[0][1].removeprefix('direct_')
        pairs=[]
        for seed,rival in direct:
            paths=[out/f'{seed}-{rival}-{seat}-specialist.json' for seat in (1,2)]
            if not all(p.is_file() for p in paths):continue
            rows=[read(p) for p in paths]
            assert rows[0]['opening']==rows[1]['opening'] and rows[0]['first']==rows[1]['first']
            pairs.append(rows)
        scores=[mean(g['points'] for g in pair) for pair in pairs]
        flat=[g for pair in pairs for g in pair]
        def arm(invert):
            points=[1-g['points'] if invert else g['points'] for g in flat]
            return dict(WON=points.count(1),TIED=points.count(.5),LOST=points.count(0),
                        points_per_game=mean(points) if points else None,games=len(points),
                        first=sum((g['seat']==g['first'])!=invert for g in flat))
        results['head_to_head_only']={
            'complete_seeds':len(pairs),'planned_games':2*len(direct),'games':len(flat),
            'specialist':arm(False),challenger:arm(True),
            'seed_se':stdev(scores)/sqrt(len(scores)) if len(scores)>1 else None,
            'faults':[p.stem for p in out.glob('*.fault') if '-direct_' in p.stem]}
    write(out/'results.json',results)
    print(json.dumps(results,indent=2))
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--runtime',type=Path,required=True);ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--labels',nargs='+',default=['old']);ap.add_argument('--workers',type=int,default=1)
    ap.add_argument('--seeds',type=int,default=1);ap.add_argument('--start',type=int,default=17100000)
    ap.add_argument('--direct-start',type=int)
    a=ap.parse_args(); out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
    assert a.seeds in range(1,10001) and a.workers in range(1,13)
    info=read(ROOT/'protocol.json')
    for k,h in read(ROOT/'checksums.json').items():assert sha(ROOT/k)==h,k
    assert set(a.labels)<=set(info['weights'])-{'dh'} and len(a.labels)==len(set(a.labels))
    specs=[(a.start+j*10000+i,rival) for i in range(a.seeds) for j,rival in enumerate(['dh','shaman','druid'])]
    if a.direct_start is not None:
        assert 'specialist' in a.labels and ('joint' in a.labels or 'general' in a.labels)
        other='joint' if 'joint' in a.labels else 'general'
        specs.extend((a.direct_start+i,'direct_'+other) for i in range(a.seeds))
        assert len(set(x[0] for x in specs))==len(specs)
    snap={'inputs':sha(ROOT/'checksums.json'),'labels':a.labels,'seeds':[list(x) for x in specs],
          'search':False,'turn_guard':False,'mulligan':True,'policy':'visible greedy','seats':[1,2]}
    if (out/'frozen.json').exists():assert read(out/'frozen.json')==snap
    else:write(out/'frozen.json',snap)
    jobs=[(a.runtime.resolve(),out,info,specs[k::a.workers],a.labels,k) for k in range(min(a.workers,len(specs)))]
    if len(jobs)==1:worker(jobs[0])
    else:
        with ProcessPoolExecutor(max_workers=len(jobs)) as pool:list(pool.map(worker,jobs))
    summarize(out,specs,a.labels)
if __name__=='__main__':main()
