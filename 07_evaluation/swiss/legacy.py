from pathlib import Path
from collections import Counter
import hashlib
import json
import sys

import torch


def load_runner(entry):
    from deck_policy import PolicyRunner

    adapter = entry.get("adapter")
    if adapter == "legacy-tempo":
        from dh_tempo import TempoRunner

        runner = TempoRunner(entry["path"])
        runner.supports_mulligan = True
        return runner

    runner = PolicyRunner(entry["path"])
    if adapter == "legacy-shared":
        deck = torch.load(entry["deck_source"], map_location="cpu", weights_only=True)["deck"]
        return runner.for_deck(deck)
    return runner


