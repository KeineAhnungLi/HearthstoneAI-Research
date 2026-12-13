from pathlib import Path
from collections import Counter
import hashlib
import json
import sys

import torch


C_ROOT = Path("local")
D_ROOT = Path("local")
FAMILIES = {
    "demonhunter": ("dh", "寻罪克瞎"),
    "deathknight": ("blood", "血 DK"),
    "mage": ("mage", "直伤法"),
    "shaman": ("shaman", "萨满"),
    "rogue": ("rogue", "硬币贼"),
}
D_DIRS = ("ranked-policies-1122", "burn-mage-v2", "retrain-3702-amber", "kaggle-portability-1212")


def candidates():
    for root in (C_ROOT, *(D_ROOT / subdir for subdir in D_DIRS)):
        yield from sorted(root.rglob("*.pt"))


def intermediate(path):
    name = path.name
    parts = path.parts
    if name == "latest.pt" or any(part in parts for part in ("pretraining", "kaggle-portability-1212")):
        return True
    if name.startswith("update-"):
        return name != "update-4.pt"
    if name.startswith("policy-"):
        return name not in ("policy-4096.pt", "policy-10016.pt", "policy-20032.pt", "policy-8.pt")
    return False


def digest_model(state, hero, cards):
    digest = hashlib.sha256()
    metadata = [state.get("model_config", state.get("config")), state["vocab"], hero, sorted(cards)]
    if "public" in state:
        metadata.append(state["public"])
    digest.update(json.dumps(metadata, sort_keys=True).encode())
    for name, weight in sorted(state["model"].items()):
        digest.update(name.encode())
        digest.update(weight.contiguous().view(-1).numpy().tobytes())
    return digest.hexdigest()[:12]


def label(path, deck):
    hero = deck["class_name"]
    lower = path.as_posix()
    base = FAMILIES[hero][1]
    if "ranked-policies-1122" in path.parts and (cohort := deck.get("rank_cohort")):
        return base + " " + {"top1000": "前1000", "legend": "传说", "all": "全样本"}[cohort]
    for part, text in {
        "coin-rogue-road": "硬币贼 R1",
        "coin-rogue-r2": "硬币贼 R2",
        "rogue-db8af6b1ec62": "旧版盗贼",
        "shaman-e222a8f1c58f": "旧版萨满",
        "mug-shaman": "法术萨 v1",
        "shaman/ppo.pt": "法术萨 PPO",
        "mage/ppo.pt": "直伤法 PPO",
        "burn-mage-443-runs": "直伤法 443",
        "burn-mage-v2": "直伤法 121 v2",
        "burn-mage-1120": "直伤法 121 旧版",
        "standard-families-1121/v2-deathknight": "血 DK v2",
        "standard-families-1121/v2-demonhunter": "寻罪克瞎 v2",
        "standard-families-1121/deathknight": "血 DK v1",
        "standard-families-1121/demonhunter": "寻罪克瞎 v1",
        "four-lanes-1202": "寻罪克瞎 PPO B 20032局",
        "standard-ai-release-1201/dh": "寻罪克瞎 PPO B 10016局",
        "standard-ai-release-1201/blood": "血 DK BC 发布版",
        "dh-next-1130/ppo-b": "寻罪克瞎 PPO B 10016局",
        "dh-tempo-1125/A.pt": "寻罪克瞎 节奏 A",
        "dh-tempo-1125/B.pt": "寻罪克瞎 节奏 B",
        "dh-tempo-1125/C.pt": "寻罪克瞎 节奏 C",
    }.items():
        if part in lower:
            return text
    source = next((str(path.relative_to(root).with_suffix("")).replace("\\", "/")
                   for root in (C_ROOT, D_ROOT) if path.is_relative_to(root)), path.stem)
    if path.name == "best.pt":
        source = "/".join(source.split("/")[:-2])
    return f"{base} {source}"


GENERAL_DECKS = {
    "mage": "legend/mage-5a9a08f21b53",
    "demonhunter": "all/demonhunter-33b9e1385a35",
    "deathknight": "legend/deathknight-55d4ff1e9e4f",
}


def load_runner(entry):
    if str(C_ROOT.parent) not in sys.path:
        sys.path.insert(0, str(C_ROOT.parent))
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


def deck_sources(path, state):
    deck = state.get("deck", {})
    if path.parent.name == "all-standard-shared":
        # The original specialist comparison declares these exact deck bindings.
        if "general-policy-1122" in path.parts:
            for part in GENERAL_DECKS.values():
                source = C_ROOT / "ranked-policies-1122/models" / part / "best.pt"
                yield torch.load(source, map_location="cpu", weights_only=True)["deck"], "legacy-shared", source
        else:
            # This variant was trained as the shared ancestor of this mage SFT.
            source = C_ROOT / "burn-mage-transfer-1123/sft/mage-5a9a08f21b53/best.pt"
            yield torch.load(source, map_location="cpu", weights_only=True)["deck"], "legacy-shared", source
    elif "dh-tempo-1125" in path.parts:
        yield deck, "legacy-tempo", None
    elif deck and state.get("supports_mulligan"):
        yield deck, None, None


def main():
    torch.set_num_threads(1)
    entries = {}
    queue = sorted(candidates(), key=lambda path: (
        "standard-ai-release-1201" not in path.parts,
        "general-policy-1122" not in path.parts,
        path.as_posix(),
    ))
    for path in queue:
        if intermediate(path):
            continue
        state = torch.load(path, map_location="cpu", weights_only=True)
        source = next(path.relative_to(root).as_posix() for root in (C_ROOT, D_ROOT) if path.is_relative_to(root))
        for deck, adapter, deck_source in deck_sources(path, state):
            hero = deck["class_name"]
            cards = [card["cardId"] for card in deck["cards"] for _ in range(card["count"])]
            if len(cards) != 30:
                raise ValueError(f"Expected 30 cards at {path}, found {len(cards)}")
            family, base = FAMILIES[hero]
            digest = digest_model(state, hero, cards)
            if digest in entries:
                continue
            entry = {
                "id": f"old-{family}-{digest}",
                "name": label(path, deck),
                "hero": hero,
                "cards": cards,
                "path": path.as_posix(),
                "family": family,
                "source": source,
                "note": "权重自带牌表，PolicyRunner 已预载验证。",
            }
            if adapter:
                entry["adapter"] = adapter
            if adapter == "legacy-tempo":
                entry["note"] = "使用原实验 TempoRunner，训练及评估均含换牌。"
            if adapter == "legacy-shared":
                entry["deck_source"] = deck_source.as_posix()
                if "general-policy-1122" in path.parts:
                    entry["name"] = f"通用策略 · {base}"
                    entry["note"] = "使用原专精比较试验的牌表，通过 PolicyRunner.for_deck 绑定。"
                else:
                    entry["name"] = "迁移前通用策略 · 直伤法"
                    entry["note"] = "使用该模型下游的直伤法 SFT 牌表，作为本次比赛的共享策略搭配。"
            runner = load_runner(entry)
            if Counter(cards) != {card["cardId"]: card["count"] for card in runner.deck["cards"]}:
                raise ValueError(f"Deck binding mismatch at {path}")
            entries[digest] = entry

    result = Path(__file__).with_suffix(".json")
    temp = result.with_suffix(".tmp")
    temp.write_text(json.dumps(list(entries.values()), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(result)
    print("ENTRIES", len(entries))


if __name__ == "__main__":
    main()
