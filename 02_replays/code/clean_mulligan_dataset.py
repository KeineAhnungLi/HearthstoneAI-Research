"""Create a versioned standard dataset overlay; originals remain intact."""
import argparse
import copy
import hashlib
import json
from collections import Counter
from pathlib import Path

from ai_contract import project
from mulligan_cleaning import choice_candidates, normalize_chosen, verify_replacements
from replay_training import Observation


def clean_rows(rows,artifact):
    wanted={r['meta']['context_cutoff_event']:r for r in rows if r['input']['context']['phase']=='mulligan'}
    if not wanted:return rows,[]
    obs=Observation(artifact);pending={};resolved={};reports=[]
    for event in artifact['events']:
        obs.apply(event)
        if event['index'] in wanted:
            original=wanted[event['index']];c=event['control']
            ids,actions,evidence=choice_candidates(c,obs)
            evidence.update(kind='entity_choices',choice_id=c['choiceId'],choice_type=1,source=c.get('source'))
            owner=obs.players[c['playerId']]
            history=[dict(h,side='self' if h['player']==c['playerId'] else 'opponent') for h in obs.history]
            inp,missing,refs=project(obs.view(),owner,actions,[obs.card(i) for i in ids],history)
            pending[(c['choiceId'],c['playerId'])]=(original,ids,actions,evidence,owner,inp,missing)
        if event['op']=='entities_chosen':
            c=event['control'];key=(c['choiceId'],c['playerId'])
            if key not in pending:continue
            original,ids,actions,evidence,owner,inp,missing=pending.pop(key)
            cutoff=original['meta']['context_cutoff_event'];issues=list(missing)
            try:chosen=normalize_chosen(c['entities'],evidence)
            except ValueError as exc:chosen=set();issues.append(str(exc))
            matches=[i for i,a in enumerate(actions) if set(a['nativeSelected'])==chosen]
            proof=verify_replacements(artifact['events'],event['index'],owner,set(ids),set(ids)-chosen)
            evidence.update(proof,raw_chosen_entities=c['entities'],cleaning_source='recorded_choice_and_zone_return')
            if not proof['zone_returns_verified']:issues.append('mulligan_zone_return_mismatch')
            if len(matches)!=1:issues.append('mulligan_label_not_unique')
            info={'replay_id':original['meta']['replay_id'],'decision_id':original['meta']['decision_id'],
                  'status':'rejected' if issues else 'cleaned','issues':issues,'evidence':evidence,
                  'old_candidates':len(original['input']['legal_actions']),'new_candidates':len(actions)}
            reports.append(info);resolved[cutoff]=None
            if not issues:
                row=copy.deepcopy(original);row['input']=inp;row['target']['action_index']=matches[0]
                row['meta']['label_evidence']=evidence
                row['transition']={'label_event':event['index'],'resolution_end_event':proof['resolution_end_event'],
                    'scope':'verified_mulligan_zone_returns','observed_changes':[]}
                resolved[cutoff]=row
            if len(resolved)==len(wanted):break
    output=[]
    for row in rows:
        if row['input']['context']['phase']!='mulligan':output.append(row);continue
        cutoff=row['meta']['context_cutoff_event']
        if cutoff not in resolved:
            reports.append({'replay_id':row['meta']['replay_id'],'decision_id':row['meta']['decision_id'],
                            'status':'rejected','issues':['mulligan_answer_not_found']})
        elif resolved[cutoff] is not None:output.append(resolved[cutoff])
    return output,reports


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--index',default='local/account-batch/standard-dataset-index.json')
    parser.add_argument('--output',default='local/training-clean-mulligan-v1');args=parser.parse_args()
    index=json.loads(Path(args.index).read_text('utf-8'));root=Path(args.output);root.mkdir(parents=True,exist_ok=True)
    result=copy.deepcopy(index);result['replays']=[];all_reports=[]
    for entry in index['replays']:
        if entry.get('training_scope')!='standard':continue
        rid=entry['replay_id'];oldpath=Path(entry['samples_path'])
        rows=[json.loads(line) for line in oldpath.read_text('utf-8').splitlines() if line.strip()]
        artifact=json.loads((Path('local/replays')/(rid+'.ssr.json')).read_text('utf-8'))
        cleaned,reports=clean_rows(rows,artifact);all_reports.extend(reports)
        out=root/rid;out.mkdir(parents=True,exist_ok=True)
        for row in cleaned:
            cp=row['meta'].get('checkpoint')
            if cp and not Path(cp).is_absolute():row['meta']['checkpoint']=str((oldpath.parent/cp).resolve())
        dest=out/'samples.jsonl';dest.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in cleaned),encoding='utf-8')
        item=dict(entry,samples_path=str(dest.resolve()),samples=len(cleaned),mulligan_cleaning_version=1,
                  original_samples_sha256=hashlib.sha256(oldpath.read_bytes()).hexdigest())
        result['replays'].append(item)
    stats={'replays':len(result['replays']),'samples':sum(r['samples'] for r in result['replays']),
           'mulligans':dict(Counter(r['status'] for r in all_reports)),
           'removed_fixed_cards':dict(Counter(f['reason'] for r in all_reports for f in r.get('evidence',{}).get('fixed_entities',[]))),
           'issues':dict(Counter(i for r in all_reports for i in r['issues']))}
    (root/'cleaning-report.json').write_text(json.dumps({'summary':stats,'decisions':all_reports},ensure_ascii=False,indent=2),encoding='utf-8')
    result['mulligan_cleaning']=stats
    (root/'standard-dataset-index.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(stats),flush=True)


if __name__=='__main__':main()
