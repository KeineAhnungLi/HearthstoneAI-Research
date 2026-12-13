"""Conservative same-turn defense search for the frozen Druid vs DH experiment."""
from dataclasses import dataclass
import improved as policy

DEFENSE_CARDS = {'BE_EVENT_106','BE_014','BE_204','CORE_UNG_205','TIME_702','END_007'}
DEFENSE_SKILLS = {'BE_013t3','BE_013t4','BE_013t6'}
IGNORE_TAUNT = {'CORE_BT_187','BT_187'}
CHOOSES_ABILITY = {'BE_EVENT_106','BE_014','BE_204'}


@dataclass(frozen=True)
class Route:
    actions: tuple
    labels: tuple
    original_actions: tuple
    original_labels: tuple
    original_margin: int
    alternate_margin: int
    nodes: int


def ready_attack(card):
    if card.get('frozen') or card.get('dormant'):
        return 0
    return (card.get('atk') or 0) * (1 + bool(card.get('windfury')))


def position(view):
    """Estimate the maximum current-board face damage before any unknown card."""
    entities, me, enemy, own_board, enemy_board = policy.panel(view)
    enemy_hero = entities[enemy['hero']]
    total_minion_atk = sum(ready_attack(c) for c in enemy_board)
    hero_atk = 0
    if not enemy_hero.get('frozen'):
        weapon = entities.get(enemy.get('weapon'), {})
        # DH can add one attack with the normal hero power next turn.
        hero_atk = 1 + max(weapon.get('atk') or 0, enemy_hero.get('atk') or 0)
        hero_atk *= 1 + bool(weapon.get('windfury') or enemy_hero.get('windfury'))
    ignores_taunt = any(c['id'] in IGNORE_TAUNT and not c.get('silenced') for c in enemy_board)
    taunt_hp = 0 if ignores_taunt else sum(c['health'] + int(bool(c.get('shield')))
                                          for c in own_board if c.get('taunt'))
    predicted = max(0,total_minion_atk+hero_atk-taunt_hp)
    life = policy.life(entities[me['hero']])
    return total_minion_atk, life-predicted, life, predicted


def defensive_actions(view):
    entities, me, enemy, own_board, enemy_board = policy.panel(view)
    chosen = []
    seen = set()
    for idx,a in enumerate(view['legal_actions']):
        if not view['legal_mask'][idx]:
            continue
        kind = a['kind']
        card = entities.get(a.get('source'), {})
        target = entities.get(a.get('target'), {})
        cid = card.get('id')
        offered = [entities.get(ref, {}) for ref in a.get('selected', [])]
        strength = (target.get('atk') or 0)
        if kind == 'attack' and target.get('zone') == 'field' and target.get('owner') == 'opponent':
            kills = (card.get('atk') or 0) >= (target.get('health') or 0) and not target.get('shield')
            merit = 6 + strength*int(kills)
        elif kind == 'hero_power':
            merit = 6
        elif kind == 'activate' and cid == 'FIR_907':
            merit = 7
        elif kind == 'play' and cid in DEFENSE_CARDS:
            merit = 9 + min(7,strength)
            if cid == 'CORE_UNG_205' and (not strength or target.get('frozen') or target.get('owner') != 'opponent'):
                continue
        elif kind == 'play' and cid in policy.RESOURCE and card.get('cost') == 0:
            merit = 4
        elif kind == 'choose' and len(offered)==1:
            option=offered[0]
            if option.get('id') in DEFENSE_SKILLS:
                merit = 12
            elif option.get('zone') == 'field' and option.get('owner') == 'opponent':
                merit = 11 + min(7,option.get('atk') or 0)
            else:
                continue
        else:
            continue
        # Only equivalent play placements collapse. Attacking bodies remain distinct.
        key=(kind, a.get('source'), a.get('target'), a.get('branch'), tuple(a.get('selected', [])))
        if key not in seen:
            seen.add(key)
            chosen.append((merit,idx))
    return [i for _,i in sorted(chosen,key=lambda x:(-x[0],x[1]))]


def existing_lethal(view):
    entities, _, enemy, _, _ = policy.panel(view)
    sources = {a['source'] for i,a in enumerate(view['legal_actions']) if view['legal_mask'][i]
               and a['kind']=='attack' and a.get('target') == enemy['hero']}
    return sum((entities[r].get('atk') or 0) for r in sources) >= policy.life(entities[enemy['hero']])


def choose(view, original, preview, node_limit=36):
    """Return a validated route with a clear modeled survival gain, or None."""
    try:
        return search(view,original,preview,node_limit)
    except (KeyError, TypeError, ValueError, IndexError):
        # Incomplete projections or an unsupported engine response keep the original decision.
        return None


