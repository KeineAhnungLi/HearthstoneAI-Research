"""Apply historical DH route scorers to the 37.2.2 strict visible preview."""
from contextlib import ExitStack
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import sys
from unittest.mock import patch

import druid_adapter


HOME = Path(__file__).resolve().parent
PILOT = HOME.parents[1] / "04_search/dh-pilot-1212"
SCORERS = {
    "dh-v6-original-fixed": "turnrank/weights.json",
    "dh-v6-refit-fixed": "rank_v6/fixed.json",
    "dh-v6-refit-adaptive": "rank_v6/adaptive.json",
    "dh-v5-refit-fixed": "rank_v5/refit_constant.json",
    "dh-v5-adaptive": "rank_v5/conditional.json",
}


@lru_cache(maxsize=1)
def historical():
    sys.path.insert(0, str(PILOT))
    try:
        import hybrid_proof
        import rank_compare
        import rank_fit
        import v4_policy
        import v5_fit
    finally:
        sys.path.remove(str(PILOT))
    return hybrid_proof, rank_compare, rank_fit, v4_policy, v5_fit


def preview_for(bridge, raw, known):
    preview = druid_adapter.preview_for(bridge, raw, known)
    current = raw["current"]
    preview.fatigue = next(p["nextFatigue"] for p in raw["players"] if p["entity"] == current)
    return preview


def visible(view):
    view = deepcopy(view)
    for card in view["context"]["entities"]:
        if card["owner"] == "opponent" and card["zone"] in ("hand", "deck", "secret", "offer"):
            raise ValueError("Private opponent entity in DH search view")
        for key in ("effects", "assembleRecipe", "illusionStatus"):
            card.pop(key, None)
    return view


class PreviewBridge:
    def __init__(self, preview, root):
        self.preview = preview
        self.root = root
        self.nodes = 0

    def send(self, request):
        if request["command"] not in ("plan_preview", "ai_turn_preview"):
            raise ValueError("Unexpected historical DH engine command")
        if request.get("randomChoices"):
            return {"status": "unknown", "reason": "deterministic_only"}
        self.nodes += 1
        status, child = self.preview(tuple(request["path"]))
        if status == "chance":
            return {"status": "unknown", "reason": "deterministic_only"}
        if child is None:
            return {"status": status}
        return {"status": status, "state": dict(self.root, view=visible(child))}


class ExactViewOnly:
    def __init__(self, *_):
        pass

    def view(self, *_):
        raise ValueError("Strict preview uses exact visible route matching")


class Adapter:
    def __init__(self, policy, scorer):
        self.policy = policy
        self.scorer = scorer

    def choose(self, obs, proposal, *, preview=None, runner=None):
        if preview is None:
            raise ValueError("DH route scoring requires a strict visible preview")
        pref = proposal["action_index"]
        view = visible(obs["input"])
        if view["context"]["phase"] == "mulligan":
            return {"index": pref, "reason": "model", "nodes": 0}
        state = dict(turn=view["context"]["turn"], current=1, revision=0,
                     players=[dict(entity=1, nextFatigue=preview.fatigue)])
        fake = PreviewBridge(preview, state)
        proof, comparison, _, v4, _ = historical()
        if hasattr(self.scorer, "bind"):
            self.scorer.bind(view)

        def project(_bridge, state):
            return state["view"]

        with ExitStack() as stack:
            stack.enter_context(patch.object(proof, "public", project))
            stack.enter_context(patch.object(comparison, "public", project))
            stack.enter_context(patch.object(v4.hybrid_policy, "public", project))
            stack.enter_context(patch.object(v4, "PlanView", ExactViewOnly))
            index, detail = self.policy.act(fake, state, view, pref)
        if not 0 <= index < len(view["legal_actions"]) or not view["legal_mask"][index]:
            raise ValueError(f"DH route policy returned an illegal action: {index}")
        return {"index": index, "reason": detail["reason"], "nodes": fake.nodes}

    def observe(self, obs, index):
        self.policy.record(visible(obs["input"]), index)


def make(entry):
    _, _, rank_fit, v4, v5 = historical()
    name = entry["id"]
    cards = entry["cards"]
    if name == "dh-v1-proof":
        return Adapter(v4.hybrid_policy.Strategy(cards, "dh", "proof"), None)
    if name == "dh-v2-hybrid":
        return Adapter(v4.hybrid_policy.Strategy(cards, "dh", "hybrid"), None)
    if name == "dh-v3-selective":
        return Adapter(v4.Selective(cards, "dh", "selective"), None)
    if name == "dh-v4-manual":
        return Adapter(v4.RoutePolicy(cards, None, None, v4.Gate()), None)
    model = json.loads((PILOT / "diagnostics" / SCORERS[name]).read_text(encoding="utf-8"))
    scorer = rank_fit.make_scorer(model) if "weights" in model else v5.Conditional(model)
    return Adapter(v4.RoutePolicy(entry["cards"], None, scorer, v4.Gate()), scorer)

