"""Preflight + optional two-game local control. No training, no network."""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
BASE = HERE.parent
VERSION = '37.0.2-standard-v3'
RUNTIME = BASE.parent / '01_engine'
SOURCE = RUNTIME / 'hearthstone/solostone'
DLL = RUNTIME / 'bridge/Bridge.dll'
CHECKPOINTS = {
    'dh': ('four-lanes-1202/ppo/ppo-b/policy-20032.pt',
           '7e2f7b119a11d007687229af75f8b358b7359535753bf5f3e2984391bbfa1aab', '33b9e1385a35'),
    'blood': ('blood-dk-dev-1124/neural/random/1125/deathknight-55d4ff1e9e4f/best.pt',
              '8fce47dba5962dac18a655740675d0f32cc7878478394e11b39d5647573ef74a', '55d4ff1e9e4f'),
}
TOOLS_OFF = dict(mirror_decks=False, auto_rank_tools=False, lethal=False,
                 opponent_lethal=False, turn_safety=False, opponent_turn_safety=False,
                 prevent_early_end=False, opponent_prevent_early_end=False,
                 dh_public_end=False, opponent_dh_public_end=False, override_choices=False,
                 compact=True, tool_traces=True)
SMOKE_SEED = 12120000


def checked(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Fingerprint mismatch: {path}')


def load_pilot():
    if HERE.drive.upper() != 'D:':
        raise ValueError('Run the local entry from its original D: directory.')
    tmp = HERE / 'temp'
    tmp.mkdir(exist_ok=True)
    for name in ('TEMP','TMP','TMPDIR','DOTNET_CLI_HOME'):
        os.environ[name] = str(tmp)
    os.environ.update(DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1')
    origin = Path(os.getenv('HS_SOLOSTONE_REPO', str(Path.home() / 'Documents/ChatGPT/games/hearthstone/solostone')))
    checked(RUNTIME / 'freeze.json', 'd367167ebc8b49ce7c9a90728238016e6994cc27e7ec91ad9b0a2f79ce25777d')
    seal = json.loads((RUNTIME/'freeze.json').read_text('utf-8-sig'))['files']
    for rel, sha in seal.items():
        if rel.startswith('bridge/') or rel.endswith(('ai_contract.py','deck_policy.py','play_burn_mage.py','backend.py')):
            checked(RUNTIME / rel, sha)
    sys.path[:0] = [str(SOURCE), str(SOURCE.parent)]
    import torch
    torch.set_num_threads(1)
    import backend
    from play_burn_mage import PolicyRunner, play
    if not Path(backend.DOTNET).is_file():
        raise FileNotFoundError(backend.DOTNET)
    # The legacy Bridge writes its log below backend.ROOT. Keep it out of frozen code.
    backend.ROOT = HERE
    models = {}
    for name, (rel, sha, key) in CHECKPOINTS.items():
        path = origin/'local'/rel
        checked(path, sha)
        policy = PolicyRunner(path)
        if (not policy.supports_mulligan or policy.deck['fingerprint'] != key or
            sum(c['count'] for c in policy.deck['cards']) != 30):
            raise ValueError(f'Invalid deck or mulligan configuration: {name}')
        models[name] = policy
    return models, play, backend


def smoke(models, play, backend):
    out = HERE / 'runs' / ('control-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    out.mkdir(parents=True, exist_ok=False)
    print('Run:', out)
    failed = []
    for seat in (0, 1):
        def check_version(raw, player):
            if raw.get('ruleset') != VERSION:
                raise ValueError(f"Wrong ruleset: {raw.get('ruleset')}")
        try:
            with (out / f'seat-{seat+1}.jsonl').open('x', encoding='utf-8') as f:
                result = play(models['dh'], SMOKE_SEED, seat, 600, f,
                              opponent_policy=models['blood'], bridge_dll=DLL,
                              on_model_state=check_version, **TOOLS_OFF)
            if result.get('lethal_searches') or result.get('turn_safety') is not None:
                raise ValueError('Unexpected tools in control')
        except Exception as exc:
            result = {'seat': seat+1, 'error': repr(exc)}
            failed.append(seat+1)
        (out / f'seat-{seat+1}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(seat+1, result.get('model_result', result.get('error')))
    if failed:
        raise SystemExit('Unfinished smoke seats: '+str(failed))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke', action='store_true', help='Play one seed in each seat, only for integration.')
    opts = parser.parse_args()
    models, play, backend = load_pilot()
    for label, p in models.items():
        print(label, p.deck['class_name'], p.deck['fingerprint'], '30 cards', 'mulligan', p.supports_mulligan)
    print('Preflight OK. D: r302 / '+VERSION+'. No matched benchmark has run.')
    if opts.smoke:
        smoke(models, play, backend)
