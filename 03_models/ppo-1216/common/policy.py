"""Deck-specific heuristics and bounded same-turn search over verified visible prefixes."""
from collections import Counter
from dataclasses import dataclass

import druid_adapter


RESOURCE = {"GAME_005", "CORE_EX1_169", "EX1_169"}
MANA = {
    "druid_cook": 0.46, "minion_shaman": 0.25, "spell_shaman": 0.34, "warlock_face": 0.24,
}
MULLIGAN = {
    "druid_cook": {
        "EDR_849": 3, "JAIL_202": 3, "BE_193": 2, "TLC_603": 3, "JAIL_EVENT_100": 3,
        "TLC_EVENT_400": 2, "BE_208": 2, "JAIL_507": 2, "TIME_702": 1,
    },
    "minion_shaman": {
        "CORE_WC_042": 3, "CORE_UNG_809": 3, "TLC_603": 3, "CORE_UNG_205": 2,
        "CORE_GIL_531": 2, "CATA_565": 3, "DINO_411": 3, "JAIL_850": 2,
        "CORE_DMF_067": 1, "BE_870": 2, "BE_349": 1,
    },
    "spell_shaman": {
        "JAIL_987": 3, "CATA_561": 3, "CORE_GIL_836": 3, "CAP_407": 2, "BE_114": 2,
        "BE_349": 2, "JAIL_458": 2, "TIME_215": 1, "DINO_406": 1,
    },
    "warlock_face": {
        "BE_726": 3, "BE_EVENT_103": 3, "JAIL_513": 3, "BE_005": 3, "TLC_451": 2,
        "END_016": 2, "TIME_027": 2, "JAIL_997": 1, "CORE_CS2_062": 1, "BE_086": 1,
    },
}
THRESHOLD = {"druid_cook": 1.0, "minion_shaman": 1.1, "spell_shaman": 1.15, "warlock_face": 1.2}
FACE = {"druid_cook": .59, "minion_shaman": .56, "spell_shaman": .67, "warlock_face": 1.04}
BUDGET = 29
DEPTH = 4


def get(card, key):
    return card.get(key) or 0


def life(card):
    return get(card, "health") + get(card, "armor")


def power(card):
    return get(card, "atk") * (1 + bool(card.get("windfury")) + 2 * bool(card.get("megaWindfury")))


@dataclass
class Panel:
    view: dict

    def __post_init__(self):
        ctx = self.view["context"]
        self.e = {card["ref"]: card for card in ctx["entities"]}
        self.me, self.opp = ctx["players"]
        self.hand = [self.e[ref] for ref in self.me["hand"]]
        self.ids = Counter(c["id"] for c in self.hand)
        self.board = [self.e[ref] for ref in self.me["field"]]
        self.enemy = [self.e[ref] for ref in self.opp["field"]]
        self.hero, self.foe = self.e[self.me["hero"]], self.e[self.opp["hero"]]

    def card(self, ref):
        return self.e.get(ref, {})

    def field_ids(self):
        return Counter(c["id"] for c in self.board if not c.get("dormant") and not c.get("silenced"))


def opening(deck, view, original):
    p = Panel(view)
    possible = {ref for a in view["legal_actions"] for ref in a["selected"]}
    priorities = MULLIGAN[deck]
    coin = bool(p.ids["GAME_005"])
    starters = sum(get(c, "cost") <= 2 and priorities.get(c["id"], 0) >= 2
                   for c in p.hand if c["ref"] in possible)
    turn_one = any(get(c, "cost") == 1 and priorities.get(c["id"], 0) >= 2 for c in p.hand)
    beasts = sum(p.ids[k] for k in ("BE_193", "BE_855", "EDR_849", "JAIL_202", "TLC_603"))
    keep = set()
    chosen_ids = set()
    for c in sorted(p.hand, key=lambda c: -priorities.get(c["id"], 0)):
        cid, ref = c["id"], c["ref"]
        if ref not in possible or cid in chosen_ids:
            continue
        keep_it = priorities.get(cid, 0) == 3
        if deck == "druid_cook":
            keep_it |= cid == "BE_208" and beasts >= 2
            keep_it |= cid == "TLC_EVENT_400" and beasts >= 1
            keep_it |= cid in {"BE_193", "JAIL_507"} and (cid == "BE_193" or turn_one or coin)
            keep_it |= cid == "TIME_702" and starters >= 2
        elif deck == "minion_shaman":
            keep_it |= cid == "CORE_UNG_205" or cid == "JAIL_850"
            keep_it |= cid == "CORE_GIL_531" and bool(p.ids["CORE_WC_042"])
            keep_it |= cid == "BE_870" and (turn_one or coin)
            keep_it |= cid == "BE_349" and turn_one and starters >= 2
        elif deck == "spell_shaman":
            keep_it |= cid in {"CAP_407", "BE_114"}
            keep_it |= cid in {"BE_349", "JAIL_458"} and (coin or starters >= 2)
            keep_it |= cid in {"TIME_215", "DINO_406"} and starters >= 2
        else:
            keep_it |= cid in {"TIME_027", "TLC_451"}
            keep_it |= cid == "END_016" and (coin or starters >= 2)
            keep_it |= cid in {"BE_086", "CORE_CS2_062"} and starters >= 2
        if keep_it:
            keep.add(ref)
            chosen_ids.add(cid)
    replace = possible - keep
    return next((i for i, a in enumerate(view["legal_actions"]) if set(a["selected"]) == replace), original)


