"""Strict, actor-visible Watfin projection for real steps. No build at import.

One-time setup: python -B v4_fair.py build
Pre-handoff check: python -B v4_fair.py check
"""
import hashlib
import json
import os
import re
import shutil
import subprocess

from pilot_entry import HERE, RUNTIME, load_pilot
from hybrid_build import TARGET as ORIGINAL, edit
from hybrid_proof import digest, match, public, token

OUT = HERE / "diagnostics/rank_v4"
TARGET = OUT / "build"
BIN = TARGET / "bin/Release/net10.0/Bridge.dll"
ROOT_BIN = BIN
FORKS = HERE / "diagnostics/turnrank/forks"
WATFIN = "JAIL_EVENT_100t"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    """Extend only PlanGuard. The shared v3 adapter and saves are read-only."""
    if BIN.exists():
        raise FileExistsError(f"Refusing a live rebuild of {BIN}")
    TARGET.mkdir(parents=True, exist_ok=True)
    source = (ORIGINAL / "EngineProtocol.cs").read_text(encoding="utf-8")
    source = edit(source, 'if(path.Length is <1 or >16)throw new ArgumentException("Turn preview requires 1–16 actions");',
                  'if(path.Length>16)throw new ArgumentException("Plan preview requires 0–16 actions");')
    (TARGET / "EngineProtocol.cs").write_text(source, encoding="utf-8")
    for filename in ("Bridge.csproj", "NuGet.Config"):
        shutil.copyfile(ORIGINAL / filename, TARGET / filename)
    env = os.environ.copy()
    for key in ("DOTNET_CLI_HOME","TEMP","TMP","TMPDIR","NUGET_PACKAGES","NUGET_HTTP_CACHE_PATH","APPDATA","LOCALAPPDATA"):
        env[key] = str(HERE / "temp")
    env.update(DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1", DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1")
    subprocess.run(["dotnet", "build", str(TARGET / "Bridge.csproj"), "-c", "Release",
                    "--disable-build-servers", "--nologo", "-v:q", "-p:NuGetAudit=false",
                    "-p:RestoreConfigFile=" + str(TARGET / "NuGet.Config")], cwd=TARGET, env=env, check=True)
    for name in ("HsSim.dll", "SabberStoneCore.dll"):
        if sha(BIN.parent / name) != sha(RUNTIME / "bridge" / name):
            raise ValueError(f"Changed dependency {name}")
    print("Adapter", sha(BIN))


def stage_save(save_id):
    """Copy a named frozen fixture only for the check. Never overwrite a save."""
    if not re.fullmatch("[0-9a-f]{32}", save_id):
        raise ValueError("Invalid save id")
    src = ORIGINAL.parent / "local/saves" / (save_id + ".hss.json")
    dst = OUT / "local/saves" / src.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        with src.open("rb") as reader, dst.open("xb") as writer:
            shutil.copyfileobj(reader, writer)
    if sha(src) != sha(dst):
        raise ValueError("Mismatched save copy")


def _mask_pending(view, pending):
    # Pending Watfin offers must remain a test of *visible* card faces.
    # Do not indicate which of the candidate IDs the adapter redacted.
    if pending:
        for card in view["context"]["entities"]:
            if card["zone"] == "offer":
                card["id"] = "VISIBLE_OFFER"


def fair_public(b, s):
    """Project a live state to the same aliases as the masked turn planner.

    First use the ordinary strict match for archived roots. Call this on actual
    steps only. Preview inputs already use the masked, cloned card definitions.
    No revision, deck order, raw entity ID, or future data leave this helper.
    """
    actual = public(b, s)
    entities = actual["context"]["entities"]
    pending = any(c.get("id") == WATFIN and c["zone"] == "offer" for c in entities)
    if not any(c.get("id") == WATFIN and c["zone"] in ("field", "hand") for c in entities):
        _mask_pending(actual, pending)
        return actual
    reply = b.send(dict(command="plan_preview", revision=s["revision"], path=[], randomChoices=[]))
    if reply.get("status") != "progress" or reply.get("randomConsumed") != 0:
        raise ValueError("Unverified empty projection: " + str(reply.get("reason", reply.get("status"))))
    projected = public(b, reply["state"])
    copies = projected["context"]["entities"]
    if len(entities) != len(copies):
        raise ValueError("Entity count changed during projection")

    # A ref, its position, and every visible field must agree. A printed name
    # or a pair of matching stats alone is never a sufficient identity key.
    actor = next(p for p in s["players"] if p["entity"] == s["current"])
    aliases = {}
    for before, after in zip(entities, copies):
        if before == after:
            continue
        if (before.get("id") != WATFIN or not before.get("identityKnown")
                or before["zone"] not in ("hand", "field", "offer")
                or (before["zone"] != "field" and before["owner"] != "self")
                or not after.get("id") or after["id"] == WATFIN
                or {**before, "id": after["id"]} != after):
            raise ValueError("Non-Watfin change in zero-action projection")
        if before["owner"] == "self" and before["zone"] in ("hand", "field"):
            source = actor[before["zone"]][before["position"]]
            key = source["entity"]
            if key in aliases or source["id"] != WATFIN:
                raise ValueError("Ambiguous alias for selected Watfin card")
            aliases[key] = after["id"]
        before["id"] = after["id"]
    if actual != projected:
        raise ValueError("Zero-action projection changed actions, history, or player state")

    # A real play/attack appends the engine template ID, while a planned
    # action appends its projected card ID. Rewrite only that public event
    # in this throwaway view. Dead or otherwise unobservable sources do not
    # qualify. Opaque entity handles only join the actor's own visible cards.
    history = projected["context"]["history"]
    events = [e for e in s.get("events", []) if e.get("kind") in ("play", "attack", "power", "end")][-30:]
    if len(history) != len(events):
        raise ValueError("Inconsistent public event count")
    for row, event in zip(history, events):
        if not (row.get("card") == WATFIN and row["kind"] in ("play", "attack")
                and row["side"] == "self" and row["turn"] == s["turn"]):
            continue
        if (event.get("player") != s["current"] or event.get("kind") != row["kind"]
                or event.get("turn") != row["turn"] or event.get("card") != WATFIN):
            raise ValueError("Inconsistent visible source event")
        if event.get("source") in aliases:
            row["card"] = aliases[event["source"]]
    _mask_pending(projected, pending)
    return projected


