"""Inspect the concrete type assumptions on the real double-Vyranoth replay."""
import json
from collections import Counter
from pathlib import Path
import sys
from collect_worker_evidence import STAGE, write


def read(path):
    return json.loads(path.read_bytes())


def main():
    runtime=STAGE/'releases/r080-embedded-starting-deck'
    sys.path.insert(0,str(runtime/'hearthstone/solostone'))
    import recompile_3702 as replay
    base=(STAGE/'fixes').resolve(strict=True)/'embedded-starting-deck'
    row,=read(base/'focus.json')
    defn=replay.SupportDirectory().cards
    original=replay.Bridge.send
    frames=[]
    def watch(bridge,cmd):
        if cmd.get('command')=='ai_restore' and cmd['checkpoint']['eventIndex']==2252:
            cp=cmd['checkpoint']
            owner=2
            roster=Counter(next(s['cards'] for s in cp['startingDeckEvidence'] if s['player']==owner and s['complete']))
            slots=[dict(entity=e['entity'],zone=e['tags'].get('49'),original=e.get('initialDeckOwner')==owner,
                        visible=e.get('cardId'),imputed=e.get('imputedCardId')) for e in cp['entities']
                   if e['tags'].get('50')==owner and (e.get('initialDeckOwner')==owner or e['tags'].get('49')==2)]
            physical=[s for s in slots if s['original']]
            named=Counter(s['visible'] or s['imputed'] for s in physical if (s['visible'] or s['imputed']) not in ('CS2_182','',None))
            frames.append(dict(checkpoint=2252,printed_roster=roster,physical=slots,
                               unknown=[s for s in physical if not s['visible'] and s['imputed'] in ('CS2_182','',None)],
                               remainder=dict(roster-named),mismatch=dict(named-roster),
                               remaining_types=Counter({t:sum(n for c,n in (roster-named).items() if defn.get(c,{}).get('type')==t)
                                     for t in ('MINION','SPELL','WEAPON','LOCATION','HERO')})))
        return original(bridge,cmd)
    replay.Bridge.send=watch
    try:
        replay.process((row['replay_id'],str(base),str(runtime/'bridge/Bridge.dll'),True,False,0,row['artifact_path']))
    finally:
        replay.Bridge.send=original
        if replay.WORKER.get('bridge'):replay.WORKER['bridge'].close()
    if not frames:raise ValueError('No verified checkpoint matching the target')
    write(base/'type-assumptions.json',frames)
    print([(f['mismatch'],f['remaining_types'],[(s['entity'],s['zone']) for s in f['unknown']]) for f in frames])


if __name__=='__main__':main()