def body(c):
    if c.get("type") == "LOCATION":
        return .36 + .61 * get(c, "durability")
    if c.get("type") != "MINION" or not get(c, "health"):
        return 0.
    pts = .55 + .86 * get(c, "atk") + .48 * get(c, "health")
    pts += .66 * bool(c.get("taunt")) + (.55 + .16 * get(c, "atk")) * bool(c.get("shield"))
    pts += .8 * bool(c.get("reborn")) + .55 * bool(c.get("poisonous"))
    pts += .30 * power(c) * bool(c.get("windfury")) + .23 * power(c) * bool(c.get("lifesteal"))
    return pts * (.64 if c.get("dormant") else .80 if c.get("frozen") else 1.)


def weapon(c):
    return get(c, "atk") * (.40 + .34 * get(c, "durability"))


def hand_card(deck, card, next_mana):
    cid = card["id"]
    if cid in RESOURCE:
        return 1.26
    value = 0.91 + 0.23 * (get(card, "cost") <= next_mana)
    if deck == "druid_cook":
        value += {"JAIL_866": .70, "BE_208": .37, "JAIL_507": .35, "BE_855": .35}.get(cid, 0)
    elif deck == "minion_shaman":
        value += {"JAIL_457": .46, "BE_349": .48, "CATA_190h": .46}.get(cid, 0)
    elif deck == "spell_shaman":
        value += {"JAIL_458": .55, "BE_349": .55, "CATA_567": .42, "JAIL_801": .39,
                  "DINO_406": .39, "TIME_218": .37}.get(cid, 0)
    else:
        value += {"BE_086": .53, "TIME_027": .50, "END_016": .69, "CORE_CS2_062": .49,
                  "JAIL_398": .49, "JAIL_514": .37}.get(cid, 0)
    if (card.get("id") or "").startswith("JAIL_80") and card.get("type") == "MINION":
        value += .23
    return value


def value(deck, panel):
    p = panel
    own = [c for c in p.board if c.get("type") == "MINION"]
    enemies = [c for c in p.enemy if c.get("type") == "MINION"]
    live_own = [c for c in own if not c.get("dormant")]
    live_opp = [c for c in enemies if not c.get("dormant")]
    us, them = life(p.hero), life(p.foe)
    ours, theirs = p.card(p.me.get("weapon")), p.card(p.opp.get("weapon"))
    incoming = sum(power(c) for c in live_opp if not c.get("frozen"))
    incoming += get(theirs, "atk") if not p.foe.get("frozen") else 0
    cover = sum(get(c, "health") + bool(c.get("shield")) for c in live_own if c.get("taunt"))
    exposed = us - max(0, incoming - cover)
    threat = .55 * max(0, 10 - exposed) + 1.23 * max(0, 6 - exposed) + 11.0 * (exposed <= 0)
    pressure = FACE[deck] + .21 * (them <= 12) + .24 * (them <= 6)
    next_mana = min(15, p.me["maxMana"] + 1) - (p.me.get("overloadPending") or 0)
    opportunity = max([0.] + [1.3 for c in p.hand if get(c, "cost") == next_mana and next_mana <= 6])
    vals = p.field_ids()
    bonus = 0.
    if deck == "druid_cook":
        if p.me["maxMana"] >= 10 and (p.view["context"]["turn"] <= 13):
            bonus += 1.0 + .38 * min(len(p.hand), 7)
        bonus += .50 * vals["EDR_849"] * min(len(p.hand), 5)
        bonus += .62 * vals["JAIL_202"]
    elif deck == "minion_shaman":
        bonus += .39 * vals["CORE_WC_042"] * min(len(p.hand), 5)
        bonus += .75 * vals["JAIL_850"] * (len(own) < 5)
        bonus += .47 * min(4, len(live_own)) * bool(p.ids["JAIL_457"])
        if ours.get("id") == "BE_349":
            bonus += .85 * get(ours, "durability") * (len(own) <= 5)
    elif deck == "spell_shaman":
        bonus += .72 * min(4, len(live_own)) * bool(p.ids["CATA_567"])
        bonus += .67 * get(ours, "durability") * (ours.get("id") in {"BE_349", "JAIL_458"})
        if get(ours, "durability") and len(own) <= 5:
            bonus += .4
    else:
        bonus += .62 * vals["JAIL_511"] + .21 * min(len(p.hand), 7)
        if ours.get("id") == "END_016":
            top = max((get(c, "cost") for c in p.hand), default=-1)
            discard = [c["id"] for c in p.hand if get(c, "cost") == top]
            bonus += .55 if discard and all(cid == "JAIL_398" for cid in discard) else 0.
    objectives = sum(.82 + .24 * (3 - min(3, get(p.card(ref), "objectiveRemaining")))
                     for ref in p.me.get("secrets", []))
    return (
        sum(body(c) for c in p.board) - 1.08 * sum(body(c) for c in p.enemy)
        + weapon(ours) - 1.05 * weapon(theirs)
        + .40 * us - pressure * them - threat
        + sum(hand_card(deck, c, next_mana) for c in p.hand) - .22 * p.opp["handCount"]
        + MANA[deck] * next_mana + opportunity + bonus + objectives
        - .66 * max(0, len(p.hand) - 8)
    )


