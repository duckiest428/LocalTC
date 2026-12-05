"""The language-model interface the ATC core uses, and a backend that replays recorded answers.

The core never talks HTTP: ``localtc.llm.ollama`` implements ``LlmBackend`` for a live
model. Every call is identified by a ``key`` over everything that shapes the answer, so a
replayed session gets the recorded response back without running a model.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from localtc.sim_api import LlmExchange


@dataclass(frozen=True)
class LlmRequest:
    purpose: str  # "understand" or "phrase"
    system: str
    messages: tuple[tuple[str, str], ...]  # (role, content): few-shot turns, then the real question last
    schema: dict[str, Any]  # JSON schema the answer must follow
    max_tokens: int = 200
    # More of the flight than a small local model can take: given to cloud models only (``localtc.llm.cloud``).
    context: str = ""
    # Who's talking (the controller's manner, ``atc_core.personality``): how to say it, never what. Not in the key:
    # it follows from the station, which the prompt names, so a replay finds the answer the same.
    persona: str = ""

    @property
    def prompt(self) -> str:
        """The final user message: the part that changes from call to call."""
        return self.messages[-1][1]

    def key(self, model: str) -> str:
        parts = [model, self.purpose, self.system, self.messages, self.schema] + ([self.context] if self.context else [])
        blob = json.dumps(parts, sort_keys=True)
        return hashlib.sha1(blob.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class LlmReply:
    text: str | None  # None: no answer (timeout, error, no recording)
    latency_ms: float = 0.0
    error: str = ""  # "timeout", "error: ...", "recorded_miss"


# Generous: a slow model's calls vary (3 to 9 s on a CPU beside the sim), and one cut off is a worse answer than one
# a few seconds later ("more leniency on the time because of a slow model! have more leniency than less").
PACE_FACTOR = 4.0  # ATC waits up to this many times the model's usual answer time on this PC
MIN_WAIT_S = 6.0  # ... never less than this, however quick it is
BUDGET_FACTOR = 2.0  # ... and all of a transmission's tries this many times one's wait
PATIENCE_FACTOR, PATIENCE_MAX_S = 6.0, 60.0  # after "stand by": this many times its pace, at most this


def patience(backend: object, patience_s: float) -> float:
    """The one long try after "stand by": the setting's, or longer for a model slower on this PC (its ``pace_s``)."""
    pace = getattr(backend, "pace_s", None)
    return max(patience_s, min(PATIENCE_FACTOR * pace, PATIENCE_MAX_S)) if pace else patience_s


def waits(backend: object, timeout_s: float, budget_s: float, patience_s: float) -> tuple[float, float]:
    """How long to wait for one call, and for all of a transmission's tries: from how long the model takes on this PC
    while flying (its ``pace_s``, measured at the warm-up and kept up to date), shorter for a quick one and longer for
    a slow one, never past its ``patience``; the defaults until that's known. A fixed wait shorter than the model's
    usual time only ever times out, and a long one on a quick PC keeps the pilot waiting for a model that's stuck."""
    pace = getattr(backend, "pace_s", None)
    if pace:
        timeout_s = max(MIN_WAIT_S, min(PACE_FACTOR * pace, patience(backend, patience_s)))
        budget_s = timeout_s * BUDGET_FACTOR
    return timeout_s, max(budget_s, timeout_s)


class LlmBackend(Protocol):
    model: str

    def complete(self, request: LlmRequest, *, timeout_s: float) -> LlmReply: ...


@dataclass
class RecordedBackend:
    """Answers from a recording's ``LlmExchange`` events, in the order they were recorded per key."""

    model: str = "recorded"
    responses: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    @classmethod
    def from_events(cls, events: Iterable[Any]) -> "RecordedBackend":
        backend = cls()
        for event in events:
            if isinstance(event, LlmExchange) and event.outcome not in ("timeout", "error", "recorded_miss"):
                backend.model = event.model
                backend.responses[event.key].append(event.response)
        return backend

    def __len__(self) -> int:
        return sum(len(v) for v in self.responses.values())

    def complete(self, request: LlmRequest, *, timeout_s: float) -> LlmReply:
        queue = self.responses.get(request.key(self.model))
        if not queue:
            # The prompt changed since recording (new code, different state): behave like a timeout.
            return LlmReply(None, error="recorded_miss")
        return LlmReply(queue.pop(0))
