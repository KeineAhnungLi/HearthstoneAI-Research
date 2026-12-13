"""Adapter for the frozen DH neural baseline in the Swiss runner.

The historical route scorers require r302's masked, stateful plan_preview.
The exposing of a match seed, hidden state, or stock ai_turn_preview does
not provide an equivalent boundary.
"""


class NeuralBaseline:
    def choose(self, obs, proposal):
        index = proposal["action_index"]
        view = obs["input"]
        if not isinstance(index, int) or not 0 <= index < len(view["legal_actions"]):
            raise ValueError(f"Illegal DH baseline index: {index!r}")
        mask = view.get("legal_mask")
        if mask is not None and not mask[index]:
            raise ValueError(f"Masked DH baseline index: {index}")
        return {"index": index, "reason": "frozen-ppo-b"}


def make(entry):
    if entry["id"] != "dh-ppo-b-20032" or entry.get("adapter") != "bc":
        raise ValueError("Historical DH search requires the audited masked plan_preview bridge")
    return NeuralBaseline()
