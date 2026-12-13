"""Separate membership and executable coverage for original 'from the past'."""
import json,sqlite3
from contextlib import closing
from functools import lru_cache
from generation_pools import DB,races
from hearthstone.enums import Race,SpellSchool
from standard_rules import runes
from standard_history_manifest import WILD_SETS,INTERNAL,ALIASES,REUSED,NATIVE,POOL_SPECS,RULE_NOTE,PROJECT
from standard_history_manifest import RESOURCE_LIMITED,RESOURCE_RULES,DEPENDENCIES,EVOLVE_CARDS
NAMES={'past_nature','past_five','past_demon'}


@lru_cache(maxsize=2)
def records(version):
    with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        return [json.loads(r[0]) for r in db.execute('SELECT data FROM cards WHERE collectible=1')]


def candidates(pool,hero=None,source=None):
    if pool not in NAMES:raise ValueError('Unknown historical pool')
    result=[]
    for c in records(DB.stat().st_mtime_ns):
        t=c['tags']
        if c['setId'] not in WILD_SETS or c['id']==source:continue
        if t.get('TITAN') or t.get('OLD_GOD'):continue
        if sum(runes(c))>=3:continue
        if hero and not ({hero,'NEUTRAL'}&set(c['classes'])):continue
        if pool=='past_nature' and not (c['type']=='SPELL' and t.get('SPELL_SCHOOL')==int(SpellSchool.NATURE)):continue
        if pool=='past_five' and not (c['type']=='MINION' and c['cost']==5):continue
        if pool=='past_demon' and not (c['type']=='MINION' and {int(Race.DEMON),int(Race.ALL)}&races(c)):continue
        result.append(c)
    return sorted(result,key=lambda c:c['id'])


def playable_ids(pool,hero=None,source=None):
    return [c['id'] for c in candidates(pool,hero,source) if c['id'] in INTERNAL]


def report():
    import catalog
    result=[]
    for cid,entries in POOL_SPECS.items():
        for pool,hero,_ in entries:
            cs=candidates(pool,hero,cid)
            result.append({'cardId':cid,'name':catalog.detail(cid)['name'],'pool':pool,'hero':hero,
                'total':len(cs),'implemented':sum(c['id'] in INTERNAL for c in cs),'complete':False,
                'deckLegal':False,'mechanismOnly':True,'ruleLimitations':[RULE_NOTE],
                'limitedCandidates':[{'id':c['id'],'name':c['name']} for c in cs if c['id'] in RESOURCE_LIMITED],
                'members':[{'id':c['id'],'name':c['name'],'implemented':c['id'] in INTERNAL,
                    'mechanismOnly':True,'limitedPool':c['id'] in RESOURCE_LIMITED,'ruleLimitations':[RESOURCE_RULES[c['id']]] if c['id'] in RESOURCE_RULES else [],'implementation':'adapted_existing_project_script' if c['id'] in ALIASES else 'reused_fireplace' if c['id'] in REUSED else 'new_project_script' if c['id'] in PROJECT else 'engine_keyword' if c['id'] in NATIVE else 'not_implemented'} for c in cs],
                'missing':[{'id':c['id'],'name':c['name'],'reason':'历史资源效果尚未核实并接入'} for c in cs if c['id'] not in INTERNAL]})
    return result


def dependency_report():
    """Historical sources are not Standard cards; only their ordinary results are.

    Group shared pools so five evolve spells do not duplicate the same tier's
    missing list. Full membership, executable subset and downstream limits are
    deliberately separate.
    """
    import catalog
    from generation_pools import candidates as standard_candidates,OUTSIDE_SCOPE
    from standard_support import SUPPORTED,LIMITED,RULE_PENDING
    grouped={}
    specs={cid:list(entries) for cid,entries in DEPENDENCIES.items()}
    costs=sorted({c['cost'] for c in standard_candidates('minion',destination='board')}|set(range(11)))
    for cid in sorted(EVOLVE_CARDS):specs[cid]=[('cost_minion',None,n,'board') for n in costs]
    for cid,entries in specs.items():
        for key in entries:grouped.setdefault(key,[]).append(cid)
    rows=[]
    labels={'legendary':'传说随从','cost_minion':'随从','elemental':'元素','spell':'法术','naga':'纳迦',
        'cost_beast':'野兽','cost_dragon':'龙','cost_elemental':'元素','cost_murloc':'鱼人','nature':'自然法术'}
    for (pool,hero,cost,destination),sources in grouped.items():
        cs=standard_candidates(pool,hero,cost=cost,destination=destination)
        missing=[{'id':c['id'],'name':c['name'],'reason':OUTSIDE_SCOPE.get(c['id'],'标准候选效果尚未接入')} for c in cs if c['id'] not in SUPPORTED]
        limited=[{'id':c['id'],'name':c['name']} for c in cs if c['id'] in LIMITED]
        rules=[{'id':c['id'],'name':c['name'],'reason':RULE_PENDING[c['id']]} for c in cs if c['id'] in RULE_PENDING]
        rows.append({'pool':pool,'poolLabel':labels[pool],'hero':hero,'cost':cost,'destination':destination,
          'sources':[{'id':cid,'name':catalog.detail(cid)['name']} for cid in sorted(sources)],
          'total':len(cs),'implemented':len(cs)-len(missing),'missing':missing,
          'limitedCandidates':limited,'rulePendingCandidates':rules,'complete':not(missing or limited or rules),
          'format':'standard','historicalSource':True})
    return rows
