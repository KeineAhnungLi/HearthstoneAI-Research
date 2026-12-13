"""Experimental earliest safe Willow deployment for the frozen Druid vs DH planner."""
import improved as policy
import strategy

WILLOW = 'CATA_139'
SEAL = 'BE_EVENT_106'
LEGS = {'CATA_139t','CATA_139t2','CATA_139t3','CATA_139t4'}


def earlier_willow(view, selected_index, preview):
    """Return a strict-previewed Willow action when Seal can wait one turn."""
    ctx = view['context']
    if ctx['phase'] != 'action' or ctx['activeSide'] != 'self' or ctx['turn'] not in (8, 10, 12):
        return None

    entities, me, enemy, _, threats = policy.panel(view)
    chosen = view['legal_actions'][selected_index]
    if chosen['kind'] != 'play' or policy.who(entities, chosen) != SEAL:
        return None
    if enemy.get('secretCount') or len(me['field']) > 2:
        return None
    hero = entities[enemy['hero']]
    if hero['id'] != 'HERO_10':
        return None
    if any(a['kind'] == 'attack' and a.get('target') == enemy['hero']
           for a in view['legal_actions']):
        return None

    board_attack = sum(c['atk'] * (1 + bool(c.get('windfury'))) for c in threats if not c.get('frozen'))
    weapon_attack = entities.get(enemy.get('weapon'), {}).get('atk') or 0
    hero_attack = max(hero.get('atk') or 0, weapon_attack) + 1
    if hero.get('frozen'):
        hero_attack = 0
    life = policy.life(entities[me['hero']])
    if board_attack > 4 or life - board_attack - hero_attack < 3:
        return None
    if (entities[chosen['source']].get('cost') or 0) > me['maxMana'] + 1:
        return None

    idx = next((i for i, action in enumerate(view['legal_actions'])
                if view['legal_mask'][i] and action['kind'] == 'play' and policy.who(entities, action) == WILLOW), None)
    if idx is None:
        return None
    status, child = preview((idx,))
    if status != 'progress' or child is None or child['context']['phase'] != 'action':
        return None
    next_entities, new_me, _, _, _ = policy.panel(child)
    next_board = {next_entities[x]['id'] for x in new_me['field']}
    if WILLOW not in next_board or not LEGS.issubset(next_board):
        return None
    return idx


class Planner(strategy.Planner):
    """Drop-in experimental planner for paired evaluation only."""

    def decide(self, view, pick, runner, preview, step):
        in_pending_line = bool(self.pending)
        idx = super().decide(view, pick, runner, preview, step)
        if self.which != 'search' or in_pending_line:
            return idx
        alternate = earlier_willow(view, idx, preview)
        if alternate is None:
            return idx
        self.pending = []
        self.count['willow_retimed'] += 1
        self.entries.append(dict(step=step, reason='柳牙提前一轮',
                                 original=policy.describe(view, idx), chosen=policy.describe(view, alternate),
                                 route=[policy.describe(view, alternate)]))
        return alternate
