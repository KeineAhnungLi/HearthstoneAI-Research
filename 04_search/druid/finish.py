"""37.2.2 Druid finish lines on ai_contract views, no raw state or lookahead.

Use one Memory per seat per game; observe the chosen index AFTER commit. Stateless
choose() can handle Elise, copy, and dragons but cannot know the ability ledger.
All return values refer to the incoming legal_actions array and respect legal_mask.
"""
GOD = 'BE_013'
SKILL = {'BE_013t1': 1, 'BE_013t2': 2, 'BE_013t3': 3, 'BE_013t6': 3, 'BE_013t4': 4}
SHELLS = ('TLC_100t1', 'TLC_100t2', 'TLC_100t3')
COPY = ('TLC_100t27', 'TLC_100t37')
FIRE, DREAM, HERALD = 'FIR_959', 'CATA_140', 'EDR_844'
MANA = {'GAME_005','CORE_EX1_169','EX1_169'}


def _copy_text(card):
    text = (card.get('text') or '').lower()
    return card.get('id') in SHELLS[1:] and ('copy of a friendly minion' in text or '复制' in text)


def _copy_space(card, field_count):
    # Conservative on the last charge. Raptors can fill the board before copying.
    text = (card.get('text') or '').lower()
    room = 7 - field_count
    for word in ('raptor','迅猛龙'):
        if word in text and not _copy_text(card):
            return False
        if word in text and text.index(word) < max(text.find('copy'), text.find('复制')):
            room -= 2 if card.get('id') == SHELLS[1] else 4
    return room >= 1


def _valid(v, i):
    return (isinstance(i, int) and 0 <= i < len(v['legal_actions'])
            and bool(v['legal_mask'][i]))


def _selected(e, a):
    refs = a.get('selected') or []
    return e.get(refs[0], {}) if len(refs) == 1 else {}


def _gods(e, us):
    return [r for r in us['field'] if e[r].get('id') == GOD]


class Memory:
    """Record accepted, own-side visible choices. No branch preview may write here."""
    def __init__(self):
        self.used = set()
        self.turn = None
        self.activated = {}
        self.onboard = None
        self.targeting = False
        self.fresh = False

    def _new_turn(self, turn):
        self.turn = turn
        self.activated.clear()
        self.onboard = None
        self.targeting = self.fresh = False

    def observe(self, view, chosen):
        c = view['context']
        if not _valid(view, chosen) or c.get('activeSide') != 'self':
            return
        if c['turn'] != self.turn:
            self._new_turn(c['turn'])
        a = view['legal_actions'][chosen]
        e = {x['ref']: x for x in c['entities']}
        us = c['players'][0]
        gods = _gods(e, us)
        card = e.get(a.get('source'), {}).get('id')
        kind = a['kind']
        if kind == 'choose':
            opt = _selected(e, a)
            n = SKILL.get(opt.get('id')) if opt.get('zone') == 'offer' else None
            if n:
                self.used.add(n)
            self.targeting = self.onboard is not None and n == 3
            self.onboard = None
            return
        self.targeting = False
        self.onboard = None
        if kind == 'play' and card == GOD:
            self.fresh = not gods
            self.activated.clear()
        elif kind == 'activate' and card == GOD and a['source'] in gods:
            # Board references are local to one projection. Only relative ordering
            # of the two copies matters; summoning Taunts shifts absolute indices.
            slot = gods.index(a['source'])
            self.activated[slot] = self.activated.get(slot, 0) + 1
            self.onboard = slot
        elif kind == 'activate' and card in SHELLS[1:] and a.get('target') in gods:
            if any(self.activated.values()):
                self.fresh = False  # pre-used body, no clean two-volley guarantee
            self.activated.clear()

    def choose(self, view, pick):
        return _decide(view, pick, self)


def choose(view, pick):
    """Pure fallback for callers that have no persisted, player-visible choices."""
    return _decide(view, pick, None)


