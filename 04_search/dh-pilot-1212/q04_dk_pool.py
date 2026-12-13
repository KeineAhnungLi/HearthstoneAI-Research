"""Q04-A DK hand prior from fixed deck metadata and visible snapshot only.
No saved game, match trace, actual opponent hand, deck order, or future RNG is read.
Run: python -B q04_dk_pool.py
"""
from collections import Counter
from pathlib import Path
from math import comb
import json, pickletools, xml.etree.ElementTree as ET, zipfile
here = Path(__file__).resolve().parent
r302 = here.parent / 'repair-1212/r302'
source = r302 / '.research/SoloStone/engine/SabberStoneCore'
public = json.loads((here / 'diagnostics/Q04_A_step98_visible.json').read_text(encoding='utf-8-sig'))
assert public['step']==98 and public['turn']==20
dk = next(x for x in public['players'] if x['side']=='opponent')
assert (dk['deck'],dk['handCount'])==(14,3)
# Read the official benchmark policy archive's public deck table without unpickling model code.
model = Path.home()/'Documents/ChatGPT/games/hearthstone/solostone/local/blood-dk-dev-1124/neural/random/1125/deathknight-55d4ff1e9e4f/best.pt'
with zipfile.ZipFile(model) as z:
    ops = list(pickletools.genops(z.read(next(x for x in z.namelist() if x.endswith('/data.pkl')))))
start = next(i for i,(_,v,_) in enumerate(ops) if v=='55d4ff1e9e4f')
assert ops[start+2][1]=='cards'
full=[]; lookup={}
for i in range(start,len(ops)):
    if ops[i][0].name=='APPENDS': break
    if ops[i][0].name=='BININT1':
        shift=4 if not full else 3
        id=ops[i-shift][1]
        name=ops[i+shift-1][1]
        assert isinstance(id,str) and isinstance(name,str) and ops[i][1] in (1,2)
        full.extend([id]*ops[i][1])
        lookup[name]=id
assert len(full)==30 and len(lookup)==len(set(full))
seen=[(t,name,lookup.get(name)) for t,side,name in public['plays'] if side=='opponent']
assert len(seen)==18
left=Counter(full)
for t,name,id in seen:
    if id: left[id]-=1
assert all(v>=0 for v in left.values())
native=sorted(left.elements())
assert len(native)==15 and len(set(native))==15
# EngineProtocol.WebPools selects a different meta than the XML default.
bridge=(r302/'hearthstone/solostone/Bridge/EngineProtocol.cs').read_text(encoding='utf-8-sig')
assert 'LoadMeta("black-empire").BuildManifest(new[]{"TIME_052"})' in bridge
root=ET.parse(source/'resources/Data/OfflinePoolCatalog.xml')
meta=root.find("./Metas/Meta[@id='black-empire']")
sets={s.get('name') for s in meta.findall('Set')}
extras={s.get('cardId') for s in meta.findall('ExtraCard')}
weapons=[]; runes={r:[] for r in ('blood','frost','unholy')}; candidate_stats={}
for card in sorted(root.findall('./Members/Card'),key=lambda c:int(c.get('dbfId'))):
    id=card.get('cardId')
    if (card.get('set') not in sets and id not in extras) or id=='TIME_052':continue
    tags={int(t.get('id')):int(t.get('value')) for t in card.findall('Tag')}
    if tags.get(4754,0)>0 or tags.get(2247,0)>0 and tags.get(4538,0)>0:continue
    if card.get('type')=='WEAPON':
        weapons.append(id)
        candidate_stats[id]=[int(card.get('cost')),int(card.get('attack'))]
    if id!='BE_298' and 'DEATHKNIGHT' in [v.get('name') for v in card.findall('Class')]:
        costs=[tags.get(i,0) for i in (2196,2197,2198)]
        if 0<sum(costs)<=2:
            for r,v in zip(runes,costs):
                if v:runes[r].append(id)
assert 'TLC_EVENT_402' in weapons
echo=sorted(set(runes['blood'])&{id for t,name,id in seen if t>9})
assert echo==sorted(['CATA_156','CATA_780','EDR_814','EDR_810'])
# Only 4 native-matching post-discover plays could have come from Scion.
# A collision means 1 extra native in hand, not 1 extra created card.
scenarios=[]
for used_weapon in [False,True]:
    for used_rune in [None,*echo]:
        prior=native+(['TLC_EVENT_402'] if used_weapon else [])+([used_rune] if used_rune else [])
        n=len(prior)
        k=n-12 # 14 in deck -> baron + regular turn draw
        def chance(set_):
            q=sum(id in set_ for id in prior)
            return 1-comb(n-q,k)/comb(n,k)
        scenarios.append(dict(weapon_played=used_weapon,rune_played=used_rune,unseen=prior,
             original_before_baron=k-2,original_after_draw=k,created_after_draw=5-k,
             p_native_4aoe=chance({'BE_283','CATA_156'}),
             p_native_4aoe_including_deathwing=chance({'BE_283','CATA_156','CATA_190h'}),
             p_native_deathwing_or_breath=chance({'CATA_190h','EDR_814'})))
report=dict(snapshot=public['root_key'],deck_hash='55d4ff1e9e4f',fixed_deck=full,
            matching_plays=[id for t,name,id in seen if id],
            off_list=[(t,name) for t,name,id in seen if not id],native_remaining=native,
            matching_names={id:name for name,id in lookup.items()},weapons=weapons,runes=runes,
            weapon_cost_attack_catalog=candidate_stats,
            rune_collision_options=echo,scenarios=scenarios,
            metadata=dict(meta='black-empire',excluded=['TIME_052'],source='r302',
                assumption='All matched plays assumed native unless specified. Two generated cards are consistent with Scion and Confection. Each case uses a separate uniform native urn; these are sensitivity scenarios, not inferred posterior weights.',
                procedure='Draw original_before_baron without replacement, then add one from Baron and one for turn. If weapon remains, sample a random weapon. If rune remains, sample one per color in order blood/frost/unholy, excluding IDs already offered, then apply a disclosed pick prior. Do not put generated cards in the deck.',
                caveat='No policy inference for mulligan, earlier play, held discoveries, targeted draw or prior weapon non-use. Different initial hand vs later draws can change BE_781. Outcome conditional on survival = sum(survive AND next-turn lethal) / sum(survive).'))
path=here/'diagnostics/Q04_response/dk_pool.json'
path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(len(weapons),{r:len(ids) for r,ids in runes.items()},len(set().union(*runes.values())),native)
print(scenarios[0]); print(report['matching_names'])