"""Inspect paired SoloStone games without counting rejected attempts as results."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from pathlib import Path
import json


def read(path):
    return json.loads(path.read_text('utf-8'))


def names(roster, ids):
    return [roster[key]['name'] if key is not None else None for key in ids]


def proof_actions(proof):
    route=[]
    while proof and proof.get('kind')=='decision':
        route.append(proof['action']['actionView'])
        outcomes=proof.get('outcomes',[])
        if len(outcomes)!=1 or outcomes[0].get('randomChoices'):
            break
        proof=outcomes[0].get('next')
    return route


def inspect(root):
    roster=read(root/'config.json')['roster']
    swiss=read(root/'standings.json')
    pairs=list(sorted(root.glob('round-*/table-*/result.json')))
    matrix=list(sorted((root/'rank-matrix').rglob('result.json')))
    completed=Counter()
    statuses=Counter()
    nested=defaultdict(lambda:defaultdict(Counter))
    direct=defaultdict(Counter)
    swiss_nested=defaultdict(Counter)
    retries=Counter()
    guard=Counter()
    actual_changes=Counter()
    examples=defaultdict(list)
    lane_counts=Counter()
    swiss_models=defaultdict(Counter)
    for origin,files in (('swiss',pairs),('matrix',matrix)):
        for file in files:
            result=read(file)
            left,right=result['players']
            statuses[(origin,result['status'])]+=1
            for attempt in result.get('rejected_attempts',[]):
                for x in attempt['errors']:
                    retries[(origin,x['error'])]+=1
            if result['status']!='completed':
                continue
            a,b=roster[left],roster[right]
            class_name=a['class_name']
            games=result['games']
            assert len(games)==2 and {g['seed'] for g in games}=={result['seed']}
            assert {g['model_seat'] for g in games}=={1,2}
            for game in games:
                winner=game['winner']
                assert winner in (left,right,None)
                completed[origin]+=1
                if origin=='matrix':
                    lane_counts[(class_name,winner or 'draw',game['model_seat'])]+=1
                    direct[tuple(names(roster,(left,right)))][roster[winner]['rank_cohort'] if winner else 'draw']+=1
                    for m in (a,b):
                        nested[class_name][m['rank_cohort']]['draw' if not winner else 'win' if winner==m['id'] else 'loss']+=1
                elif origin=='swiss':
                    for m in (a,b):
                        swiss_models[m['name']]['draw' if not winner else 'win' if winner==m['id'] else 'loss']+=1
                    if a.get('rank_cohort') and b.get('rank_cohort') and a['deck_family']==b['deck_family']:
                        swiss_nested[tuple(names(roster,(left,right)))][roster[winner]['rank_cohort'] if winner else 'draw']+=1
                if game['turn_safety']:
                    guard.update(game['turn_safety'])
                searches={(s['turn'],s['model']):s for s in game['lethal_searches']}
                trace=file.parent/game['trace']
                rows=[json.loads(line) for line in trace.read_text('utf-8').splitlines()]
                for index, row in enumerate(rows):
                    tool=row.get('tool_evidence')
                    if not tool or tool['preferred']==tool['actual']:
                        continue
                    actor=left if row['model'] else right
                    side=game['model_seat']-1 if row['model'] else 2-game['model_seat']
                    context={'tournament':origin,'models':names(roster,(left,right)),'actor':roster[actor]['name'],
                             'seed':game['seed'],'seat':side+1,'step':row['step'],'turn':row['turn'],
                             'actor_result':'WON' if winner==actor else 'LOST' if winner else 'TIED',
                             'trace':str(trace.resolve()),'preferred':tool['preferred'],'actual':tool['actual'],
                             'heroes_before':row['heroes_before'],'heroes_after':row['heroes_after']}
                    if row['decision_source']=='certain_lethal' and searches[(row['turn'],row['model'])].get('executed_to_win'):
                        actual_changes['certain_lethal']+=1
                        target_index=index+len(tool['planned'])-1
                        examples['certain_lethal'].append(dict(context,route=tool['planned'],
                            winner_health=rows[target_index]['heroes_after']))
                    elif tool.get('rejections'):
                        for reason in ('self_loss','public_next_turn_lethal'):
                            matches=[reject for reject in tool['rejections']
                                     if reject['reason']==reason and reject['path']==[tool['preferred']]]
                            if not matches:
                                continue
                            hit=matches[0]
                            future=next((r for r in rows[index+1:] if r['model']==row['model']
                                         and r['turn']>=row['turn']+2),None)
                            survives=bool(future and future['heroes_after'][side]['health']>0)
                            actual_changes[reason]+=1
                            examples[reason].append(dict(context,planned=tool['planned'],
                                next_enemy_turn_survived=survives,threat=proof_actions(hit.get('opponent_lethal'))))
    return {'rounds':swiss['rounds_completed'],'completed_games':dict(completed),
            'hardware_budgets':{'offensive_ms':read(root/'config.json')['lethal_ms'],'defensive_preview_budget':24,
                                'defensive_reply_ms':110},'statuses':[(list(k),n) for k,n in statuses.items()],
            'retry_errors':[(list(k),n) for k,n in retries.items()],
            'swiss_ranking':swiss['ranking'],'swiss_games_by_model':swiss_models,
            'matrix_games_by_class':nested,'matrix_pairings':[(list(k),v) for k,v in direct.items()],
            'matrix_wins_by_seat':[(list(k),v) for k,v in lane_counts.items()],
            'swiss_same_deck_games':[(list(k),v) for k,v in swiss_nested.items()],
            'guard_probe_stats':guard,'verified_overrides':actual_changes,'examples':examples}


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    args=p.parse_args()
    result=inspect(args.root)
    dest=args.root/'analysis.json'
    dest.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    print('Rounds',result['rounds'],'games',result['completed_games'],'overrides',result['verified_overrides'])
