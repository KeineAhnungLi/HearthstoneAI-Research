"""Check physical actor, owner, and disclosure boundaries on two original captures."""
from bisect import bisect_right
from copy import deepcopy
import json
from pathlib import Path
import sys

from collect_worker_evidence import STAGE, write
sys.path.insert(0,str(STAGE.parent.parent))
from recompile_3702 import (Observation, held_gift_actors, revealed_grove_draw, restore_held_gifts,
                            shatter_parent_reveals)


def artifact(prefix,manifest):
    row=next(r for r in json.loads((STAGE/'fixes'/manifest).read_bytes()) if r['replay_id'].startswith(prefix))
    return json.loads(Path(row['artifact_path']).read_bytes())


def main():
    game=artifact('cf1b7e9c','held-gifts-focus.json')
    events=game['events']
    positions=[e['index'] for e in events]
    obs=Observation(game)
    for event in events[:bisect_right(positions,2724)]:
        obs.apply(event)
    cp=obs.checkpoint()
    grants=held_gift_actors(events)[0]
    def active(checkpoint,rows=events,indices=positions):
        return any(g['actor']==148 and g['target']==142 for g in
                   restore_held_gifts(deepcopy(checkpoint),grants,rows,indices))
    cases={'real_grant':active(cp)}
    wrong=deepcopy(cp)
    next(c for c in wrong['completedChoices'] if c['source']==141)['player']=2
    cases['different_choice_owner_rejected']=not active(wrong)
    wrong=deepcopy(cp)
    next(c for c in wrong['entities'] if c['entity']==148)['tags']['49']=4
    cases['retired_actor_rejected']=not active(wrong)
    changed=[dict(e,op='change_entity',entity=142) if e['index']==2715 else e for e in events]
    cases['transformed_host_rejected']=not active(cp,changed)
    game=artifact('3a724c03','grove-spirit-focus.json')
    events=game['events']
    split=shatter_parent_reveals(events).get(0,{})
    cases['tagged_halves_known_family']=split.get(13,{}).get('cardId')=='CATA_489'
    wrong=[dict(e,tags={k:v for k,v in e['tags'].items() if k!='4240'})
           if e['index']==807 else e for e in events]
    cases['unmarked_second_half_rejected']=13 not in shatter_parent_reveals(wrong).get(0,{})
    reveal=next(e for e in events if e['index']==753)
    action={'action':{'kind':'play'},'player':1,'source':5}
    cases['reveal_magnitude']=revealed_grove_draw(action,reveal)==3
    cases['wrong_physical_spell_rejected']=revealed_grove_draw(dict(action,source=13),reveal) is None
    cases['noncomplementary_pair_rejected']=revealed_grove_draw(action,dict(reveal,tags=reveal['tags']|{'3':3})) is None
    if not all(cases.values()):
        raise ValueError(cases)
    dest=(STAGE/'fixes/current-focus').resolve(strict=True)
    if dest.drive.upper()!='D:':
        raise ValueError('Results belong on D:')
    write(dest/'boundary-checks.json',cases)
    print(json.dumps(cases))


if __name__=='__main__':
    main()
