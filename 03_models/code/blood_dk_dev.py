"""Run the isolated Blood DK developer-machine evaluation and replay probes."""
import argparse
import hashlib
import json
from pathlib import Path

import torch

from ai_contract import EngineSession
from evaluate_blood_dk_field import DLL, TOOLS, run
from burn_mage_transfer_ppo import DH, DK
from play_burn_mage import Bridge, PolicyRunner, deck_spec, play, rank_actions
from train_ranked_policies import LOCAL, write


OUT = LOCAL / 'blood-dk-dev-1124'
OLD = LOCAL / 'blood-dk-initialization-1123'
SEEDS = (986101, 986117, 986133, 986159)
POLICIES = {d.name: next(d.glob('*/best.pt')) for d in sorted((OLD / 'models').glob('*'))}
MAGE = next((LOCAL / 'burn-mage-443-runs/training').glob('*/best.pt'))
SFT = next((LOCAL / 'burn-mage-transfer-1123/sft').glob('mage-*/best.pt'))
FIELD = {key: dict(name=key, path=str(path), class_name='mage', guard=guard)
         for key, path, guard in [('mage443', MAGE, False), ('mageSft', SFT, False), ('mageGuard', SFT, True)]}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def act(bridge, state, action):
    return bridge.send(dict(command='act', revision=state['revision'], index=state['actions'].index(action)))


def rows(path):
    return [json.loads(line) for line in path.read_text('utf-8').splitlines()]


def recover(bridge, seed, seat, training_seed, stop):
    players = [PolicyRunner(POLICIES[f'random-{training_seed}']), PolicyRunner(MAGE)]
    if seat == 2:
        players.reverse()
    a, b = [rows(OLD / f'paired/games/{kind}-{training_seed}-combo-{seed}-seat{seat}.jsonl')
            for kind in ('random', 'pretrained')]
    state = bridge.send(dict(command='new', seed=seed, decks=[deck_spec(r)[0] for r in players]))
    for left, right in zip(a[:stop], b[:stop]):
        assert left['action'] == right['action']
        assert len(state['actions']) == left['candidates']
        state = act(bridge, state, left['engine_action'])
        assert [{k:p['hero'][k] for k in ('health','armor')} for p in state['players']] == left['heroes_after']
    save = bridge.send(dict(command='save'))['saveId']
    return state, save, a[stop]['engine_action'], b[stop]['engine_action']


