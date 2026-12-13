"""Pack only the frozen DH runtime, inputs and release evidence for the 5080."""
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

stage = Path(__file__).resolve().parent
repo = stage.parents[1]
old = repo/'local/blood-dk-next-1129'
engine = old/'cycle-005/attack-quota-bridge'
proof = old/'two-sol-1130'
bc = repo/'local/retrain-3702-amber/deliverables/imitation/demonhunter/demonhunter-33b9e1385a35'
panel = json.loads((old/'5080-verify-1130/paired-verify-1130/config.json').read_text('utf-8-sig'))
files = {f'engine/{p.name}':p for p in engine.iterdir() if p.is_file()}
files.update({f'code/{name}.py':repo/(name+'.py') for name in (
    'dh_scale_ppo', 'deck_policy', 'play_burn_mage', 'ai_contract', 'evaluate_blood_dk_field')})
files.update({f'evidence/{name}':proof/name for name in (
    'midgame-result.json','rule-probe/result.txt')})
files['evidence/eye-replay-result.json'] = proof/'eye-replay-before.json'
files.update({'initial/a.pt':stage/'initial/a.pt','initial/b.pt':stage/'initial/b.pt',
              'initial/bc.pt':bc/'best.pt','run_5080.py':stage/'run_5080.py'})
def digest(path):
    return sha256(path.read_bytes()).hexdigest()

report = json.loads((proof/'midgame-result.json').read_text('utf-8-sig'))
if not report['pass_gate'] or digest(engine/'Bridge.dll') != report['bridge_sha256']:
    raise SystemExit('Midgame gate did not pass on this engine')
expected = {
    'Bridge.dll':'003a10fa60c68b4d293314ed494b10f8c5a1a668a5559fb8b5c9267fe0694ce7',
    'HsSim.dll':'795cf2e158f7d04b78fc3f5bba5f4adf2380fbbee5afcddf24703f2a384d866e',
    'SabberStoneCore.dll':'2584cf8a75df9d99c93850cb297d7e055b1a2ad9e3269dbf03590a5c6d4fefb9'}
if any(digest(engine/name) != value for name,value in expected.items()):
    raise SystemExit('Qualified engine files changed')
freeze = dict(files={key:digest(p) for key,p in files.items()}, ruleset=report['ruleset'],
              split_hash=digest(bc/'split-manifest.json'), eval_hashes=panel['opponent_sha256'])
(stage/'freeze.json').write_text(json.dumps(freeze,indent=2)+'\n',encoding='utf-8')
with ZipFile(stage/'dh-1130.zip','w',ZIP_DEFLATED,compresslevel=3) as archive:
    for key,path in files.items():
        archive.write(path,key)
    archive.write(stage/'freeze.json','freeze.json')
print('frozen archive',digest(stage/'dh-1130.zip'),len(files),'files')
