"""Run deterministic paired Mage vs DH/Druid/Shaman probes in the frozen, offline 37.2.2 simulator."""
import sys,os,json,argparse,hashlib,time
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parent
OTHER=ROOT.parent/'druid-1213/search-dh/next/files'
BUILD=ROOT.parent/'repair-1212/v3722r302'
sys.path[:0]=[str(ROOT/'math'),str(ROOT/'model'),str(BUILD/'hearthstone/solostone'),str(OTHER)]
for k in ('TMP','TEMP','TMPDIR','DOTNET_CLI_HOME'):os.environ[k]=str(ROOT/'temp')
for k in ('MKL_NUM_THREADS','OMP_NUM_THREADS','DOTNET_PROCESSOR_COUNT'):os.environ[k]='1'
import torch,arena
from ai_contract import EngineSession
from deck_policy import PolicyRunner
from mage_turn import MageTurn,RULESET
torch.set_num_threads(1)
arena.ROOT=BUILD/'bridge'
arena.HERO['mage']='HERO_08'
DEFAULT=ROOT/'kaggle/specialist/result/bc/best.pt'
def brief(v,i):
    a=v['legal_actions'][i];e={b['ref']:b['id'] for b in v['context']['entities']}
    return [a['kind'],e.get(a.get('source')),e.get(a.get('target')),[e.get(x) for x in a.get('selected',[])]]
def play(bridge,seed,seat,actors,variant):
    pair=actors if seat==1 else actors[::-1]
    state=bridge.send(dict(command='new',seed=seed,decks=[x[1] for x in pair]))
    slots={p['entity']:i for i,p in enumerate(state['players'])}
    opening=arena.digest([[c.get('id') for c in p['hand']] for p in state['players']])
    session=EngineSession(bridge);turn=MageTurn();trace=[];first=None
    while not state['over']:
        assert state['ruleset']==RULESET and not state['faulted'] and len(trace)<600
        j=slots[state['current']];model,_,known=pair[j]
        obs=session.observe(snapshot=state);assert not obs['turn_layer']['context_limitations']
        view=arena.project(obs['input'],known)
        if first is None and view['context']['phase']!='mulligan':first=slots[state['turnOwner']]+1
        p=model.choose(view);orig=p['action_index'];chosen=orig
        if j==seat-1 and variant=='planner':
            before=turn.counters['engine_calls']
            chosen=turn.decide(session,obs,p,len(trace)+1)
            if before!=turn.counters['engine_calls']:
                after=bridge.send({'command':'ai_state'})
                assert after['revision']==state['revision']
                assert arena.digest(arena.project(EngineSession(bridge).observe(snapshot=after)['input'],known))==arena.digest(view)
        assert view['legal_mask'][chosen]
        trace.append(dict(turn=state['turn'],seat=j+1,action=brief(view,chosen),bc=brief(view,orig),
                    chosen=chosen,base=orig,key=view['legal_actions'][chosen]['key'],n=len(view['legal_actions'])))
        state=bridge.send(dict(command='act',revision=state['revision'],index=chosen))
    assert not state['faulted']
    res=state['players'][seat-1]['result']
    assert res in arena.POINTS and first
    return dict(seed=seed,seat=seat,first=first,opening=opening,arm=variant,result=res,turn=state['turn'],trace=trace,
        counters=turn.counters,interventions=turn.events)
def main():
    a=argparse.ArgumentParser();a.add_argument('--probe',action='store_true');a.add_argument('--count',type=int,default=3)
    args=a.parse_args()
    pack=ROOT.parent/'burn-mage-v2/training/mage-5a9a08f21b53/best.pt' if args.probe else DEFAULT
    out=ROOT/('probe' if args.probe else 'paired');out.mkdir(exist_ok=True)
    m=PolicyRunner(pack)
    meta=arena.read(OTHER/'protocol.json')
    cards=arena.read(ROOT/'source/lists.json')['c327a6fb8441']['cards']
    mage=arena.bound(m,'mage',cards)
    dh=PolicyRunner(OTHER/'dh.pt')
    opp={'dh':arena.bound(dh,'demonhunter',[x['cardId'] for x in dh.deck['cards'] for _ in range(x['count'])]),
        'druid':arena.bound(PolicyRunner(OTHER/'specialist.pt'),'druid',meta['decks']['druid']['cards']),
        'shaman':arena.bound(PolicyRunner(OTHER/'old.pt'),'shaman',meta['decks']['shaman']['cards'])}
    manifest=dict(ruleset=RULESET,mage=arena.sha(pack),deck=cards,
        checksums={k.name:arena.sha(k) for k in (Path(__file__),ROOT/'mage_turn.py',ROOT/'math/burn_planner.py',arena.ROOT/'Bridge.dll',
            arena.ROOT/'SabberStoneCore.dll',OTHER/'dh.pt',OTHER/'specialist.pt',OTHER/'old.pt',BUILD/'hearthstone/solostone/burn_mage_turn.py')})
    if (out/'manifest.json').exists():assert manifest==arena.read(out/'manifest.json')
    else:arena.write(out/'manifest.json',manifest)
    batch=[];stats=Counter()
    with (out/'engine.log').open('a',encoding='utf8') as log,torch.inference_mode():
        bridge=arena.Bridge(BUILD/'.research/dotnet-10.0.402/dotnet.exe',log)
        try:
            for r,rival in enumerate(('dh','druid','shaman') if not args.probe else ('dh',)):
                for n in range(args.count if not args.probe else 1):
                    seed=(81123500 if args.probe else 81123000)+r*100+n
                    for seat in (1,2):
                        twins=[]
                        for arm in ('bc','planner'):
                            path=out/f'{rival}-{seed}-{seat}-{arm}.json'
                            if not path.exists():
                                g=play(bridge,seed,seat,[mage,opp[rival]],arm);arena.write(path,g)
                            twins.append(arena.read(path))
                        x,y=twins
                        assert x['first']==y['first'] and x['opening']==y['opening']
                        diff=next((i+1 for i,(l,h) in enumerate(zip(x['trace'],y['trace'])) if l!=h),None)
                        if diff is None:assert x['result']==y['result'] and x['trace']==y['trace']
                        stats.update(y['counters'])
                        batch.append(dict(seed=seed,seat=seat,first=y['first'],opponent=rival,bc=x['result'],planner=y['result'],
                            first_diff=diff,changes=y['counters'].get('changed',0),plans=[e for e in y['interventions'] if e['reason']!='certified_follow']))
                    print(rival,seed,[(q['bc'],q['planner'],q['first_diff'])for q in batch[-2:]],flush=True)
        finally:bridge.close()
    report=dict(matches=len(batch),by_arm={a:Counter(x[a] for x in batch) for a in ('bc','planner')},counts=stats,cases=batch)
    arena.write(out/'result.json',report)
    print(report['by_arm'],stats,flush=True)
if __name__=='__main__':main()