def _probe(b, r, k, future):
    from rank_data import step, owner
    path = r["paths"][k]
    raw = b.send(dict(command="ai_rollout_load", saveId=r["saveId"], futureSeed=future))
    actions = path["actions"] + [[path["end_key"], path["stop_key"], "END"]]
    outcome = dict(which=k, future=future, aligned=[], event_aligned=[], ordered=[], labels=[])
    for pos, record in enumerate(actions):
        if owner(raw) != r["seat"] - 1 or raw["turn"] != r["turn"]:
            raise ValueError("Unexpected turn change")
        original = public(b, raw)
        if not pos and digest(original) != r["root"]:
            raise ValueError("Different initial state")
        view = original
        index = match(view, record)
        if index is None and pos:
            view = fair_public(b, raw)
            if original["legal_actions"] != view["legal_actions"]:
                raise ValueError("Legal action set changed")
            index = match(view, record)
            outcome["aligned"].append(pos)
            if original["context"]["history"] != view["context"]["history"]:
                outcome["event_aligned"].append(pos)
        if index is None or digest(view) != record[0]:
            raise ValueError(f"Action or digest mismatch at {pos}")
        if view["legal_actions"][index]["key"] != record[1]:
            raise ValueError("Wrong key")
        if pos == len(path["actions"]):
            if view["legal_actions"][index]["kind"] != "end_turn":
                raise ValueError("Stop key was not END")
            outcome.update(stop=index, end_digest=record[0])
            return outcome  # Explicitly do not send END to the engine.
        label = token(view, index)
        if label != record[2] or index != path["path"][pos]:
            raise ValueError(f"Different label or action index at {pos}")
        outcome["ordered"].append(index)
        outcome["labels"].append(label)
        raw = step(b, raw, index)
    raise ValueError("Missing stop")


def check():
    """Check all original action labels, full public digests, and pre-END state."""
    import turn_diagnostic as sim
    _, _, backend = load_pilot()
    sim.DLL = BIN
    files = sorted(FORKS.glob("*.fault"))
    if len(files) != 12:
        raise ValueError("Expected the original 12 faults")
    cases, errors = [], []
    with sim.quiet_bridge(backend.DOTNET) as b:
        for file in files:
            r = json.loads(file.with_suffix(".json").read_text(encoding="utf-8"))
            stage_save(r["saveId"])
            case = dict(seed=r["seed"], split=r["split"], root=r["root"],
                        original_error=json.loads(file.read_text(encoding="utf-8"))["error"], checks=[])
            cases.append(case)
            for future in r["futures"]:
                for k in (0, 1):
                    try:
                        case["checks"].append(_probe(b, r, k, future))
                    except Exception as exc:
                        errors.append(dict(seed=r["seed"], future=future, which=k, error=str(exc)))
            print(file.stem, len(case["checks"]), "ok", flush=True)
    successes = [row for case in cases for row in case["checks"]]
    totals = dict(saves=len(files), routes=len(files)*2, attempts=len(successes)+len(errors),
                  pre_end_verified=len(successes), action_labels=sum(len(t["labels"]) for t in successes),
                  alias_projections=sum(len(t["aligned"]) for t in successes),
                  history_projections=sum(len(t["event_aligned"]) for t in successes),
                  handoffs=0, terminal_labels=0, failures=len(errors))
    report = dict(totals=totals, checks="Original index, text, unique action key, full public digest including END. No handoff.",
                  adapter_sha256=sha(BIN), source_sha256=sha(HERE / "v4_fair.py"), errors=errors, cases=cases)
    tmp = HERE / "temp" / ("fair_check_" + str(os.getpid()) + ".json")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, OUT / "fair_check.json")
    print(totals, errors[:2])
    if errors or len(successes) != 96:
        raise SystemExit(1)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["build"]:
        build()
    elif sys.argv[1:] == ["check"]:
        check()
    else:
        raise SystemExit("Usage: python -B v4_fair.py build|check")