def rank(deck, view, base=None):
    p = Panel(view)
    seen = set()
    ordered = []
    actions = view["legal_actions"]
    for i in ([base] if base is not None else []) + [i for i in range(len(actions)) if i != base]:
        a = actions[i]
        k = a["kind"]
        src, dst = p.card(a["source"]), p.card(a["target"])
        cid = src.get("id")
        if k == "end_turn":
            continue
        slot = a["placement"] if sum(1 for c in p.board if c["type"] == "MINION") >= 6 else None
        signature = (k, a["source"] if k == "attack" else cid, get(src, "cost"), get(src, "atk"),
                     get(src, "health"), a["target"], tuple(a["selected"]), a["branch"], slot)
        if signature in seen:
            continue
        seen.add(signature)
        if k == "attack":
            if dst.get("zone") == "hero":
                pts = 9 + get(src, "atk") * FACE[deck]
                if get(src, "atk") >= life(p.foe):
                    pts += 200
            else:
                pts = 7 + get(dst, "atk") * .63 + 3 * (get(src, "atk") >= get(dst, "health"))
                pts += 2 * bool(dst.get("taunt"))
        elif k == "choose":
            pts = 10 + sum(get(p.card(ref), "atk") * .23 for ref in a["selected"])
        elif k == "play":
            pts = 4 + get(src, "cost") * .25
            if src.get("type") == "MINION":
                pts += 1 + get(src, "atk") * .52 + get(src, "health") * .18
            if dst.get("zone") == "hero" and dst.get("owner") == "opponent":
                pts += 3
            if cid in RESOURCE:
                if not any(c["id"] not in RESOURCE and get(c, "cost") > p.me["mana"] for c in p.hand):
                    continue
                pts = 7.5
            if deck == "druid_cook":
                if cid in {"JAIL_507", "BE_855", "EDR_849", "JAIL_202"}:
                    pts += 1.8
            elif deck == "minion_shaman":
                if cid in {"CORE_WC_042", "JAIL_457", "JAIL_850", "BE_349"}:
                    pts += 2.
            elif deck == "spell_shaman":
                if cid in {"DINO_406", "JAIL_801", "BE_349", "JAIL_458", "TIME_218"}:
                    pts += 2.
            elif cid in {"TIME_027", "BE_086", "CORE_CS2_062", "END_016"}:
                pts += 3.
        else:
            pts = 2.5 + (2.5 if dst.get("owner") == "opponent" else 0.)
        ordered.append((-pts, i))
    priority = [i for _, i in sorted(ordered) if i != base]
    if base is not None and actions[base]["kind"] != "end_turn":
        return [base] + priority
    return priority


@dataclass
class Route:
    view: dict
    path: tuple = ()
    checks: tuple = ()
    text: tuple = ()
    score: float = 0.
    pure_mana: int = 0
    spent: int = 0


