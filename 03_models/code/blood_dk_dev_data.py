"""Stage frozen specialist data and paired replay-supervision rows for GPU training."""
import argparse
from collections import Counter
import gzip
import json
import random

import torch

from ai_contract import project
from replay_training import Observation
from run_burn_mage_transfer import DK_OUT, GENERAL, LOCAL, prepare_specialist
from train_deck_policy import deck_overlap
from train_general_policy import compact
from train_ranked_policies import read, rows, write


OUT = LOCAL / 'blood-dk-dev-1124'


def public_effects(obs, player):
    raw=obs.view()
    view=project(raw, player, [])[0]['context']
    entities={e['ref']:e for e in view['entities']}
    numbers=[]
    for side in view['players']:
        hero=entities[side['hero']]
        numbers.extend([hero.get('health',0),hero.get('armor',0),len(side['field']),side['handCount']])
    numbers.append(view['players'][0]['mana'])
    raw_boards=[{e['entity']:e['health'] for e in p['field']}
                for p in sorted(raw['players'],key=lambda p:p['entity']!=player)]
    return numbers,raw_boards


def paired_rows(game, artifact, samples):
    obs=Observation(artifact,track_rules=False,capture_turn_starts=False)
    open_rows={}
    end_rows={}
    for row in samples:
        t=row['transition']
        inp=row['input']
        label=row['target']['action_index']
        if (row['meta'].get('training_scope')!='standard' or t['scope']!='recorded_root_block'
                or sum(inp['legal_mask'])<2 or not inp['legal_mask'][label]
                or inp['legal_actions'][label]['kind'] not in ('play','attack','hero_power','activate','prepare','trade')):
            continue
        open_rows.setdefault(t['label_event'],[]).append(row)
    for event in artifact['events']:
        index=event['index']
        for row in open_rows.get(index,[]):
            actor=obs.players.get(row['meta']['player'])
            if actor:
                before=public_effects(obs,actor)
                end_rows.setdefault(row['transition']['resolution_end_event'],[]).append(
                    (row,actor,obs.epoch,before))
        obs.apply(event)
        for row,actor,epoch,(before,old_board) in end_rows.pop(index,[]):
            if epoch!=obs.epoch or actor not in obs.players.values():
                continue
            after,new_board=public_effects(obs,actor)
            delta=[b-a for a,b in zip(before,after)]
            for a,b in zip(old_board,new_board):
                delta.extend([len(b.keys()-a.keys()),len(a.keys()-b.keys()),
                              sum(b[i]!=a[i] for i in a.keys()&b.keys())])
            # Use observed tag values as outcomes, with no hidden identities.
            row=compact(row)
            inp=row['input']
            inp['context']['knownDeck']=game['known_deck']
            yield dict(input=inp,label=row['target']['action_index'],delta=delta,
                       match_key=game['match_key'],split=game['split'],decision_id=row['meta']['decision_id'])


def prepare():
    torch.set_num_threads(1)
    OUT.mkdir(parents=True,exist_ok=True)
    frozen=read(DK_OUT/'frozen-split.json')
    group,prepared,cleaned=prepare_specialist(frozen,'deathknight',read(GENERAL/'turn-replacements.json'))
    group={**group,'games':[{k:v for k,v in g.items() if k!='rows'} for g in group['games']]}
    with gzip.open(OUT/'specialist.json.gz','wt',encoding='utf8',compresslevel=3) as f:
        json.dump(dict(group=group,prepared=prepared,cleaning=dict(cleaned)),f,ensure_ascii=False)
    print('specialist ready', flush=True)


def prepare_corpus(limit):
    OUT.mkdir(parents=True,exist_ok=True)
    frozen=read(DK_OUT/'frozen-split.json')
    deck=frozen['deathknight_deck']['cards']
    corpus=read(GENERAL/'corpus.json')['games']
    protected={g['match_key'] for g in frozen['deathknight']}
    protected.update(g['match_key'] for g in corpus
                     if g['class_name']=='deathknight' and g['recorded_deck']
                     and deck_overlap(g['recorded_deck'],deck)>=.8)
    counts=Counter(); games=Counter(); skipped=Counter(); seen=set(); classes=Counter()
    destination=OUT/'mechanism.jsonl.gz'
    with gzip.open(destination,'wt',encoding='utf-8',compresslevel=3) as f:
        games_order=sorted(corpus,key=lambda g:(g['match_key'],g['replay_id']))
        random.Random(1124).shuffle(games_order)
        for game in games_order:
            match=game['match_key']
            split=game['split']
            if match in protected or match in seen or split not in ('train','validation'):
                continue
            max_rows=limit if split=='train' else max(500,limit//10)
            if counts[split]>=max_rows:
                continue
            seen.add(match)
            rid=game['replay_id']
            try:
                artifact=read(LOCAL/'replays'/f'{rid}.ssr.json')
                selected=list(paired_rows(game,artifact,rows(game['samples_path'])))
            except (KeyError,ValueError,TypeError,IndexError,FileNotFoundError,AttributeError) as e:
                skipped[type(e).__name__]+=1
                continue
            selected=selected[:max_rows-counts[split]]
            if selected:
                games[split]+=1
            for row in selected:
                f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
            counts[split]+=len(selected)
            classes[f'{split}:{game["class_name"]}']+=len(selected)
            if games[split] and games[split]%200==0 and selected:
                print(dict(games),dict(counts),flush=True)
    write(OUT/'mechanism-coverage.json',dict(matches=games,rows=counts,classes=classes,
          protected_matches=len(protected),skipped=skipped))
    print(dict(counts),dict(games),dict(skipped),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('specialist','corpus'))
    parser.add_argument('--limit',type=int,default=30000)
    args=parser.parse_args()
    prepare() if args.stage=='specialist' else prepare_corpus(args.limit)
