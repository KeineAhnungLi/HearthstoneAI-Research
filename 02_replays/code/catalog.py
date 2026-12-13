"""Read-only catalogue API; no session or rule-engine initialization required."""
import json,sqlite3
from contextlib import contextmanager
from standard_support import annotation,SUPPORTED,HEROES
from pathlib import Path
DB=Path(__file__).resolve().parents[2]/'01_engine/data/catalog.sqlite'
STATUS_IDS=None  # Optional backend-specific reasons; legacy service keeps its own policy.

@contextmanager
def connect():
 if not DB.is_file():raise RuntimeError('卡池尚未构建')
 db=sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)
 try:yield db
 finally:db.close()

def metadata():
 with connect() as db:m=json.loads(db.execute("SELECT value FROM metadata WHERE key='catalog'").fetchone()[0])
 m['supportedCardCount']=len(SUPPORTED);m['verifiedPlayableCount']=len(SUPPORTED)
 import os
 from card_rules.local import MIGRATED
 migrated=set(MIGRATED)&SUPPORTED if os.environ.get('HEARTHSTONE_RULE_CLASSES')=='1' else set()
 m['ruleClassCardCount']=len(migrated);m['migrationPlaytestPendingCount']=len(migrated)
 m['verifiedPlayableCount']-=len(migrated)
 m['engineCoverage']={'supported':len(SUPPORTED),'not_implemented':m['standardPoolCount']-len(SUPPORTED)}
 m['supportedHeroes']=list(HEROES)
 from standard_support import LIMITED
 m['limitedPoolCardCount']=len(LIMITED)
 m['mechanics']={'secrets':'supported_selected_cards','deathrattle':'supported_selected_cards','randomGeneration':'limited_standard_implemented_pool','chooseOne':'supported_selected_cards','discover':'limited_implemented_pool_except_tracking','combo':'supported_selected_cards','outcast':'supported_selected_cards','prepare':'supported_selected_cards','tradeable':'supported_selected_cards','kindred':'supported_selected_cards','assemble':'limited_executable_components'}
 m['mechanics'].update(resurrection='selected_cards_preserve_assemble_recipe',temporary='selected_cards_hand_expiry',castsWhenDrawn='selected_cards',rajh='limited_dedicated_pool',runes='deck_validation_and_generation_filter')
 m['mechanics']['darkGift']='official_ten_gifts_limited_standard_minion_pools'
 m['mechanics']['spellRepeats']='selected_cards_provisional_resolution_edges'
 m['mechanics']['secondHeroPower']='independent_usage_corpse_payment_regrant_unverified'
 m['mechanics']['colossal']='selected_cards_copy_resurrection_assemble_positions_unverified'
 m['mechanics']['handEntry']='actual_zone_entries_private_provenance_multi_source_order_unverified'
 m['mechanics']['historicalGeneration']='isolated_explicit_resources_limited_pools_rules_unverified'
 m['mechanics']['rewind']='whole_game_checkpoint_and_morchie_retained_outcomes_limited_pools_and_rule_edges'
 return m

def decorate(card):
 card['engine']=annotation(card['id'],card.get('engine'))
 from standard_rules import runes,RUNE_NAMES
 card['runes']=dict(zip(RUNE_NAMES,runes(card)))
 if card['id']=='CATA_206':card['text']=card['text'].replace('{0}','扰魔').replace('{1}','嘲讽')
 return card

def detail(identifier):
 if len(identifier)>100:raise ValueError('卡牌 ID 过长')
 with connect() as db:
  row=db.execute('SELECT data FROM cards WHERE id=? OR dbf_id=?',(identifier,int(identifier) if identifier.isdecimal() else -1)).fetchone()
 return decorate(json.loads(row[0])) if row else None

def query(params):
 allowed={'q','class','set','cost','type','rarity','format','includeBanned','collectible','limit','offset','engine'}
 if set(params)-allowed:raise ValueError('未知筛选参数：'+','.join(sorted(set(params)-allowed)))
 if any(len(v)!=1 for v in params.values()):raise ValueError('筛选参数不能重复')
 p={k:v[0] for k,v in params.items()}
 def integer(key,default,lo,hi):
  try:value=int(p.get(key,default))
  except ValueError:raise ValueError(key+' 必须为整数')
  if not lo<=value<=hi:raise ValueError(key+' 超出范围')
  return value
 limit=integer('limit',50,1,200);offset=integer('offset',0,0,100000)
 fmt=p.get('format','standard')
 if fmt not in ('standard','all'):raise ValueError('format 仅支持 standard 或 all')
 where=[];args=[]
 if fmt=='standard':
  where.append('standard_pool=1')
  if not integer('includeBanned',0,0,1):where.append('banned=0')
 else:integer('includeBanned',0,0,1)
 if 'collectible' in p:where.append('collectible=?');args.append(integer('collectible',1,0,1))
 for key,column in [('set','set_id'),('cost','cost')]:
  if key in p:where.append(column+'=?');args.append(integer(key,0,0,10000))
 for key in ['type','rarity']:
  if key in p:where.append(key+'=?');args.append(p[key].upper())
 if 'class' in p:
  where.append('id IN (SELECT card_id FROM card_classes WHERE class=?)');args.append(p['class'].upper())
 if 'engine' in p:
  if STATUS_IDS is not None:
   if p['engine'] not in STATUS_IDS:raise ValueError('未知支持状态筛选')
   ids=sorted(STATUS_IDS[p['engine']]);where.append('id IN ('+(','.join('?' for _ in ids) or 'NULL')+')');args.extend(ids)
  else:
   if p['engine'] not in ('supported','not_implemented'):raise ValueError('engine 仅支持 supported 或 not_implemented')
   where.append('id '+('IN' if p['engine']=='supported' else 'NOT IN')+' ('+','.join('?' for _ in SUPPORTED)+')');args.extend(sorted(SUPPORTED))
 if 'q' in p:
  if len(p['q'])>100:raise ValueError('搜索词最长 100 字符')
  where.append("search LIKE ? ESCAPE '\\'");args.append('%'+p['q'].casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
 clause=' WHERE '+' AND '.join(where) if where else ''
 with connect() as db:
  total=db.execute('SELECT count(*) FROM cards'+clause,args).fetchone()[0]
  rows=db.execute('SELECT data FROM cards'+clause+' ORDER BY cost,id LIMIT ? OFFSET ?',args+[limit,offset]).fetchall()
 return {'format':fmt,'total':total,'limit':limit,'offset':offset,'nextOffset':offset+limit if offset+limit<total else None,'cards':[decorate(json.loads(r[0])) for r in rows]}
