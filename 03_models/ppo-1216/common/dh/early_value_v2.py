"""Actor-relative end-of-turn heuristic. Scores are not win probabilities.

Only call with tempo_search.public(... )['context'] *before* passing. Numerical
weights are design choices for a tempo deck, not fitted to test games. Terminal
outcomes and exact tactics belong to search. Never sample the real opponent.
"""
from math import comb

_SEEDS = {  # printed stats, turns before awakening, extra value at awakening
    'EDR_840t': (4, 4, 2, 1.50),  # three temporary attack
    'EDR_840t1': (3, 3, 1, .25),
    'EDR_840t2': (5, 5, 3, 1.25),
}
_PING = {'HERO_10bp': 1, 'HERO_11bp': 1, 'HERO_08bp': 1, 'HERO_05bp': 2,
         'HERO_06bp': 1, 'CATA_190p': 5}


def _body(attack, health):
    return 1.55 * attack + .85 * health + .55


def _asleep(card_id, attack, health):
    # Exact counters are not guaranteed in the public view. Use a conservative
    # printed delay even on older bodies instead of inferring a wake-up timer.
    a, h, turns, extra = _SEEDS.get(card_id, (attack, health, 2, 0))
    return .69 ** turns * (_body(a, h) + extra)


def expected_seed_value():
    """For an *unresolved* random Dreadseed only. Do not add again after summon."""
    return sum(_asleep(cid, 0, 0) for cid in _SEEDS) / len(_SEEDS)


def _keyword(m):
    a = m['atk']
    return (m.get('taunt', False) * .65 + m.get('shield', False) * (1.4 + .45 * a)
            + m.get('lifesteal', False) * .40 * min(a, 5)
            + m.get('reborn', False) * (.65 + .80 * a)
            + m.get('poisonous', False) * 1.1 + m.get('windfury', False) * .8 * a)


def _trade_loss(friends, enemies):
    """Discount the single best clean trade available to the opponent.

    Use only the surviving defender's *incremental* loss in attacker value.
    Avoid counting several incompatible uses of the same attacker. This is
    deliberately a small discount: holding a second body still has value.
    """
    targets = [m for m in friends if m.get('taunt')] or friends
    loss = 0.
    for a in enemies:
        if a.get('frozen') or a['atk'] <= 0:
            continue
        for v in targets:
            if v.get('shield') or v.get('reborn') or v.get('stealth'):
                continue
            if a['atk'] < v['health'] and not a.get('poisonous'):
                continue
            if a.get('shield'):
                price = (1.4 + .45 * a['atk']) if v['atk'] else 0
            elif a['health'] <= v['atk'] or (v['atk'] and v.get('poisonous')):
                continue
            else:
                price = .85 * v['atk']
            loss = max(loss, _body(v['atk'], v['health']) - price)
    return .32 * loss


def _sigil(enemies):
    # Proxy before the opponent responds. Fixed target count, independent pings,
    # credit body damage only up to remaining health. Not a lethal certificate.
    p = 1 / (1 + len(enemies))
    weights = [comb(6, k) * p ** k * (1 - p) ** (6 - k) for k in range(7)]
    total = 6 * p * .52
    for m in enemies:
        h = m['health'] + int(bool(m.get('shield')))
        drop = (1.55 * m['atk'] + .55) * (.4 if m.get('reborn') else 1.)
        total += sum(w * (.85 * min(k, h) + (drop if k >= h else 0))
                     for k, w in enumerate(weights))
    return .77 * total


