"""One expert turn from the sealed Q06 run. No new game or training data."""
from turn_diagnostic import quiet_bridge, load_pilot, restore, visible, OUT, enumerate_turn
from summarize import RUN, read, save
from human_probe import take_row
from tempo_search import public, evaluate, digest, describe, cn
from native_beam import plan
import json

def main():
    q=RUN/'Q06'
    a=read(q/'A.json')
    prior=read(OUT/'chat_next_turns.json')['Q06']
    models,_,backend=load_pilot()
    with quiet_bridge(backend.DOTNET) as b:
        st,_=restore(b,models,q,a)
        owner=st['current']
        prefix=[]
        with (q/'A.jsonl').open(encoding='utf8') as source:
            for _ in range(a['root_step']):next(source)
            while st['turn']<a['turn']+2:
                row=json.loads(next(source))
                prefix.append(row['engine_action']['label'])
                st=take_row(b,st,row)
        assert st['current']==owner and prefix==prior['historical_line']
        inp=public(b,st)
        assert digest(inp)==prior['next_key'] and visible(inp['context'])==prior['own_next_turn']
        check=evaluate(b,st)
        beam=plan(b,st,inp)
        sealed=dict(prefix_hash=digest([a['prefix_hash'],prefix]),root_step=a['root_step']+len(prefix),search=check)
        r=enumerate_turn(b,st,inp,sealed)
        assert not r['n_pending'] and not r['cuts'] and r['root_unchanged']
    def activity(s):
        if s=='使用英雄技能':return 'power'
        if s=='结束回合':return 'end'
        assert '攻击' in s
        return ('hero' if s.startswith('己方英雄') else 'minion')+('/face' if s.endswith('对方英雄') else '/trade')
    patterns={'A':['hero/trade','minion/face'],'B':['minion/face','hero/trade'],'C':['minion/trade','hero/face'],'D':['hero/face','minion/face']}
    found={}
    for name,wanted in patterns.items():
        matches=[p for p in r['paths'] if p['status']=='ended' and
                 ([activity(s) for s in p['labels'] if '攻击' in s]==wanted or (name=='D' and [activity(s) for s in p['labels'] if '攻击' in s]==wanted[::-1]))]
        assert matches and len({p['context_excluding_history'] for p in matches})==1
        found[name]=matches[0]
    # Keep any comparison to the historical PPO rollout separate from the planner.
    recorded=[json.loads(s)['engine_action']['label'] for s in (q/'A.jsonl').read_text(encoding='utf8').splitlines() if json.loads(s)['turn']==st['turn']]
    output=dict(post_hoc=True,expert={'case':'Q06', 'own_turn':3,'choice':'A',
        'line':found['A']['labels'],'risk_guidance':'对血 DK，安全时可用英雄血量换节奏。先检查行动本身与已知反斩杀，交换后约剩 3 到 4 血提高警惕。后期另算戈霍恩。该经验是风险提示，非硬禁令。'},
        visible_root=prior,first=check['B']['labels'],two=check['C']['labels'],beam=beam,
        attempts=r['n_probes'],completed=r['n_complete'],best=max(p['value'] for p in r['paths'] if p['status']=='ended'),
        routes=found,history_ppo=recorded,root_unchanged=r['root_unchanged'])
    save(OUT/'Q06_T3_routes.json',output)
    print('Summary',r['n_probes'],r['n_complete'],output['best'],beam,recorded)
    for name,p in found.items():print(name,p['labels'],p['visible'],p['value'])
if __name__=='__main__': main()
