"""Focused SoloStone bridge checks for the instant visible-state proof."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "math")]
from verify_burn_planner import BUILD, Probe, start, health
from tactics.instant import instant


class TempProbe(Probe):
    def __enter__(self):
        dotnet = BUILD / ".research/dotnet-10.0.402/dotnet.exe"
        self.process = subprocess.Popen(
            [str(dotnet), str(BUILD / "bridge/Bridge.dll")], cwd=ROOT / "temp",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return self


def check(bridge, name, hand, *, expected=True, reacts=False, seed=1119, **kwargs):
    session, obs = start(bridge, hand, seed=seed, **kwargs)
    result = instant(obs)
    if bool(result) != expected:
        print(name, result, [(x["id"], x["type"], repr(x.get("text")), x.get("spellpower"))
                             for x in obs["input"]["context"]["entities"]], flush=True)
    assert bool(result) == expected, name
    if not expected:
        return
    if reacts:
        assert result["line"][-1] == "结算后按实际结果重算", result
    print(name, result, flush=True)
    for _ in range(16):
        result = instant(obs)
        assert result, (name, health(session))
        idx = result["index"]
        assert obs["input"]["legal_mask"][idx]
        obs = session.step(obs["turn_layer"]["handles"][idx], include_delta=False)["next"]
        if health(session) == 0:
            return
    raise AssertionError(name)


def main():
    with TempProbe() as bridge:
        check(bridge, "held Spell Damage must precede damage", ["CATA_458", "TIME_855"],
              mana=7, enemy_health=4, power_used=True)
        check(bridge, "activate Seer via Flame", ["END_022", "CORE_SW_108", "EX1_277"],
              mana=3, enemy_health=5)
        check(bridge, "normal minion Spell Damage before multiple spells", ["CATA_EVENT_401", "EX1_277", "CATA_485"],
              mana=5, enemy_health=7, power_used=True)
        check(bridge, "burn away a Taunt before attacking", ["CORE_SW_108"],
              mana=1, enemy_health=4, friends=["CS2_182"], foes=[("CS2_179", {"45": 2})])
        check(bridge, "two missiles reach floor with a small defender", ["EX1_277", "EX1_277"],
              mana=2, enemy_health=5, foes=[("CS2_182", {"45": 1})])
        check(bridge, "missiles can all fail", ["EX1_277"],
              mana=1, enemy_health=2, foes=["CS2_182"], expected=False)
        check(bridge, "nonlethal Barrage still has favorable random result", ["TIME_855"],
              mana=3, enemy_health=4, foes=["CS2_182"], expected=False)
        check(bridge, "remove one random target then check the true face floor", ["TIME_855", "EX1_277"],
              mana=4, enemy_health=4, foes=[("CS2_182", {"45": 1})])
        for seed in (0, 1, 2):
            check(bridge, "react to the surviving Taunt after Sleet Storm", ["CATA_485"],
                  mana=3, enemy_health=6, friends=["CS2_182"], reacts=True, seed=seed,
                  foes=[("CS2_179", {"45": 1}), ("CS2_121", {"45": 1})])
        check(bridge, "reveal after secret prevents any certificate", ["CORE_CS2_029"],
              mana=4, enemy_health=6, enemy_secrets=["CORE_EX1_287"], expected=False)
        check(bridge, "available cost visible after Coin and merged Shatter", ["CATA_489t", "GAME_005", "CATA_489t2"],
              mana=3, enemy_health=6, power_used=True)
        check(bridge, "deterministically generated missiles turn into lethal", ["JAIL_312"],
              mana=5, enemy_health=9, power_used=True)
        check(bridge, "Waygate card origin is absent from the observation", ["JAIL_312", "TLC_364"],
              mana=4, enemy_health=9, power_used=True, expected=False)
        check(bridge, "inert Location while burning face", ["CORE_CS2_029"], friends=["BE_251"],
              mana=4, enemy_health=6)


if __name__ == "__main__":
    main()
