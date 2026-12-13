"""SoloStone Bridge with checked recovery of a seeded PPO game after a preview crash.

The journal keeps the engine's original JSON replies by reference, for the current game
only. Recovery compares every state including ordered actions, both hands, secrets and
choices. The wire protocol exposes deck counts but not deck order, engine RNG cursor
or internal trigger queues. Their reconstruction depends on deterministic replay with
the same binary and card pool. Journal data is never added to the policy observation.
"""
import copy
import json
import logging
import queue
import subprocess

from backend import Bridge as NativeBridge, DLL


_LOG = logging.getLogger(__name__)
_PREVIEWS = {"ai_guard", "ai_lethal"}
_READ_ONLY = {"state", "ai_state", "catalog", "save", "clone", "ai_turn_preview"}


class _ExitedDuringReply(RuntimeError):
    """The entire request was flushed, stdout closed, and the child actually exited."""

    def __init__(self, command, code):
        super().__init__(f"SoloStone exited with code {code} while answering {command}")
        self.command = command
        self.code = code


class _WireBridge(NativeBridge):
    # NativeBridge.send discards the original reply and raises the same exception
    # type for timeouts and EOF. Keep the two distinct and retain the unmodified wire
    # witness without serializing the decoded state on every real action.
    def send(self, payload):
        command = payload["command"]
        if self.process.poll() is not None:
            raise RuntimeError(f"SoloStone had already exited before {command}")
        self.process.stdin.write(json.dumps(payload) + "\n")
        self.process.stdin.flush()
        try:
            line = self.responses.get(timeout=self.timeout)
        except queue.Empty as exc:
            self.close()
            raise RuntimeError(f"SoloStone timed out on {command}") from exc
        if line is None:
            try:
                code = self.process.wait(timeout=2)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"SoloStone closed stdout while still running on {command}") from exc
            raise _ExitedDuringReply(command, code)
        result = json.loads(line)
        if not result.get("ok"):
            raise ValueError(result.get("error", "SoloStone command failed"))
        if command in ("new", "act"):
            self.last_commit_reply = line
        return result["state"]


def _logical(result, offset):
    # Snapshots returned as preview results have the authoritative root revision.
    # Their handles must stay in the same namespace even across process restarts.
    if offset and isinstance(result, dict):
        if "revision" in result:
            result["revision"] += offset
        if isinstance(result.get("state"), dict) and "revision" in result["state"]:
            result["state"]["revision"] += offset
    return result


def _request(payload, offset):
    if offset and "revision" in payload:
        return dict(payload, revision=payload["revision"] - offset)
    return payload


class Bridge:
    """Drop-in send/close API for single-worker local PPO games started with new."""

    def __init__(self, dll=DLL, timeout=40):
        self._dll = dll
        self._timeout = timeout
        self._engine = _WireBridge(dll, timeout)
        self._offset = 0
        self._journal = []
        self._revision = None
        self._suppressed = set()
        self.preview_recoveries = []   # Current game only, metadata safe for receipts.

    def close(self):
        self._engine.close()
        self._journal.clear()

    def _recover(self, failure, probe):
        seed = self._journal[0][0]["seed"]
        commits = len(self._journal) - 1
        self._engine.close()
        replacement = None
        step = 0
        try:
            replacement = _WireBridge(self._dll, self._timeout)
            for step, (payload, original_line, original_offset) in enumerate(self._journal):
                expected = _logical(json.loads(original_line)["state"], original_offset)
                if step == 0:
                    actual = replacement.send(payload)
                    offset = expected["revision"] - actual["revision"]
                    first_revision = expected["revision"]
                else:
                    if payload["revision"] != first_revision + step - 1:
                        raise RuntimeError("noncontiguous recorded act revisions")
                    actual = replacement.send(_request(payload, offset))
                actual = _logical(actual, offset)
                if (actual["revision"] != first_revision + step or actual["seed"] != seed
                        or actual.get("faulted") is not False or not isinstance(actual["actions"], list)):
                    raise RuntimeError("invalid replay revision, seed, fault flag or legal actions")
                if actual != expected:
                    keys = sorted(k for k in actual.keys() | expected.keys()
                                  if k not in actual or k not in expected or actual[k] != expected[k])
                    raise RuntimeError(f"replayed state differs in {', '.join(keys)}")
            if actual["revision"] != self._revision or actual["revision"] - first_revision != commits:
                raise RuntimeError("final authoritative revision or submission count changed")
        except Exception as exc:
            if replacement is not None:
                replacement.close()
            self._journal.clear()
            # Lethal search handles ValueError as an ordinary failed probe. A broken
            # authoritative replay must instead abort the game and its training data.
            raise RuntimeError(f"SoloStone recovery failed for {failure.command}, seed {seed}, "
                               f"committed step {step}/{commits}: {exc}") from exc
        self._engine = replacement
        self._offset = offset
        self._suppressed.add(failure.command)
        info = dict(seed=seed, revision=self._revision, committed_actions=commits,
                    command=failure.command, exit_code=failure.code)
        if "path" in probe:
            info["path"] = list(probe["path"])
        self.preview_recoveries.append(info)
        _LOG.warning("Recovered exited SoloStone preview %s", json.dumps(info))

    @staticmethod
    def _unavailable(command):
        status = "unknown" if command == "ai_guard" else "blocked"
        return {"status": status, "reason": "preview_process_exit"}

    def send(self, payload):
        command = payload["command"]
        if command == "new":
            self.preview_recoveries.clear()
        if command not in _PREVIEWS | _READ_ONLY | {"act"}:
            # load, observed restores, forks and future mutating commands do not
            # have a verified new+act history. Forward them without recovery.
            self._journal.clear()
            self._suppressed.clear()
        current_probe = (command in _PREVIEWS and bool(self._journal)
                         and payload.get("revision", self._revision) == self._revision)
        if current_probe and command in self._suppressed and self._engine.process.poll() is None:
            return self._unavailable(command)
        try:
            result = self._engine.send(_request(payload, self._offset))
        except _ExitedDuringReply as exc:
            if not current_probe or exc.command != command:
                self._journal.clear()
                raise
            self._recover(exc, payload)
            return self._unavailable(command)
        except Exception:
            if command == "act":
                self._journal.clear()
                self._suppressed.clear()
            raise
        result = _logical(result, self._offset)
        if command == "new" or (command == "act" and self._journal):
            if command == "act" and (payload["revision"] != self._revision
                                     or result["revision"] != self._revision + 1):
                self._journal.clear()
                raise RuntimeError("SoloStone acknowledged an unexpected act revision")
            self._revision = result["revision"]
            self._journal.append((copy.deepcopy(payload), self._engine.last_commit_reply, self._offset))
            self._suppressed.clear()
        return result