def _decide(view, pick, mem):
    c = view['context']
    if not _valid(view, pick) or c.get('activeSide') != 'self' or c.get('phase') == 'mulligan':
        return None
    if c.get('ruleset') and '37.2.2' not in str(c['ruleset']):
        return None
    e = {x['ref']: x for x in c['entities']}
    us, them = c['players']
    if us.get('side') != 'self':
        return None
    acts = view['legal_actions']
    legal = [(i,a) for i,a in enumerate(acts) if _valid(view, i)]
    def result(i, reason):
        return None if i == pick else (i, reason)
    def cid(a):
        return e.get(a.get('source'), {}).get('id')
    def slots(zone):
        return [e[r] for r in us.get(zone, [])]
    hand, board = slots('hand'), slots('field')
    gods = _gods(e, us)
    hand_ids = {x.get('id') for x in hand}
    plan_god = GOD in hand_ids or gods or any(x.get('id') == GOD for x in c.get('knownDeck', []))
    used = mem.used if mem else set()
    live = mem is not None and mem.turn == c['turn']
    missing = {1,2,3,4} - used
    threats = [e[r] for r in them['field'] if e[r].get('type') == 'MINION'
               and not e[r].get('dormant') and (e[r].get('health') or 0) > 0]
    hp = e[us['hero']]
    danger = sum((m.get('atk') or 0) * (2 if m.get('windfury') else 1)
                 for m in threats if not m.get('frozen'))
    pressured = danger >= (hp.get('health') or 0) + (hp.get('armor') or 0)
    if c['phase'] == 'choice':
        opts = [(_selected(e,a), i) for i,a in legal if a['kind'] == 'choose']
        offers = {x.get('id'): i for x,i in opts if x.get('zone') == 'offer'}
        if plan_god:
            if set(offers) == set(SHELLS) and not pressured:
                return result(offers[SHELLS[1]], 'elise_tier2_for_copy')
            for z in COPY:
                if z in offers:
                    return result(offers[z], 'elise_pick_copy')
        if live and mem.targeting:
            targets = [(x,i) for x,i in opts if x.get('owner') == 'opponent' and x.get('zone') == 'field']
            if targets:
                x, i = max(targets, key=lambda item: (
                    not item[0].get('shield'), min(20 if not missing else 5,item[0].get('health') or 0),
                    item[0].get('atk') or 0))
                return result(i, 'cthun_glare_clear')
        if not live or mem.onboard is None or not offers or not set(offers).issubset(SKILL):
            return None
        skills = {SKILL[k]:i for k,i in offers.items()}
        # Only the volley AFTER completing all four is empowered. Leave each
        # body one activation to fire. Do not use a speculative global progress tag.
        spare = mem.activated.get(mem.onboard) == 1
        if 1 in skills and not missing:
            if spare and 3 in skills and threats and not all(m.get('shield') for m in threats):
                return result(skills[3], 'cthun_clear_before_volley')
            return result(skills[1], 'cthun_empowered_volley')
        if spare and 1 in used and 1 in skills and len(missing) <= len(gods):
            order = (3,4,2) if threats else (4,2,3)
            for n in order:
                if n in skills and n in missing:
                    return result(skills[n], 'cthun_complete_missing_' + str(n))
        return None
    if c['phase'] != 'action':
        return None
    original = acts[pick]
    enemy = e[them['hero']]
    if original['kind'] == 'attack' and original.get('target') == them['hero']:
        return None
    # Never displace an immediately visible lethal attack with a high-roll line.
    if any(a['kind']=='attack' and a.get('target') == them['hero']
           and (e[a['source']].get('atk') or 0) >= (enemy.get('health') or 0) + (enemy.get('armor') or 0)
           for _,a in legal):
        return None
    plays = {}
    for i,a in legal:
        if a['kind'] == 'play':
            plays.setdefault(cid(a), i)
    passive = original['kind'] in ('end_turn','hero_power') or cid(original) in MANA
    incoming = 1 in used and len(missing) <= 2
    ready = any(_copy_text(x) and not x.get('exhausted') and _copy_space(x,len(board)+1) for x in board)
    if GOD in plays and not gods and incoming and (ready or len(missing) <= 1):
        if pressured and threats and len(missing) == 2 and not ready:
            return None
        return result(plays[GOD], 'cthun_play_for_pair' if ready else 'cthun_play_for_volley')
    if len(gods) == 1:
        for i,a in legal:
            if (a['kind'] == 'activate' and cid(a) in SHELLS[1:] and a.get('target') == gods[0]
                and _copy_space(e[a['source']],len(board)) and not e[gods[0]].get('silenced')
                and not e[gods[0]].get('frozen') and (not live or not mem.activated)
                and (incoming or passive or cid(original) in (GOD,*SHELLS[1:]))):
                return result(i, 'elise_copy_cthun_first')
    if gods and incoming and len(missing) <= len(gods):
        activations = [(i, gods.index(a['source'])) for i,a in legal
                       if a['kind']=='activate' and a.get('source') in gods]
        if activations:
            counts = mem.activated if live else {}
            # On the two-missing line, use one free action on each body first.
            i, idx = min(activations, key=lambda row: (counts.get(row[1],0), row[1]))
            if passive or (live and mem.fresh) or cid(original) == GOD:
                return result(i,'cthun_rotate_body' if missing else 'cthun_use_body')
    if not pressured and not gods and GOD in hand_ids and not ready and len(board) <= 4:
        for x in hand:
            if _copy_text(x) and x['id'] in plays and (passive or (incoming and cid(original) == GOD)):
                return result(plays[x['id']], 'elise_stage_for_cthun')
    if gods or (pressured and not passive):
        return None
    # Dragons are a fallback for idle turns, not guaranteed damage or removal.
    if us['maxMana'] < 7 or (not passive and cid(original) not in (DREAM,FIRE)):
        return None
    costs = {x['id']: x.get('cost') for x in hand if x.get('cost') is not None}
    if (HERALD in plays and us['mana'] >= costs.get(HERALD,99) + 1 and len(board) <= 5
        and any(costs.get(d,0) > 1 for d in (DREAM,FIRE)) and not pressured
        and not any(h.get('side')=='self' and h.get('kind')=='play' and h.get('turn')==c['turn']
                    and h.get('card') in (DREAM,FIRE,'EDR_000') for h in c.get('history', []))):
        return result(plays[HERALD], 'dragon_discount_first')
    if not passive:
        return None
    if DREAM in plays and us['handCount'] <= 7 and not pressured:
        return result(plays[DREAM], 'dragon_refill')
    if FIRE in plays:
        return result(plays[FIRE], 'dragon_fire_pressure')
    return None
