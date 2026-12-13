from replay import *
g=match.load(WORK/'replay-64131571-0.json')
for x in g['observed']:
 if x['step'] in (81,):
  for e in x['entities']:
   print(e)
  for i,a in enumerate(x['actions']):
   print(i,a)