def probes(smoke=False, policy_only=False, *, out=OUT, dll=DLL, tools=None):
    folder = out / ('acceptance-policy' if policy_only else 'acceptance' if smoke else 'routes')
    folder.mkdir(parents=True, exist_ok=True)
    mage = PolicyRunner(MAGE)
    experiments = [(963211, 2, 1123, 14), (963251, 1, 1124, 19)]
    tools = {} if policy_only else TOOLS if tools is None else tools
    fixed = tools.get('lethal_fixed_nodes') is not None
    if fixed and smoke:
        protocol = dict(tools=tools, bridge_sha256=hashlib.sha256(dll.read_bytes()).hexdigest(),
                        checkpoints={str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in (MAGE, POLICIES['random-1123'])})
        config = folder / 'config.json'
        if config.exists() and json.loads(config.read_text('utf-8')) != protocol:
            raise ValueError('Existing acceptance test uses a different protocol')
        write(config, protocol)
    bridge = Bridge(dll, timeout=70)
    try:
        records = []
        for seed, seat, train_seed, stop in experiments[:1] if smoke else experiments:
            state, save, original, alternative = recover(bridge, seed, seat, train_seed, stop)
            root_policy = PolicyRunner(POLICIES[f'random-{train_seed}'])
            board = EngineSession(bridge).observe(snapshot=state)['input']
            rank = rank_actions(root_policy, EngineSession(bridge).observe(snapshot=state), deck_spec(root_policy)[1])
            for _ in range(2):
                restored = bridge.send(dict(command='load', saveId=save))
                prediction = EngineSession(bridge).observe(snapshot=restored)
                assert digest(prediction['input']) == digest(board)
                assert rank_actions(root_policy, prediction, deck_spec(root_policy)[1]) == rank
            if smoke:
                lines = [('aa1', [original]), ('aa2', [original])]
            elif seed == 963211:
                lines = [('bloodfiend', [original]), ('elise', [alternative])]
            else:
                lines = [(f'{attack}-{follow}', [action, follow])
                         for attack, action in [('face', original), ('trade', alternative)]
                         for follow in ('end', 'treant')]
            for line, actions in lines:
                if smoke and fixed and line == 'aa2':
                    # Repeat across processes, as paired field games use independent bridge workers.
                    bridge.close()
                    bridge = Bridge(dll, timeout=70)
                    state, save, original, alternative = recover(bridge, seed, seat, train_seed, stop)
                    if digest(EngineSession(bridge).observe(snapshot=state)['input']) != digest(board):
                        raise ValueError('Replay restore across bridge processes changed the starting observation')
                for style in ['random'] if smoke else ['random', 'pretrained']:
                    runner = PolicyRunner(POLICIES[f'{style}-{train_seed}'])
                    for future in [seed] if smoke else SEEDS:
                        path = folder / f'{seed}-{line}-{style}-{future}.json'
                        if path.exists():
                            records.extend(rows(path))
                            continue
                        live = bridge.send(dict(command='ai_rollout_load', saveId=save, futureSeed=future))
                        applied = []
                        try:
                            for action in actions:
                                if isinstance(action, str):
                                    if action == 'treant':
                                        selected = next(x for x in live['actions'] if x['kind']=='play' and 'Tranquil Treant' in x['label'])
                                        applied.append(selected)
                                        live = act(bridge, live, selected)
                                    action = next(x for x in live['actions'] if x['kind']=='end')
                                applied.append(action)
                                live = act(bridge, live, action)
                        except (ValueError, StopIteration):
                            record = dict(seed=seed,line=line,style=style,future=future,status='illegal_prefix',applied=applied)
                        else:
                            with path.with_suffix('.jsonl').open('w', encoding='utf-8') as trace:
                                result = play(runner, seed, seat-1, 900, trace, opponent_policy=mage,
                                              mirror_decks=False, compact=True, auto_rank_tools=False,
                                              bridge_instance=bridge, start_snapshot=live, audit=True,
                                              tool_traces=True, **tools)
                            record = dict(seed=seed,line=line,style=style,future=future,status=result['model_result'],
                                          applied=applied, trace=path.with_suffix('.jsonl').name)
                        path.write_text(json.dumps(record, ensure_ascii=False)+'\n', encoding='utf-8')
                        records.append(record)
            write(folder / f'root-{seed}.json', dict(save=save, input_hash=digest(board),
                  candidate_count=len(rank), preferred=state['actions'][rank[0]], bridge_sha256=hashlib.sha256(dll.read_bytes()).hexdigest()))
        if smoke:
            a, b = [rows(folder / r['trace']) for r in records]
            difference = next((i for i,(x,y) in enumerate(zip(a,b)) if any(
                x[k]!=y[k] for k in ('input_sha256','model_preferred','engine_action','action','heroes_after'))), None)
            if difference is None and len(a)!=len(b):
                difference = min(len(a),len(b))
            write(folder / 'aa.json',dict(first_different_step=difference, recorded_steps=[len(a),len(b)],
                  outcomes=[r['status'] for r in records]))
            if fixed and (difference is not None or not a or records[0]['status'] != records[1]['status']):
                raise RuntimeError('Fixed-node A/A diverged; see '+str(folder / 'aa.json'))
        write(folder / 'results.json', records)
        print('complete',folder,len(records),flush=True)
    finally:
        bridge.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('smoke','smoke-policy','routes','field','trained-field'))
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--arms', nargs='+')
    parser.add_argument('--seed', type=int, default=1123)
    parser.add_argument('--output-root', type=Path, default=OUT)
    parser.add_argument('--bridge', type=Path, default=DLL)
    parser.add_argument('--fixed-nodes', type=int, nargs=2, metavar=('LETHAL','GUARD'))
    parser.add_argument('--game-seeds', type=int, nargs='+')
    parser.add_argument('--series', choices=('budget','pretraining','confirmation','confirmation-pretraining'),
                        default='pretraining')
    args = parser.parse_args()
    tools = dict(TOOLS)
    if args.fixed_nodes:
        if min(args.fixed_nodes) < 1 or args.output_root.resolve() == OUT.resolve():
            parser.error('Fixed-node runs need positive budgets and a separate --output-root')
        tools.update(lethal_fixed_nodes=args.fixed_nodes[0],guard_fixed_nodes=args.fixed_nodes[1])
    torch.set_num_threads(1)
    if args.mode == 'field':
        run(args.output_root/'old-model-field', args.workers,
            paired_field=(POLICIES, FIELD, args.game_seeds or SEEDS), audit=True, tools=tools, dll=args.bridge)
    elif args.mode == 'trained-field':
        if not args.arms:
            parser.error('trained-field needs --arms')
        policies={arm:next((OUT/'neural'/arm/str(args.seed)).glob('*/best.pt')) for arm in args.arms}
        field=dict(mage443=FIELD['mage443'],blood=dict(name='blood',path=str(DK),class_name='deathknight',guard=False),
                   quest=dict(name='quest',path=str(DH),class_name='demonhunter',guard=False))
        seeds=(987011,987031,987043,987057)
        if args.series.startswith('confirmation'):
            legacy=next((LOCAL/'burn-mage-v2/training').glob('*/best.pt'))
            field={'mage121':dict(name='mage121',path=str(legacy),class_name='mage',guard=False)}
            seeds=(987211,987241,987247,987269,987283,987293) if args.series=='confirmation' else (
                987307,987319,987337,987349,987367,987377)
        run(args.output_root/f'trained-{args.series}-{args.seed}',args.workers,
            paired_field=(policies,field,args.game_seeds or seeds),audit=True, tools=tools, dll=args.bridge)
    else:
        probes(args.mode.startswith('smoke'),args.mode == 'smoke-policy',out=args.output_root,dll=args.bridge,tools=tools)


if __name__ == '__main__':
    main()
