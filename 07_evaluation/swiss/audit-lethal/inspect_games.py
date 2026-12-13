from replay import *
import sqlite3
with sqlite3.connect((match.BUILD/'data/catalog.sqlite').as_uri()+'?mode=ro',uri=True) as db:
 names={o['id']:o['name'] for b, in db.execute('select data from cards') for o in [json.loads(b)]}
def labelrow(x):
 return [x[0], x[1],x[3][1],names.get(x[3][2],x[3][2]),names.get(x[3][3],x[3][3]),x[6:10]]
def pcard(c):return [names.get(c['id'],c['id']),c.get('cost'),c.get('atk'),c.get('health')]
def inspect(stem):
 g=match.load(WORK/('replay-'+stem+'.json'))
 raw=match.load(g['path'])
 print(g['order'],g['mage'],raw['seed'])
 for y in g['observed']:
  x=y['row']
  if x[7]<=12 or x[8] and x[3][1]=='end_turn':
   print(y['step'],labelrow(x),[pcard(z) for z in y['entities'] if z['zone']=='hand'], [pcard(z) for z in y['entities'] if z['owner']=='opponent' and z['zone']=='field'])
 for n,r in enumerate(raw['trace']):
  if n>=len(raw['trace'])-25:print(n,labelrow(r))
for s in sys.argv[1:]:inspect(s)
