from search import *
for stem,num in [('64141891-0',64),('64131671-1',64),('64131571-0',80)]:
 g=match.load(WORK/('replay-'+stem+'.json'))
 x=next(z for z in g['observed'] if z['step']==num)
 print(stem,g['order']); print([(i,a) for i,a in enumerate(x['actions']) if a[2] in ('HERO_10','HERO_11')])
 print([(z['id'],z.get('cost'),z.get('text')) for z in x['entities'] if z['zone']=='hand'])
