"""Shaladrassil cycle decisions from the current player's ai_contract projection."""
from itertools import combinations

TREE = "MEND_046t"
SHALADRASSIL = "EDR_846"
DREAM = "DREAM_04"
NIGHTMARE = "DREAM_05"
DREAM_BODIES = {"DREAM_01", "DREAM_03"}
RESOURCES = {"GAME_005", "CORE_EX1_169"}
LAB = "treant-lab-1"
HAND_LIMIT = 10
BOARD_LIMIT = 7
DREAM_COUNT = 5


def stat(card, name):
    return max(0, card.get(name) or 0)


def marked_tree(card):
    return (card.get("owner") == "self" and card.get("id") == TREE
            and card.get("treantRule") == LAB and card.get("carvedSpellId") == SHALADRASSIL
            and not card.get("silenced"))


def protected_body(card):
    return any(card.get(tag) for tag in ("taunt", "reborn", "shield", "lifesteal",
                                        "windfury", "megaWindfury", "spellpower"))


def legal_preparations(plays, friendly, ready, trees, current_pick):
    """Each candidate frees one hand slot. Price the delayed Nightmare sacrifice."""
    rows = {}
    for i, action, card in plays:
        source = card["ref"]
        cost = card["cost"]
        cid = card["id"]
        target = friendly.get(action.get("target"), {})
        target_ref = target.get("ref")
        doomed = any(effect.get("id") == "DREAM_05e" for effect in target.get("effects") or [])
        if cid in DREAM_BODIES and not action.get("target"):
            bodies = 1
            value = 1.0 + .1 * stat(card, "atk") - .28 * cost
        elif (cid == NIGHTMARE and target and target_ref not in (ready | trees)
              and len(friendly) >= 3 and not protected_body(target)
              and (doomed or (stat(target, "atk") <= 2 and stat(target, "maxHealth") <= 4))):
            bodies = 0
            sacrifice = 0 if doomed else .34 * (stat(target, "atk") + stat(target, "health"))
            value = -.28 * cost - sacrifice
        else:
            continue
        row = (i, source, target_ref, cost, bodies, value)
        key = (source, target_ref)
        if key not in rows or i == current_pick:
            rows[key] = row
    return tuple(rows.values())


def choose_refill(hand_count, field_count, mana, draw_reserve, tree_cost, options):
    """Return the first preparation, or None for immediate replay.

    A result of (False, None) means no route can guarantee all five dreams.
    Placement consuming the last field slot cannot prepare a Treant replay.
    """
    best = None
    for size in range(3):
        for route in combinations(options, size):
            projected_hand = hand_count - size
            if projected_hand > HAND_LIMIT + 1 - DREAM_COUNT:
                continue
            if len({row[1] for row in route}) != size:
                continue
            targets = [row[2] for row in route if row[2] is not None]
            if len(set(targets)) != len(targets):
                continue
            if field_count + sum(row[4] for row in route) >= BOARD_LIMIT:
                continue
            if tree_cost + sum(row[3] for row in route) > mana:
                continue
            draw_slot = projected_hand <= HAND_LIMIT + 1 - DREAM_COUNT - draw_reserve
            value = sum(row[5] for row in route) + (1.7 if draw_slot and draw_reserve else 0)
            if best is None or (value, -size) > best[:2]:
                # Develop a lasting body before committing a delayed sacrifice.
                ordered = sorted(route, key=lambda row: (-row[4], -row[5]))
                best = (value, -size, ordered[0][0] if ordered else None)
    return (True, best[2]) if best else (False, None)


