"""Bounded, public, pre-handoff features for same-root DH route comparisons.

The order and scales are fixed before sampling. No feature is fitted to a
replay, a seed, a player's identity, or the outcome of an opponent's turn.
Caller supplies the *unmodified* manual score and its component dictionary.
"""
from math import isfinite
from closing_value import exposure
from early_value_v2 import _asleep, _keyword, _trade_loss


def _life(c):
    return c['health'] + (c.get('armor') or 0)


def _attack(board):
    return sum(c['atk'] * (2 if c.get('windfury') else 1)
               for c in board if not c.get('frozen'))


def _reach(hand, weapon, mana):
    # Mana-constrained reserve of aimed spells. Give no credit for a future
    # Outcast edge, random discoveries, or the unknown identity of a draw.
    dp = [0] * (mana + 1)
    for cid, price in hand:
        options = []
        if cid in ('TLC_630t', 'EDR_814', 'JAIL_892'):
            options = [(price, 2)]
        elif cid == 'TLC_902':
            options = [(price + 1, 2), (price + 2, 4)]
        if options:
            prev = dp.copy()
            for cost, hit in options:
                for k in range(cost, mana + 1):
                    dp[k] = max(dp[k], prev[k - cost] + hit)
    swing = weapon.get('atk', 0) if weapon and weapon.get('durability') else 0
    # A Lash charge also provides a choice of effects. Credit optionality
    # modestly, without assuming six face damage or scoring two weapons.
    lash = 2 if swing and weapon['id'] == 'BE_771' else 0
    reserve = dp[mana] + swing + lash
    for cid, price in hand:
        if cid == 'BE_771' and price <= mana:
            reserve = max(reserve, dp[mana - price] + 3)
    return reserve


def features(root_ctx, end_ctx, terms, score, fatigue) -> dict[str, float]:
    """Score the acting side before passing. Never supply a post-draw view.

    Features are in roughly card-sized units. Exposure and pressure are
    estimates and must never be used to certify survival or lethal.
    """
    for ctx in (root_ctx, end_ctx):
        if ctx['turn'] != root_ctx['turn'] or ctx['activeSide'] != 'self':
            raise ValueError('requires two same-turn actor-relative contexts')
    if end_ctx['phase'] != 'action' or end_ctx.get('offers'):
        raise ValueError('finish pending choices before scoring')
    before = {x['ref']: x for x in root_ctx['entities']}
    players0 = {x['side']: x for x in root_ctx['players']}
    cards = {x['ref']: x for x in end_ctx['entities']}
    p = {x['side']: x for x in end_ctx['players']}
    us, them = p['self'], p['opponent']

    def health_delta(side):
        return (_life(cards[p[side]['hero']]) -
                _life(before[players0[side]['hero']]))

    def units(side):
        return [cards[r] for r in side['field'] if cards[r]['type'] == 'MINION']

    mine, other = units(us), units(them)
    friends, foes = [[c for c in side if c['health'] > 0 and not c.get('dormant')]
                     for side in (mine, other)]
    delayed = sum(sign * _asleep(c['id'], c['atk'], c['health'])
                  for sign, side in ((1, mine), (-1, other))
                  for c in side if c.get('dormant'))
    plays = [ev.get('card') for ev in end_ctx.get('history', ())
             if ev.get('turn') == end_ctx['turn'] and ev.get('side') == 'self'
             and ev.get('kind') == 'play']
    delayed += 5 * min(plays.count('CATA_528'), max(0, 7 - len(us['field'])))
    delayed += 3 * plays.count('FIR_902')
    hand = [(cards[r]['id'], max(0, int(cards[r]['cost']))) for r in us['hand']]
    # The only card in the deck is known if we just put it there.
    if us['deck'] == 1 and terms.get('washed'):
        hand.append(tuple(terms['washed']))
    coin = sum(cid == 'GAME_005' for cid, _ in hand)
    mana = max(0, min(10, us['maxMana'] + 1) - (us.get('overloadPending') or 0))
    reserve = _reach(hand, cards.get(us.get('weapon')), mana + coin)
    margin = terms.get('survival_margin')
    if margin is None:
        margin = exposure(end_ctx)[0] - (fatigue if us['deck'] == 0 else 0)
    # Early 'pressure' is an HP term; only the closing score has scenarios.
    response = terms['pressure'] if 'survival_margin' in terms else 0.
    vector = {
        'manual': round(float(score), 2) / 10,
        'face_damage': -health_delta('opponent') / 4,
        'life_change': health_delta('self') / 4,
        'our_attack': _attack(friends) / 4,
        'their_attack': _attack(foes) / 4,
        'durability_edge': (sum(c['health'] for c in friends)
                            - sum(c['health'] for c in foes)) / 4,
        'keyword_edge': (sum(map(_keyword, friends)) - sum(map(_keyword, foes))) / 3,
        'free_trade_risk': _trade_loss(friends, foes) / 2,
        'delayed': delayed / 6,
        'hand_edge': (us['handCount'] - them['handCount']) / 2,
        'coin': coin,
        'unused_mana': us['mana'] / 2,
        'next_curve': sum(0 < cost <= mana for _, cost in hand) / 3,
        'reach': reserve / 4,
        'exposure': max(0, 5 - margin) / 4,
        'counter_pressure': response,
    }
    if not all(isfinite(x) for x in vector.values()):
        raise ValueError('nonfinite scoring input')
    return {key: float(max(-4., min(4., val))) for key, val in vector.items()}
