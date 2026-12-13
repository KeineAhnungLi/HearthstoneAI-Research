"""Focused replay restoration inventory; no search or card regression suite."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time
from lethal_replay import ROOT, bridge, candidates, prepare, SupportDirectory
from replay_training import Observation


def run(output, limit=10000, prior_blocked=None):
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    support=SupportDirectory();aliases={}
    for base in ('GAME_005','CS2_101t'):
        ref=support.cards[base]
        for cid,c in support.cards.items():
            if all(c.get(k)==ref.get(k) for k in ('name','text','type','cost','attack','health')):aliases[cid]=base
    b=bridge();results=[];issues={};start=time.monotonic()
    retry=None
    if prior_blocked:
        retry={p.stem for p in Path(prior_blocked).glob('*.json') if p.name!='summary.json' and not json.loads(p.read_text('utf8'))['restore']['ready']}
    try:
        for r,summary,s,hp in candidates(limit):
            if retry is not None and r['replay_id'] not in retry:continue
            meta=s['meta'];artifact=json.loads((ROOT/'local/replays'/f"{r['replay_id']}.ssr.json").read_text('utf8'))
            obs=Observation(artifact)
            for event in artifact['events']:
                if event['index']>meta['context_cutoff_event']:break
                obs.apply(event)
            cp=prepare(obs.checkpoint(),artifact,summary['recordedDeck'],meta['context_cutoff_event'],meta['player'],aliases)
            row={'replay_id':r['replay_id'],'event':meta['context_cutoff_event']}
            try:
                row['restore']=b.send({'command':'ai_restore','checkpoint':cp,'seed':1119})['restore']
            except Exception as e:row['restore']={'ready':False,'limitations':['restore_error:'+str(e)]}
            for reason in row['restore']['limitations']:
                parts=reason.split(':');key=parts[0]+(':'+parts[-1] if len(parts)>2 else '')
                entry=issues.setdefault(key,{'count':0,'examples':[]});entry['count']+=1
                if len(entry['examples'])<2:
                    ent=next((e for e in cp['entities'] if len(parts)>1 and str(e['entity'])==parts[1]),None)
                    entry['examples'].append({'replay_id':r['replay_id'],'entity':ent,'definition':artifact['cardDefinitions'].get(parts[-1])})
            (out/(r['replay_id']+'.json')).write_text(json.dumps(row,ensure_ascii=False,indent=2),'utf8');results.append(row)
            if len(results)%20==0:print(json.dumps({'processed':len(results)}),flush=True)
    finally:b.close()
    report={'nodes':len(results),'ready':sum(r['restore']['ready'] for r in results),'seconds':round(time.monotonic()-start,2),
            'issues':dict(sorted(issues.items(),key=lambda x:-x[1]['count']))}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps({k:v for k,v in report.items() if k!='issues'}),flush=True)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--limit',type=int,default=10000)
    p.add_argument('--prior-blocked');a=p.parse_args();run(a.output,a.limit,a.prior_blocked)