def search(view,original,preview,node_limit):
    ctx = view['context']
    if ctx['phase'] not in ('action','choice') or ctx['activeSide']!='self' or not 4 <= ctx['turn'] <= 14:
        return None
    entities, me, enemy, _, _ = policy.panel(view)
    if enemy.get('secretCount') or entities[enemy['hero']]['id']!='HERO_10' or existing_lethal(view):
        return None
    attack, current_margin, _, _ = position(view)
    if attack < 5 or current_margin > 3 or not view['legal_mask'][original]:
        return None
    initial = view['legal_actions'][original]
    if initial['kind']=='choose' and not any(
        set(policy.selected(entities,a)) & DEFENSE_SKILLS for a in view['legal_actions'] if a['kind']=='choose'
    ):
        return None
    starting = [original] + [i for i in defensive_actions(view) if i != original][:7]
    if len(starting)<2:
        return None

    trials=0
    best={}
    def explore(parent,path,steps,labels,idx,granted):
        nonlocal trials
        if trials>=node_limit:
            return None
        a=parent['legal_actions'][idx]
        sent=path+(idx,)
        step=(policy.sig(parent),a['key'])
        label=policy.describe(parent,idx)
        if a['kind']=='end_turn':
            child=parent
        else:
            trials+=1
            status,child=preview(sent)
            if status!='progress' or child is None or child['context']['turn']!=ctx['turn'] or child['context']['phase'] not in ('action','choice'):
                return None
        cid = policy.who(policy.ent(parent), a)
        if a['kind']=='play' and cid in CHOOSES_ABILITY:
            # The strict mirror hides C'Thun in the draw pile. It can drop Seal's
            # visible continuation, producing a falsely bad comparison.
            if child['context']['phase'] != 'choice':
                return None
            offers = set().union(*(policy.selected(policy.ent(child), move)
                                   for move in child['legal_actions'] if move['kind']=='choose'))
            if not DEFENSE_SKILLS.intersection(offers):
                return None
        new_grant=granted
        if a['kind']=='play' and policy.who(policy.ent(parent),a) in policy.RESOURCE:
            gain=policy.mana(child)-policy.mana(parent)
            if gain<=0 or policy.protect(parent,idx,child):
                return None
            new_grant += gain
        node=(child,sent,steps+(step,),labels+(label,),new_grant)
        end=policy.ends(child)
        if end is not None and (not new_grant or policy.mana(child)==0):
            _,margin,hp,_=position(child)
            quality=(margin,hp,policy.value(child),-len(sent))
            route_steps=node[2] if a['kind']=='end_turn' else node[2]+((policy.sig(child),child['legal_actions'][end]['key']),)
            route_labels=node[3] if a['kind']=='end_turn' else node[3]+(policy.describe(child,end),)
            previous=best.get(sent[0])
            if previous is None or quality>previous[0]:
                best[sent[0]]=(quality,route_steps,route_labels)
        return node if a['kind']!='end_turn' else None

    frontier=[node for i in starting if (node:=explore(view,(),(),(),i,0))]
    if initial['kind']!='end_turn' and (not frontier or not any(node[1][0]==original for node in frontier)):
        return None
    for _ in range(4):
        if trials>=node_limit or not frontier:
            break
        def promising(node):
            child,path,*_=node
            _,margin,hp,_=position(child)
            return 1.5*margin + .3*hp + .6*policy.mana(child) + (6 if child['context']['phase']=='choice' else 0)
        baseline=[n for n in frontier if n[1][0]==original]
        others=sorted((n for n in frontier if n[1][0]!=original),key=promising,reverse=True)
        head=sorted(baseline,key=promising,reverse=True)[:1]
        accepted={n[1][0] for n in head}
        for node in others:
            if node[1][0] not in accepted:
                head.append(node)
                accepted.add(node[1][0])
            if len(head)==4:
                break
        frontier=[]
        for child,path,steps,labels,granted in head:
            count=3 if child['context']['phase']=='choice' else 2
            for i in defensive_actions(child)[:count]:
                node=explore(child,path,steps,labels,i,granted)
                if node:
                    frontier.append(node)

    baseline=best.get(original)
    alternatives=[v for i,v in best.items() if i!=original]
    if baseline is None or not alternatives:
        return None
    candidate=max(alternatives,key=lambda x:x[0])
    old_margin, new_margin=baseline[0][0],candidate[0][0]
    if old_margin>0 or new_margin<2 or new_margin-old_margin<4:
        return None
    return Route(candidate[1],candidate[2],baseline[1],baseline[2],old_margin,new_margin,trials)

