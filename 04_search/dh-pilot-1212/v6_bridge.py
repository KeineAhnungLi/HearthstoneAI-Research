"""Isolated r302/V4 adapter. Build once before starting workers.

    python -B v6_bridge.py build
    python -B v6_bridge.py check

mark(b, state, knownPositions=None) opens ONE checkpoint on a normal action.
Positions are zero-based from the top, [seat1, seat2]. The caller is responsible
for tracking knowledge and excluding ambiguous histories. Omission means that
neither player has any known positions. Only a load() clone can be played until
restore(b), including after branch failures. The digest fields are for the
experiment ledger only. Never pass the envelope to a policy.
"""
import json
import os
import shutil
import subprocess

from pilot_entry import HERE, RUNTIME
from hybrid_build import edit
from v4_fair import TARGET as SOURCE, BIN as BASE, sha

D = HERE / "diagnostics/rank_v6"
BUILD = D / "build"
BIN = BUILD / "bin/Release/net10.0/Bridge.dll"


def mark(b, s, knownPositions=None):
    command = dict(command="v6_mark", revision=s["revision"])
    if knownPositions is not None:
        command["knownPositions"] = knownPositions
    return b.send(command)


def load(b, deckSeed, futureSeed):
    return b.send(dict(command="v6_load", deckSeed=deckSeed, futureSeed=futureSeed))


def restore(b):
    return b.send(dict(command="v6_restore"))


def finish(b):
    return b.send(dict(command="v6_finish"))


def build():
    if BIN.exists():
        raise FileExistsError(f"Refusing to overwrite an adapter in use: {BIN}")
    BUILD.mkdir(parents=True, exist_ok=True)
    text = (SOURCE / "EngineProtocol.cs").read_text(encoding="utf-8")
    text = edit(text, 'if(command=="q04_freeze")result=FreezeDK();', '''
                V6Allow(command);
                if(command=="v6_mark")result=V6Mark(r);
                else if(command=="v6_load")result=V6Load(r);
                else if(command=="v6_restore")result=V6Restore();
                else if(command=="v6_finish")result=V6Finish();
                else if(command=="q04_freeze")result=FreezeDK();''')
    (BUILD / "EngineProtocol.cs").write_text(text, encoding="utf-8")
    for name in ("Bridge.csproj", "NuGet.Config"):
        shutil.copyfile(SOURCE / name, BUILD / name)
    shutil.copyfile(HERE / "v6_bridge.cs", BUILD / "V6Bridge.cs")
    env = os.environ.copy()
    for key in ("DOTNET_CLI_HOME", "TEMP", "TMP", "TMPDIR", "NUGET_PACKAGES",
                "NUGET_HTTP_CACHE_PATH", "APPDATA", "LOCALAPPDATA"):
        env[key] = str(HERE / "temp")
    env.update(DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1",
               DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1")
    subprocess.run(["dotnet", "build", str(BUILD / "Bridge.csproj"), "-c", "Release",
                    "--disable-build-servers", "--nologo", "-v:q", "-p:NuGetAudit=false",
                    "-p:RestoreConfigFile=" + str(BUILD / "NuGet.Config")],
                   cwd=BUILD, env=env, check=True)
    for name in ("HsSim.dll", "SabberStoneCore.dll"):
        if not (sha(BIN.parent / name) == sha(RUNTIME / "bridge" / name) == sha(BASE.parent / name)):
            raise ValueError(f"Changed dependency {name}")
    print("V6 adapter", sha(BIN))


def check():
    """A single independent sanity fixture. Never reads the saved training arenas."""
    from pilot_entry import load_pilot
    from tempo_search import digest, public
    import turn_diagnostic as sim
    models, _, backend = load_pilot()
    from play_burn_mage import deck_spec
    sim.DLL = BIN
    decks = [deck_spec(models["dh"])[0]] * 2
    seed, deck_seed, effect_seed = 12241001, 12242001, 12243001
    with sim.quiet_bridge(backend.DOTNET) as b:
        def start():
            state = b.send(dict(command="new", seed=seed, decks=decks))
            for _ in range(2):
                view = public(b, state)
                if view["context"]["phase"] != "mulligan":
                    raise ValueError("Expected mulligan")
                index = next(i for i, a in enumerate(view["legal_actions"]) if not a["selected"])
                state = b.send(dict(command="act", revision=state["revision"], index=index))
            return state

        state = start()
        first = public(b, state)
        root = mark(b, state)

        def verify(env):
            if (env["counts"] != root["counts"] or env["inventoryDigest"] != root["inventoryDigest"]
                    or public(b, env["state"]) != first):
                raise ValueError("Public digest, menus or deck inventory changed")

        verify(root)
        a = load(b, deck_seed, effect_seed)
        verify(a)
        run = finish(b)
        repeat = load(b, deck_seed, effect_seed)
        verify(repeat)
        if repeat["deckDigest"] != a["deckDigest"] or finish(b) != run or not run["completed"]:
            raise ValueError("Branch did not reproduce")
        rng_only = load(b, deck_seed, effect_seed + 1)
        verify(rng_only)
        changed = load(b, deck_seed + 1, effect_seed)
        verify(changed)
        if (rng_only["deckDigest"] != a["deckDigest"] or
                any(x == y for x, y in zip(changed["deckDigests"], a["deckDigests"]))):
            raise ValueError("Non-independent sampling")
        resumed = restore(b)
        verify(resumed)
        if root["deckDigest"] != resumed["deckDigest"]:
            raise ValueError("Source order changed")
        positions = [list(range(root["counts"][0])), [0, root["counts"][1] - 1]]
        locked = mark(b, resumed["state"], positions)
        test = load(b, deck_seed, effect_seed)
        verify(test)
        if (locked["deckDigests"][0] != test["deckDigests"][0]
                or locked["deckDigests"][1] == test["deckDigests"][1]):
            raise ValueError("Position test invalid")
        verify(restore(b))
        original_finish = finish(b)
        unmarked = start()
        if (public(b, unmarked) != first or original_finish != finish(b)
                or not original_finish["completed"]):
            raise ValueError("Resumed original differs from untouched control")
        result = dict(seed=seed, deck_seed=deck_seed, future_seed=effect_seed,
                      adapter=sha(BIN), base=sha(BASE), root=digest(first), counts=root["counts"],
                      inventory=root["inventoryDigest"], initial_order=root["deckDigest"],
                      sample_order=a["deckDigest"], changed_order=changed["deckDigest"],
                      locked=locked["lockedCounts"], reference_actions=run["actions"],
                      control_actions=original_finish["actions"], commands_equal=True,
                      visible_unchanged=True, fixed_positions=True, control_equal=True)
    (D / "bridge_check.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["build"]:
        build()
    elif sys.argv[1:] == ["check"]:
        check()
    else:
        raise SystemExit("Usage: python -B v6_bridge.py build|check")