def early_value(ctx, root_ctx=None):
    """Return (score, additive public features) for the current player's turn.

    A root is optional. Passing a different turn or player's view is invalid.
    Values should only be compared between endings of the same decision.
    """
    if ctx.get('activeSide', 'self') != 'self' or (root_ctx is not None and
            (root_ctx['turn'] != ctx['turn'] or root_ctx.get('activeSide', 'self') != 'self')):
        raise ValueError('early_value needs an actor-relative same-turn view')
    cards = {m['ref']: m for m in ctx['entities']}
    players = {p['side']: p for p in ctx['players']}
    us, them = players['self'], players['opponent']
    def units(player):
        return [cards[ref] for ref in player['field'] if cards[ref]['type'] == 'MINION']
    ours, theirs = units(us), units(them)
    live, opposing = [[m for m in side if not m.get('dormant') and m['health'] > 0]
                      for side in (ours, theirs)]
    def hp(player):
        hero = cards[player['hero']]
        return hero['health'] + (hero.get('armor') or 0)
    my_hp, enemy_hp = hp(us), hp(them)
    def next_mana(player):
        return max(0, min(10, player.get('maxMana', 0) + 1) - (player.get('overloadPending') or 0))
    future, enemy_mana = next_mana(us), next_mana(them)
    terms = {}
    for key, sign, side, ready in [('self', 1, ours, live), ('opp', -1, theirs, opposing)]:
        terms[key + '_board'] = sign * sum(_body(m['atk'], m['health']) for m in ready)
        terms[key + '_keywords'] = sign * sum(_keyword(m) for m in ready)
        terms[key + '_delayed'] = sign * sum(_asleep(m['id'], m['atk'], m['health'])
                                             for m in side if m.get('dormant'))
    terms['free_trade'] = -_trade_loss(live, opposing)
    terms['health'] = .16 * (my_hp - 30)
    terms['pressure'] = .52 * (30 - enemy_hp)
    back = sum(m['atk'] for m in opposing if m.get('lifesteal') and not m.get('frozen'))
    eh = cards[them['hero']]
    terms['lifesteal_recovery'] = -.37 * min(back, max(0, (eh.get('maxHealth') or 30) - eh['health']))

    # Soft exposure score, not a proof. Count visible damage next turn, never
    # invent an opponent hand, and avoid double counting a full weapon + hero.
    weap = cards.get(them.get('weapon'), {})
    power = cards.get(them.get('power'), {})
    damage = sum(m['atk'] * (2 if m.get('windfury') else 1)
                 for m in opposing if not m.get('frozen'))
    if not eh.get('frozen'):
        damage += weap.get('atk') or 0
    if (power.get('cost') or 0) <= enemy_mana:
        damage += _PING.get(power.get('id'), 0)
    walls = sum(m['health'] for m in live if m.get('taunt'))
    margin = my_hp - max(0, damage - walls)
    terms['risk'] = -4.0 * max(0, 5 - my_hp) - 2.0 * max(0, 4 - margin)

    hand = [cards[r] for r in us.get('hand', []) if r in cards]
    terms['hand'] = 1.0 * us['handCount'] + .75 * sum(c['id'] == 'GAME_005' for c in hand)
    terms['curve'] = .38 if any(c.get('cost') == future and future > 0 for c in hand) else 0.
    # Small tie-break only. Do not reward a wasted hero power or an unused Coin.
    unused = max(0, us['mana'] - (1 if us['mana'] else 0))
    terms['unused'] = -.08 * unused
    history = ctx.get('history', [])
    played = [x.get('card') for x in history
              if x.get('kind') == 'play' and x.get('turn') == ctx['turn'] and x.get('side') == 'self']
    terms['sigil'] = (played.count('FIR_902') * _sigil(opposing)
                      + min(played.count('CATA_528'), max(0, 7 - len(us['field'])))
                      * .69 * (_body(3, 3) + .65))
    # The coin is a conditional possibility only when we went first. Do not
    # infer hand contents from private order or give credit after it was played.
    likely_coin = ctx['turn'] % 2 == 1 and not any(
        x.get('side') == 'opponent' and x.get('kind') == 'play' and x.get('card') == 'GAME_005'
        for x in history)
    locked = played.count('CORE_SCH_713') + played.count('SCH_713')
    terms['spell_tax'] = (min(locked, 2) * (.24 if enemy_mana < 4 else .55)
                          + (.8 if locked and likely_coin and enemy_mana in (2, 3) else 0.)) if them['handCount'] else 0.
    terms = {k: round(float(x), 5) for k, x in terms.items()}
    return sum(terms.values()), terms
