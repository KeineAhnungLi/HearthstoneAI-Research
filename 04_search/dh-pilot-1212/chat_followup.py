"""Replay just the two prefixes needed for the follow-up questions.
Only the active DH's own cards and the public action record go to the question writer.
"""
from turn_diagnostic import quiet_bridge,load_pilot,restore,visible,OUT
from summarize import RUN,read,save
from human_probe import take_row
from tempo_search import public,describe,cn,digest
import json

def extract(bridge,models,case):
    folder=RUN/case
    sealed=read(folder/'A.json')
    state,obs=restore(bridge,models,folder,sealed)
    owner=state['current']
    coins=[m['turn'] for m in obs['context']['history'] if m['side']=='opponent' and m['kind']=='play' and m['card']=='GAME_005']
    plays=[]
    with (folder/'A.jsonl').open(encoding='utf8') as stream:
        for _ in range(sealed['root_step']):next(stream)
        while state['turn']<sealed['turn']+2:
            row=json.loads(next(stream))
            plays.append(row['engine_action']['label'])
            state=take_row(bridge,state,row)
    assert state['current']==owner and state['turn']==sealed['turn']+2
    next_obs=public(bridge,state)
    ctx=next_obs['context']
    hand=[(cn(m['id']),m['cost']) for m in ctx['entities'] if m['owner']=='self' and m['zone']=='hand']
    assert len(hand)==visible(ctx)['self']['hand']
    return dict(case=case,root_key=sealed['root_key'],coin_played_by_enemy_on=coins,board_at_start=visible(obs['context']),
        historical_line=plays,own_next_turn=visible(ctx),hand=hand,
        reborn=[cn(m['id']) for m in ctx['entities'] if m['zone']=='field' and m.get('reborn')],
        legal=[describe(next_obs,x) for x in next_obs['legal_actions']],next_key=digest(next_obs))
if __name__=='__main__':
    models,_,backend=load_pilot()
    result={}
    for case in ['Q02','Q06']:
        with quiet_bridge(backend.DOTNET) as bridge:
            result[case]=extract(bridge,models,case)
            print(json.dumps(result[case],ensure_ascii=False),flush=True)
    save(OUT/'chat_next_turns.json',result)
