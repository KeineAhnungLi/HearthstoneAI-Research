"""Swiss tournament adapter for the frozen December 13 Druid policies.

Supply a deterministic, visible preview and the shared policy runner to choose.
Call observe(obs, index) after committing a move so the planner can track skills.
"""

from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

FROZEN = Path(__file__).resolve().parent.parent / "druid-1213/search-dh/next/files"
MODULES = ("arena", "ai_contract", "limited", "improved", "frontier", "finish", "treant", "strategy")
VARIANTS = {
    "dr-druid-guard": ("limited", "Limited", "guard"),
    "dr-druid-search-v1": ("limited", "Limited", "search"),
    "dr-druid-search-v2": ("improved", "Limited", "search"),
    "dr-druid-search-mull": ("strategy", "Planner", "mull"),
    "dr-druid-planner": ("strategy", "Planner", "search"),
}


@lru_cache(maxsize=1)
def _load():
    # Original files use sibling absolute imports. Restore the tournament's
    # modules after resolving those imports against the frozen bundle.
    previous = {name: sys.modules.get(name) for name in MODULES}
    loaded = {}
    try:
        for name in MODULES:
            spec = spec_from_file_location(f"_swiss_druid_{name}", FROZEN / f"{name}.py")
            module = module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            loaded[name] = module
    finally:
        for name, module in previous.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    return loaded


def preview_for(bridge, state, known):
    """Make a preview function that never restores opponent hidden cards."""
    custom = {
        (player["entity"], card["entity"], card.get("name"), card.get("text"))
        for player in state["players"]
        for card in player["field"]
        if card and card.get("id") == "JAIL_EVENT_100t"
    }
    return _load()["improved"].make_preview(
        bridge, state["revision"], state["turn"], state["current"], known, custom
    )


class DruidAdapter:
    def __init__(self, policy):
        self.policy = policy
        self.step = 0

    def choose(self, obs, proposal, *, preview=None, runner=None):
        if preview is None or runner is None:
            raise ValueError("Druid search requires a strict visible preview and policy runner")
        view = obs["input"]
        self.step += 1
        previous = len(self.policy.entries)
        before = self.policy.count["nodes"]
        index = self.policy.decide(view, proposal, runner, preview, self.step)
        if not view["legal_mask"][index]:
            raise ValueError(f"Druid search returned an illegal action: {index}")
        result = {
            "index": index,
            "reason": "model",
            "nodes": self.policy.count["nodes"] - before,
        }
        if len(self.policy.entries) > previous:
            event = self.policy.entries[-1]
            reason = event["reason"]
            result["reason"] = reason if reason.isascii() else "druid_planner"
            if not reason.isascii():
                result["detail"] = reason
        return result

    def observe(self, obs, index):
        observer = getattr(self.policy, "observe", None)
        if observer is not None:
            observer(obs["input"], index)


def make(entry):
    module, policy, arm = VARIANTS[entry["id"]]
    return DruidAdapter(getattr(_load()[module], policy)(arm))
