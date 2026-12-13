from replay import *
for f in WORK.glob('replay-*.json'):
 g=match.load(f)
 for x in g['observed']:
  if x['row'][7]>8 or x['row'][3][1]!='end_turn':continue
  e={z['ref']:z for z in x['entities']}
  acts=[a for a in x['actions'] if a[2]==e[x['q']['hero']]['id']]
  print(f.stem,g['rival'],x['step'],x['row'][:9],[(e[k]['id'],e[k].get('cost')) for k in x['p']['hand']],acts)
