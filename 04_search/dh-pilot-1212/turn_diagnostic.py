"""Post-hoc Q03/Q06 exhaustive-to-handoff diagnostic. Never change the pilot files."""
from collections import Counter, deque
from contextlib import contextmanager
from hashlib import sha256
import json
import subprocess
from pilot_entry import DLL, HERE, load_pilot
from tempo_search import digest, cn, public, panels, describe, score, COEFF

RUN = HERE / 'runs/round1'
OUT = HERE / 'diagnostics'
CAP, DEPTH = 200, 6


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


@contextmanager
def quiet_bridge(dotnet):
    # Reuse r302's one-line protocol, without adding to the shared engine.log.
    with subprocess.Popen([str(dotnet), str(DLL)], cwd=HERE,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding='utf-8', text=True, bufsize=1,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        class Pipe:
            def send(self, cmd):
                proc.stdin.write(json.dumps(cmd) + '\n')
                proc.stdin.flush()
                data = json.loads(proc.stdout.readline())
                check(data.get('ok'), data.get('error'))
                return data['state']
        try:
            yield Pipe()
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()


def restore(b, models, folder, sealed):
    from play_burn_mage import deck_spec
    from ai_contract import EngineSession
    specs = [deck_spec(models[n])[0] for n in ('dh','blood')]
    if sealed['seat'] == 2:
        specs.reverse()
    b.send(dict(command='new', seed=sealed['seed'], decks=specs))
    s = EngineSession(b)
    obs = s.observe()
    prefix = []
    with (folder/'A.jsonl').open(encoding='utf-8') as stream:
        for i in range(sealed['root_step']):
            row = json.loads(next(stream))
            raw = s.raw
            check((row['revision'], row['turn'], row['seed'], row['step']) ==
                  (raw['revision'], raw['turn'], sealed['seed'], i), f'prefix metadata {i}')
            matches = [k for k,a in enumerate(raw['actions']) if a == row['engine_action']]
            check(len(matches) == 1, f'prefix action {i}')
            j = matches[0]
            a = obs['input']['legal_actions'][j]
            prefix.append(dict(turn=raw['turn'], key=a['key'], kind=a['kind'], index=j))
            obs = s.step(obs['turn_layer']['handles'][j], include_delta=False)['next']
    check(digest(prefix) == sealed['prefix_hash'], 'prefix hash')
    check((s.raw['turn'],s.raw['revision']) == (sealed['turn'],sealed['revision']), 'root revision')
    root = public(b,s.raw)
    check(digest(root) == sealed['root_key'] == sealed['search']['root_key'], 'public projection')
    check(root['legal_actions'] == sealed['actions'] and root['context'] == sealed['context'], 'ordered legal set')
    return s.raw,root


def visible(ctx):
    cards, players, boards = panels(ctx)
    result = {}
    for side,p in players.items():
        h=cards[p['hero']]
        result[side] = dict(hp=h['health'], armor=h.get('armor') or 0,
            mana=p['mana'], hand=p['handCount'],
            board=[[cn(c['id']) or c['id'], c['atk'], c['health']] for c in boards[side]])
    return result


def enumerate_turn(b, raw, root, sealed):
    base,terms = score(root['context'])
    queue = deque()
    def expand(inp,path,labels):
        for j,a in sorted(enumerate(inp['legal_actions']), key=lambda x:x[1]['key']):
            queue.append((inp, path+[j], labels+[describe(inp,a)]))
    expand(root,[],[])
    status_score = {'win':1000000, 'self_loss':-1000000, 'tie':0}
    before = digest(b.send(dict(command='ai_state')))
    paths = []
    while queue and len(paths) < CAP:
        parent,path,labels = queue.popleft()
        response=b.send(dict(command='ai_turn_preview', revision=raw['revision'], path=path, randomChoices=[]))
        status = response['status']
        row=dict(path=path, labels=labels, status=status)
        paths.append(row)
        if status in status_score:
            row.update(value=status_score[status],terms=None)
            continue
        if status == 'ended':
            # Evaluate the position before handing off. Never access the opponent's new state.
            leaf = parent
        elif status == 'progress':
            state = response['state']
            if state.get('current') != raw['current'] or state['turn'] != raw['turn']:
                row['unknown'] = 'crossed_turn'
                continue
            if state.get('choice') or any(a['kind']=='choice' for a in state['actions']):
                row['unknown'] = 'choice_pending'
                continue
            try:
                leaf = public(b,state)
            except ValueError:
                row['unknown'] = 'missing_public_view'
                continue
            if leaf['context']['activeSide'] != 'self' or not leaf['legal_actions']:
                row['unknown'] = 'pending_resolution'
                continue
            row['next_visible'] = digest(leaf)
            if len(path) == DEPTH:
                row['cut'] = 'depth_limit'
            else:
                expand(leaf,path,labels)
        else:
            row['unknown'] = response.get('reason') or status
            continue
        ctx=leaf['context']
        now,components = score(ctx)
        row.update(value=now-base, terms={k:v-terms[k] for k,v in components.items()},
                   visible=visible(ctx), context_excluding_history=digest({k:v for k,v in ctx.items() if k!='history'}))
    check(before == digest(b.send(dict(command='ai_state'))), 'authority changed')
    by_path = {tuple(r['path']):r for r in paths}
    for old in sealed['search']['paths']:
        new = by_path[tuple(old['path'])]
        for k in ('status','value','terms','labels','unknown','next_visible'):
            check(new.get(k) == old.get(k), f"pilot mismatch {old['path']} {k}")
    complete = [r for r in paths if r['status'] == 'ended' or r['status'] in status_score]
    best = {}
    for i in range(len(root['legal_actions'])):
        subset=[r for r in complete if r['path'][0] == i]
        top=max((r['value'] for r in subset),default=None)
        best[i]=dict(first=describe(root,root['legal_actions'][i]), completed=len(subset), best=top,
                     paths=[r['path'] for r in subset if r['value']==top])
    return dict(post_hoc=True, root_key=digest(root), prefix_hash=sealed['prefix_hash'],
        prefix_steps=sealed['root_step'], exact_ordered_actions=True, root_unchanged=True,
        checked_original_paths=len(sealed['search']['paths']), start=visible(root['context']),
        anchor_terms=terms, coefficients=COEFF, limit_paths=CAP, limit_depth=DEPTH,
        scoring='Delta from root immediately before handoff. No opponent draw or end effects.',
        n_probes=len(paths), max_depth=max(len(r['path']) for r in paths),
        n_complete=len(complete), n_pending=len(queue), cuts=dict(Counter(r.get('unknown') or r.get('cut')
            for r in paths if 'unknown' in r or 'cut' in r)), best_by_first=best, paths=paths)


def main():
    protocol=json.loads((RUN/'protocol.json').read_text(encoding='utf-8'))
    for p in (DLL,HERE/'pilot_entry.py',HERE/'tempo_search.py',HERE/'run_pilot.py'):
        check(sha256(p.read_bytes()).hexdigest()==protocol['inputs'][p.name],p)
    check(protocol['coef']==COEFF,'weights')
    models,_,backend = load_pilot()
    OUT.mkdir(exist_ok=True)
    for case in ('Q03','Q06'):
        folder=RUN/case
        sealed=json.loads((folder/'A.json').read_text(encoding='utf-8'))
        with quiet_bridge(backend.DOTNET) as b:
            raw,root=restore(b,models,folder,sealed)
            report=enumerate_turn(b,raw,root,sealed)
        report.update(case=case,seed=sealed['seed'],seat=sealed['seat'],inputs=protocol['inputs'])
        (OUT/(case+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(case,report['n_probes'],report['n_complete'],report['n_pending'],report['cuts'],report['best_by_first'])


if __name__=='__main__':
    main()