class Search:
    def __init__(self, deck):
        self.deck = deck
        self.legacy = druid_adapter._load()["improved"]
        self.pending = []

    def choose(self, obs, proposal, *, preview, runner):
        root = obs["input"]
        base = int(proposal["action_index"])
        turn = root["context"]
        acts = root["legal_actions"]
        if turn["phase"] == "mulligan":
            return dict(index=opening(self.deck, root, base), reason="deck_mulligan", nodes=0)
        preferred = self.pending
        self.pending = []
        if preferred and self.legacy.sig(root) == preferred[0][0]:
            for i, a in enumerate(acts):
                if a["key"] == preferred[0][1] and root["legal_mask"][i]:
                    self.pending = preferred[1:]
                    return dict(index=i, reason="verified_prefix", nodes=0)
        p = Panel(root)
        if len(acts) == 1 or turn["activeSide"] != "self" or p.opp["secretCount"]:
            return dict(index=base, reason="model", nodes=0)
        end = self.legacy.ends(root)
        root_score = value(self.deck, p)
        best = {}
        if end is not None:
            best[end] = Route(root, (end,), (), ("end_turn",), root_score)
        seen = Counter()
        nodes = 0
        root_status = None
        clean_resource = False
        front = [Route(root, score=root_score)]
        selected = None
        reason = "model"
        for depth in range(DEPTH):
            children = []
            for route in front:
                state = route.view
                panel = Panel(state)
                for i in rank(self.deck, state, base if depth == 0 else None)[:9 if depth == 0 else 4]:
                    if nodes >= BUDGET:
                        break
                    a = state["legal_actions"][i]
                    src = panel.card(a["source"])
                    pure_source = a["kind"] == "play" and src.get("id") in RESOURCE
                    path = route.path + (i,)
                    status, child = preview(path)
                    nodes += 1
                    seen[status] += 1
                    if path == (base,):
                        root_status = status
                    if status not in {"progress", "win"}:
                        continue
                    checks = route.checks + ((self.legacy.sig(state), a["key"]),)
                    label = self.legacy.describe(state, i)
                    text = route.text + (label,)
                    if status == "win":
                        selected = Route(root, path, checks, text, 1e6)
                        reason = "proved_lethal"
                        break
                    if not child:
                        continue
                    pure = pure_source and self.legacy.protect(state, i, child) is None
                    if path == (base,):
                        clean_resource = pure
                    spent = route.spent + (get(src, "cost") if a["kind"] in {"play", "hero_power"} else 0)
                    new_route = Route(child, path, checks, text, value(self.deck, Panel(child)),
                                      route.pure_mana + pure, spent)
                    bridged = not new_route.pure_mana or spent > p.me["mana"]
                    stop = self.legacy.ends(child)
                    if bridged and stop is not None and (
                        path[0] not in best or new_route.score > best[path[0]].score
                    ):
                        best[path[0]] = new_route
                    if len(child["legal_actions"]) > int(stop is not None):
                        children.append(new_route)
                if selected or nodes >= BUDGET:
                    break
            if selected or not children or nodes >= BUDGET:
                break
            # Preserve a model-prefixed beam slot so the baseline and challenger
            # have comparable depth. Retain distinct first actions in remaining slots.
            buckets = {}
            for route in sorted(children, key=lambda r: -(r.score + 2.8 * bool(r.pure_mana)
                                                            + 2.0 * (r.view["context"]["phase"] == "choice"))):
                buckets.setdefault(route.path[0], route)
            front = [buckets.pop(base)] if base in buckets else []
            front.extend(list(buckets.values())[:4 - len(front)])
        if selected is None and root_status == "self_loss":
            selected = max(best.values(), key=lambda r: r.score, default=None)
            reason = "avoid_proved_self_loss"
        if selected is None and base in best:
            candidates = (
                best.values()
                if base == end
                else (r for action_idx, r in best.items() if action_idx != end)
            )
            challenger = max(
                candidates,
                key=lambda r: (r.score, r.path[0] == base, -len(r.path)),
                default=None,
            )
            if challenger is not None and challenger.score > best[base].score + THRESHOLD[self.deck]:
                selected, reason = challenger, "visible_route"
        if selected is None and clean_resource and end is not None and base not in best:
            status, child = preview((base,))
            nodes += 1
            seen[status] += 1
            if status == "progress" and child is not None:
                model_next = int(runner.choose(child)["action_index"])
                if model_next == self.legacy.ends(child):
                    challenger = max(best.values(), key=lambda r: r.score)
                    selected = challenger if challenger.score > root_score + THRESHOLD[self.deck] else best[end]
                    reason = "preserve_temporary_mana"
        if selected is None:
            return dict(index=base, reason=reason, nodes=nodes, statuses=dict(seen))
        self.pending = list(selected.checks[1:])
        return dict(index=selected.path[0], reason=reason, nodes=nodes, statuses=dict(seen),
                    route=selected.text, path=selected.path,
                    score=round(selected.score, 3), base_score=round(best[base].score, 3) if base in best else None)