def choose(view, pick):
    """Return (index, reason) for one action, or None to defer to the caller.

    The caller handles lethal and forced continuations first and projects the
    actual next frame after every action. No preview or future outcomes are read.
    """
    ctx = view.get("context", {})
    moves = view.get("legal_actions", ())
    mask = view.get("legal_mask", ())
    if (ctx.get("phase") != "action" or ctx.get("activeSide") != "self"
            or not isinstance(pick, int) or not 0 <= pick < len(moves)
            or len(mask) != len(moves) or not mask[pick] or len(ctx.get("players", ())) != 2):
        return None
    own, enemy = ctx["players"]
    if enemy.get("secretCount") or len(own["hand"]) != own.get("handCount"):
        return None
    entities = {card["ref"]: card for card in ctx["entities"]}
    refs = own["hand"] + own["field"] + enemy["field"] + [own["hero"], enemy["hero"]]
    if any(not entities.get(ref, {}).get("id") for ref in refs):
        return None

    def minions(side):
        return {ref: entities[ref] for ref in side["field"]
                if entities[ref].get("type") == "MINION"
                and not entities[ref].get("dormant") and stat(entities[ref], "health") > 0}

    hand = {ref: entities[ref] for ref in own["hand"]}
    friendly = minions(own)
    tree_hand = {ref for ref, card in hand.items() if marked_tree(card)}
    tree_field = {ref for ref, card in friendly.items() if marked_tree(card)}
    if not (tree_hand or tree_field):
        return None
    allowed = [(i, move) for i, move in enumerate(moves) if mask[i]]
    attacks = [move for _, move in allowed if move["kind"] == "attack"]
    if any(move.get("target") == enemy["hero"] for move in attacks):
        return None
    ready = {move.get("source") for move in attacks}
    proposed = moves[pick]
    source_ref = proposed.get("source")
    cid = hand.get(source_ref, {}).get("id")
    proposed_target = proposed.get("target")
    passing = proposed["kind"] == "end_turn"
    resource = proposed["kind"] == "play" and cid in RESOURCES
    friendly_bounce = (proposed["kind"] == "play" and cid == DREAM
                       and proposed_target in own["field"])
    tree_play = proposed["kind"] == "play" and source_ref in tree_hand
    dream_body = proposed["kind"] == "play" and cid in DREAM_BODIES
    nightmare = proposed["kind"] == "play" and cid == NIGHTMARE and proposed_target in own["field"]
    if not (passing or resource or friendly_bounce or tree_play or dream_body or nightmare):
        return None
    opposition = minions(enemy)

    def damage(cards):
        return sum(stat(card, "atk") * (4 if card.get("megaWindfury") else
                                        2 if card.get("windfury") else 1)
                   for card in cards.values() if not card.get("frozen"))

    hostile = damage(opposition)
    hostile += stat(entities.get(enemy.get("weapon"), {}), "atk")
    our_hero = entities[own["hero"]]
    life = stat(our_hero, "health") + stat(our_hero, "armor")
    if life <= hostile + 3:
        return None
    plays = [(i, move, hand[move["source"]]) for i, move in allowed
             if move["kind"] == "play" and move.get("source") in hand]
    their_hero = entities[enemy["hero"]]
    enemy_health = stat(their_hero, "health") + stat(their_hero, "armor")
    if enemy_health <= 5 + sum(stat(card, "spellpower") for card in friendly.values()):
        if any(card["id"] in {"DREAM_02", "EDR_846t4"} for _, _, card in plays):
            return None
    for i, move, card in plays:
        target = move.get("target")
        if card["id"] != DREAM or target not in tree_field:
            continue
        body = friendly[target]
        if (target not in ready and not protected_body(body) and not body.get("effects")
                and stat(body, "atk") <= 2 and stat(body, "maxHealth") <= 2
                and (not opposition or (damage(friendly) - stat(body, "atk") >= hostile + 2
                                        and life > hostile + 5))):
            return (i, "dream_recover_visible_tree") if i != pick else None

    # For an uncontested refill use known, legal plays only. Dream deals hand
    # order randomly, but all five cards fit when there are six in hand or fewer.
    if opposition or ready or not tree_hand or len(own["field"]) >= BOARD_LIMIT:
        return None
    draw_reserve = int(bool(own.get("deck")))
    mana = own["mana"]
    field_count = len(own["field"])
    hand_count = len(hand)
    prep = legal_preparations(plays, friendly, ready, tree_field, pick)
    # A legal replay is needed before spending on any preparatory steps.
    replays = [(i, card) for i, _, card in plays if card["ref"] in tree_hand]
    if replays:
        replay, card = min(replays, key=lambda row: (row[1]["cost"], row[0] != pick))
        # With room for both all five and a draw, skip dispensable preparation.
        if hand_count <= HAND_LIMIT + 1 - DREAM_COUNT - draw_reserve:
            return (replay, "dream_refill") if replay != pick else None
        found, first = choose_refill(hand_count, field_count, mana, draw_reserve, card["cost"], prep)
        if found:
            i = replay if first is None else first
            return (i, "dream_refill" if first is None else "dream_make_hand_space") if i != pick else None

    end = next((i for i, move in allowed if move["kind"] == "end_turn"), None)
    if nightmare and end is not None:
        # Our minion cannot land a buffed hit this turn. Avoid sacrificing it
        # for empty hand space, or target an expendable body for a needed draw.
        if hand_count == HAND_LIMIT and draw_reserve:
            safe = max((row for row in prep if row[2]), key=lambda row: row[5], default=None)
            if safe:
                return (safe[0], "dream_protect_nightmare_target") if safe[0] != pick else None
        return end, "dream_keep_nightmare"

    # Bank the coin/Innervate, the last bounce, or the carved tree only if known
    # cards suffice next turn even after one unseen draw fills a slot. Estimate
    # the crystal/overload budget and revalidate after the opponent acts.
    last_bounce = friendly_bounce and sum(card["id"] == DREAM for card in hand.values()) == 1
    if not (resource or tree_play or last_bounce):
        return None
    tree_cost = min(hand[ref]["cost"] for ref in tree_hand)
    next_mana = min(own["maxMana"] + 1, max(10, own["maxMana"])) - (own.get("overloadPending") or 0)
    visible_sources = {row[1] for row in prep}
    # A known body that is too expensive now can become available next turn.
    future_bodies = tuple((None, ref, None, card["cost"], 1, 0) for ref, card in hand.items()
                          if card["id"] in DREAM_BODIES and card["cost"] > mana and ref not in visible_sources)
    found, _ = choose_refill(hand_count + draw_reserve, field_count, next_mana, 0,
                            tree_cost, prep + future_bodies)
    if found and end is not None:
        return end, "dream_bank_for_next_turn"
    return None

