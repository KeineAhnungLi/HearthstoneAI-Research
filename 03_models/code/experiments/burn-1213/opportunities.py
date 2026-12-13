"""Read only the first independently restored observed decision per player turn, after BC is frozen."""
import json, sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/'model'),str(ROOT/'math')]
import torch
from deck_policy import PolicyRunner
from burn_planner import RULESET,plan_burn
torch.set_num_threads(1)
def analyze():
    model=PolicyRunner(ROOT/'kaggle/specialist/result/bc/best.pt')
    out=[];stats=Counter()
    for folder in ('enhanced','diamond_plus'):
        games=json.loads((ROOT/'strict'/folder/'approved.json').read_bytes())['replays']
        for r in games:
            seen=set()
            for raw in Path(r['samples_path']).read_bytes().splitlines():
                row=json.loads(raw);inp=row['input'];c=inp['context']
                proof=row['meta'].get('target_proof',{})
                if proof.get('engine')!=RULESET or proof.get('cutoff')!=row['meta']['context_cutoff_event']:continue
                if c['activeSide']!='self' or c['phase']!='action' or c['turn'] in seen:continue
                seen.add(c['turn'])
                # Use the matching restored-prefix ruleset, never a substituted build number.
                from copy import deepcopy
                model_inp=deepcopy(inp)
                for ent in model_inp['context']['entities']:
                    if ent['owner']!='self':
                        ent.pop('illusionStatus',None);ent.pop('effects',None)
                    ent.pop('darkGifts',None)
                    if ent.get('assembleRecipe') and not ent.get('assembled'):ent['assembleRecipe']=[0,0,0]
                p=model.choose(model_inp)['action_index']
                projected=dict(inp,context=dict(c,ruleset=proof['engine']))
                draft=plan_burn(projected,turns=2,max_nodes=700)
                t=row['target']['action_index']
                stats['observations']+=1
                if draft['status']!='modeled':stats['unmodeled']+=1;continue
                x=draft['current_turn'];y=draft['horizon'];lo=y['lower']
                stats.update('limits:'+l for l in draft['limits'])
                stats['lower_current_lethal']+=int(x['lower']['lethal_turn_offset']==0)
                stats['conditional_next']+=int(x['lower']['lethal_turn_offset'] is None and lo['lethal_turn_offset']==1)
                compared=(x['search_complete'] and y['search_complete'] and not draft['limits'] and p in y['by_root_action'] and t in y['by_root_action'])
                nonlethal=(lo['lethal_turn_offset'] is None)
                stats['two_roots_no_limits']+=int(compared)
                def damage(i):
                    if i in y['by_root_action']:return y['by_root_action'][i]['lower']['net_face_damage']
                def describe(i):
                    a=inp['legal_actions'][i]
                    entities={e['ref']:e['id'] for e in c['entities']}
                    return [a['kind'],entities.get(a['source']),entities.get(a['target'])]
                if compared and damage(t)>damage(p):stats['clean_human_more_damage']+=1
                out.append(dict(source=folder,game=r['replay_id'],turn=c['turn'],cutoff=proof['cutoff'],now=x['lower']['net_face_damage'],projected=lo['net_face_damage'],
                    conditional_lethal_turn=lo['lethal_turn_offset'],bc=describe(p),human=describe(t),bc_damage=damage(p),human_damage=damage(t),fully_compared=compared,
                    limits=draft['limits'],route=lo['steps']))
    data=dict(counters=stats,cases=out)
    (ROOT/'opportunities.json').write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf8')
    print(stats.most_common(18))
if __name__=='__main__':
    with torch.inference_mode():analyze()
