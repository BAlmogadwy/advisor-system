"""One OpenAI-compatible client, two configured backends.

The adviser has always spoken to an OpenAI-compatible `/chat/completions`
endpoint. Which endpoint that is — a local LM Studio server, or Alibaba Cloud
Model Studio — is a matter of CONFIGURATION, not of code. Returning to local is
`LLM_BACKEND=local` and a restart: no rollback, no prompt fork, no tool-registry
fork, no branch change.

WHAT IS DELIBERATELY NOT HERE

  * **No provider fallback, in either direction.** An Alibaba failure never
    silently reaches for the local server, and a local failure never reaches for
    a paid API. A backend that cannot answer fails as itself. The adviser's
    existing same-provider recovery paths — tools rejected, so answer without
    them — are untouched, because they never leave the configured backend.
  * **No model discovery on a remote backend.** The local client may ask the
    server what is loaded, because that is a machine the operator owns. A remote
    model is named explicitly or the configuration is refused; discovering one
    means paying for whichever model a workspace happens to list first.
  * **No `raw` on the results.** It carried the entire provider response —
    including `reasoning_content` — into every caller, and nothing read it.
    Removed rather than sanitised: a field with no consumer is a leak with no
    benefit.

ERROR SHAPE

The neutral names are the real classes; the `LocalLLM*` names are ALIASES, not
subclasses. That distinction matters: the agent loop catches
`except LocalLLMBadRequest`, and a compatibility subclass whose parent is what
actually gets raised would silently stop catching.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)


# ── errors ───────────────────────────────────────────────────────


class LLMError(RuntimeError):
    """Base error for LLM integration failures."""


class LLMConfigError(LLMError):
    """The configured endpoint is unsafe, incomplete or invalid."""


class LLMAuthenticationError(LLMConfigError):
    """The provider rejected the credentials (401/403).

    A CONFIG error, not an availability one, and that is a behavioural choice:
    the adviser's degradation paths catch `LLMUnavailable` so a flaky endpoint
    still produces an answer. A rejected key will be rejected again next second,
    so degrading merely hides it. It propagates.
    """


class LLMUnavailable(LLMError):
    """The endpoint could not be reached, or could not produce a usable turn."""


class LLMBadRequest(LLMUnavailable):
    """The provider rejected the request payload (HTTP 400).

    Subclasses `LLMUnavailable` so existing `except` blocks keep working; the
    agent loop catches this specifically to fall back to the plain no-tools chat
    path when a model rejects `tools`.
    """


class LLMRateLimited(LLMUnavailable):
    """429. Retried within bounds, honouring `Retry-After` when it is sane."""


class LLMTimeout(LLMUnavailable):
    """The request exceeded its timeout after the permitted retries."""


class LLMInvalidResponse(LLMUnavailable):
    """A 200 that carries no usable turn — no content and no tool calls."""


class LLMPrivacyError(LLMError):
    """A remote request was about to carry data with no approved projection.

    Raised BEFORE serialisation. Fails closed by construction: an unknown tool
    result has no allowlist, so it cannot be sent by accident merely because
    nobody thought to blacklist its keys.
    """


#: Aliases, not subclasses — see the module docstring.
LocalLLMError = LLMError
LocalLLMConfigError = LLMConfigError
LocalLLMUnavailable = LLMUnavailable
LocalLLMBadRequest = LLMBadRequest


# ── results ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class ChatResult:
    content: str
    model: str
    usage: dict[str, Any]
    # Provider-returned deployment/version fingerprint only. Blank when the
    # compatible endpoint does not expose one; the client never manufactures it
    # from the requested model alias.
    model_revision: str = ""


@dataclass(frozen=True)
class ToolCallRequest:
    """One function call requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str


@dataclass(frozen=True)
class ToolChatResult:
    """Result of a tool-enabled chat turn.

    `content` may legitimately be empty when the model requested tool calls
    instead of answering. `assistant_message` is the verbatim assistant message
    dict so the caller can append it to the running conversation before adding
    `role:"tool"` results.
    """

    content: str
    tool_calls: tuple[ToolCallRequest, ...]
    model: str
    usage: dict[str, Any]
    assistant_message: dict[str, Any]
    model_revision: str = ""


def _provider_model_revision(payload: dict[str, Any]) -> str:
    """Return an actual provider revision/fingerprint when one was supplied.

    OpenAI-compatible services do not agree on the response key. These three are
    all explicit response metadata; the requested model name is intentionally not
    a fallback because an alias such as ``qwen3.7-plus`` is not a revision.
    """

    for key in ("model_revision", "model_version", "system_fingerprint"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


@dataclass
class UsageTotals:
    """Tokens across EVERY provider call in one adviser answer.

    The loop used to overwrite `usage` with the latest turn, so a question that
    took three tool-selection calls and a final answer reported the cost of the
    final call alone. That is not a cost comparison, it is the last quarter of
    one.
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0

    def add(self, usage: dict[str, Any] | None) -> None:
        if not isinstance(usage, dict):
            return
        self.calls += 1
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        # Providers do not all send `total_tokens`; derive it rather than
        # reporting a zero that looks like a measurement.
        self.total_tokens += int(usage.get("total_tokens") or (prompt + completion))

    def as_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "provider_calls": self.calls,
        }


# ── configuration ────────────────────────────────────────────────

BACKEND_LOCAL = "local"
BACKEND_ALIBABA = "alibaba"
ALLOWED_BACKENDS = (BACKEND_LOCAL, BACKEND_ALIBABA)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

#: The FULL endpoint contract, not a suffix match.
#:
#: `*.aliyuncs.com` was the first version and it is far too broad: it accepts any
#: Alibaba-hosted service, including ones that are not Model Studio and buckets
#: that are not ours. A configuration mistake inside that space would still be a
#: working outbound channel, which is the thing the check exists to prevent.
#:
#: The workspace label is deliberately NOT hard-coded — a workspace id in source
#: is an identifier in git forever. The shape is enforced; the value comes from
#: configuration.
_ALIBABA_HOST_RE = re.compile(
    r"^(?P<workspace>[a-z0-9][a-z0-9-]{0,62})\.(?P<region>[a-z0-9-]+)\.maas\.aliyuncs\.com$"
)

#: Regions this deployment is permitted to reach. Singapore today; adding one is
#: a deliberate edit, not a wildcard.
ALLOWED_ALIBABA_REGIONS = frozenset({"ap-southeast-1"})

#: Model Studio's OpenAI-compatible path. The DashScope-native `/api/v1` speaks a
#: different protocol and would fail confusingly rather than safely.
_ALIBABA_REQUIRED_PATH = "/compatible-mode/v1"

#: Characters that must never appear in a credential. A newline in a key becomes
#: a header injection the moment it is written into an HTTP request.
_CONTROL_CHARS = frozenset(chr(c) for c in range(0x20)) | {chr(0x7F)}


@dataclass(frozen=True)
class LLMEndpointConfig:
    """Everything the client needs, and nothing about which product it serves.

    THE KEY IS EXCLUDED FROM THE REPR, and that is not decoration. A frozen
    dataclass prints every field by default, so `repr(config)` inside a pytest
    assertion diff, a `logger.debug("%s", config)`, or a traceback frame that
    happens to hold the config would print the bearer token in full. Nothing has
    to be careless for that to happen — the default behaviour is the leak.
    """

    backend: str
    provider: str
    base_url: str
    model: str
    timeout_seconds: float
    max_tokens: int
    max_retries: int
    api_key: str = field(default="", repr=False)
    enable_thinking: bool = False
    #: Local Qwen builds are fed a `<think></think>` prefill to suppress hidden
    #: reasoning. That is a property of the SERVER, not of the model name — a
    #: remote model called `qwen3.7-plus` would match the name heuristic and be
    #: sent a prefill no compatibility test has approved.
    supports_assistant_prefill: bool = True
    #: Remote backends never discover a model; see the module docstring.
    allow_model_discovery: bool = True
    #: Sent as top-level fields on remote requests.
    provider_options: dict[str, Any] = field(default_factory=dict)

    #: Diagnostics report this instead of a hostname.
    region: str = ""

    @property
    def is_remote(self) -> bool:
        """DERIVED, never supplied.

        This was a settable field, and a settable field is a field a caller can
        lie about. A valid Alibaba config with `is_remote=False` passed URL and
        key validation, then chose to FOLLOW REDIRECTS — reopening the
        bearer-token exposure the redirect work had just closed, from a value the
        security decision was reading straight off the caller.

        Anything that protects the institution must key on the backend NAME,
        which `endpoint_config` sets and nothing else can redefine into something
        harmless: redirects, privacy projection, live-request approval,
        diagnostics, prefill.
        """
        return str(self.backend or "").strip().lower() != BACKEND_LOCAL

    @property
    def allow_live_requests(self) -> bool:
        """Also derived, and read from settings at ACCESS time.

        A captured boolean goes stale, and a constructor argument is one more
        thing a caller can set. The deployment's answer is the only answer.
        """
        return not _requires_deployment_approval(self.backend)

    @property
    def endpoint_host(self) -> str:
        """SERVER-SIDE ONLY. Never put this in a health payload or a template.

        The first label of a Model Studio host IS the workspace identifier, so
        "hostname only" — which sounded like the safe half of a URL — discloses
        exactly the thing the rule was written to protect. Diagnostics report
        `region` instead.
        """
        return (urlparse(self.base_url).hostname or "").lower()


def _validate_api_key(api_key: str) -> None:
    """The key is OPAQUE. Presence and safety, never shape.

    An earlier version of this work looked at a real key, saw 117 characters with
    dots and underscores where it expected `sk-` + 32 hex, and called it
    suspicious. It authenticated perfectly: Model Studio's newer workspace keys
    begin `sk-ws` and are longer than the old ones. Asserting a provider's
    credential format is a guess about someone else's roadmap, and it fails
    closed on THEIR next change, not on a real problem.

    What is checked is what can actually hurt: a newline or control character in
    a credential becomes header injection the moment it is written into an HTTP
    request.
    """
    if not api_key:
        raise LLMConfigError("ALIBABA_LLM_API_KEY is required when LLM_BACKEND=alibaba.")
    if any(ch in _CONTROL_CHARS for ch in api_key):
        # The key itself is never quoted, here or anywhere.
        raise LLMConfigError(
            "ALIBABA_LLM_API_KEY contains a control character or newline; "
            "check for a wrapped or partially pasted value."
        )


def _validate_alibaba_url(base_url: str) -> str:
    """The whole endpoint contract. Returns the region.

    Every clause closes a way for a request to leave for somewhere unintended:

      * `https` only — a downgrade puts the bearer token on the wire in clear;
      * no userinfo — `https://user:pass@real-host@evil/` is a classic confusion;
      * port absent or 443 — an odd port on the right host is still an odd
        destination;
      * no query or fragment — nothing may be smuggled onto every request;
      * exactly one workspace label before an ALLOWED region, under
        `maas.aliyuncs.com` — the first version accepted any `*.aliyuncs.com`,
        which is every Alibaba-hosted service in the world;
      * the OpenAI-compatible path — DashScope's native `/api/v1` speaks a
        different protocol and would fail confusingly rather than safely.
    """
    parsed = urlparse(base_url)
    if parsed.scheme != "https":
        raise LLMConfigError("ALIBABA_LLM_BASE_URL must use https.")
    if parsed.username or parsed.password:
        raise LLMConfigError("ALIBABA_LLM_BASE_URL must not contain userinfo.")
    if parsed.query or parsed.fragment:
        raise LLMConfigError("ALIBABA_LLM_BASE_URL must not carry a query string or fragment.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise LLMConfigError("ALIBABA_LLM_BASE_URL has an invalid port.") from exc
    if port not in (None, 443):
        raise LLMConfigError("ALIBABA_LLM_BASE_URL must use the default https port.")

    host = (parsed.hostname or "").lower()
    match = _ALIBABA_HOST_RE.match(host)
    if not match:
        raise LLMConfigError(
            "ALIBABA_LLM_BASE_URL host must be "
            "<workspace>.<region>.maas.aliyuncs.com; "
            f"{host!r} does not match."
        )
    region = match.group("region")
    if region not in ALLOWED_ALIBABA_REGIONS:
        raise LLMConfigError(
            f"Alibaba region {region!r} is not permitted; "
            f"allowed: {', '.join(sorted(ALLOWED_ALIBABA_REGIONS))}."
        )

    path = (parsed.path or "").rstrip("/")
    if path != _ALIBABA_REQUIRED_PATH:
        raise LLMConfigError(
            f"ALIBABA_LLM_BASE_URL path must be {_ALIBABA_REQUIRED_PATH}; got {path or '/'!r}."
        )
    return region


def _flag(name: str, default: bool) -> bool:
    value = getattr(settings, name, default)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def configured_backend() -> str:
    backend = str(getattr(settings, "LLM_BACKEND", BACKEND_LOCAL) or BACKEND_LOCAL).strip().lower()
    if backend not in ALLOWED_BACKENDS:
        raise LLMConfigError(
            f"LLM_BACKEND must be one of {', '.join(ALLOWED_BACKENDS)}; got {backend!r}."
        )
    return backend


def _local_config() -> LLMEndpointConfig:
    base_url = str(getattr(settings, "LOCAL_LLM_BASE_URL", "http://localhost:1234/v1")).strip()
    if not base_url:
        raise LLMConfigError("LOCAL_LLM_BASE_URL is empty.")

    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise LLMConfigError("LOCAL_LLM_BASE_URL must be an absolute http(s) URL.")

    host = (parsed.hostname or "").lower()
    if host not in _LOCAL_HOSTS and not _flag("LOCAL_LLM_ALLOW_REMOTE", False):
        raise LLMConfigError("Local advisor only permits localhost LLM endpoints.")

    return LLMEndpointConfig(
        backend=BACKEND_LOCAL,
        provider="local",
        region="localhost",
        base_url=base_url.rstrip("/"),
        model=str(getattr(settings, "LOCAL_LLM_MODEL", "")).strip(),
        timeout_seconds=float(getattr(settings, "LOCAL_LLM_TIMEOUT_SECONDS", 120)),
        max_tokens=int(getattr(settings, "LOCAL_LLM_MAX_TOKENS", 1400)),
        # Unchanged from before this module existed: the local path retried
        # nothing, and making it retry would be a behaviour change smuggled in
        # under a provider addition.
        max_retries=0,
        supports_assistant_prefill=True,
        allow_model_discovery=True,
    )


def _alibaba_config() -> LLMEndpointConfig:
    base_url = str(getattr(settings, "ALIBABA_LLM_BASE_URL", "")).strip()
    api_key = str(getattr(settings, "ALIBABA_LLM_API_KEY", "")).strip()
    model = str(getattr(settings, "ALIBABA_LLM_MODEL", "")).strip()

    if not base_url:
        raise LLMConfigError("ALIBABA_LLM_BASE_URL is required when LLM_BACKEND=alibaba.")
    _validate_api_key(api_key)
    if not model:
        # Never discovered, never defaulted: a silent choice of model is a silent
        # choice of price and of capability.
        raise LLMConfigError(
            "ALIBABA_LLM_MODEL is required when LLM_BACKEND=alibaba; the model is "
            "never discovered from the workspace."
        )

    region = _validate_alibaba_url(base_url)

    enable_thinking = _flag("ALIBABA_LLM_ENABLE_THINKING", False)
    return LLMEndpointConfig(
        backend=BACKEND_ALIBABA,
        provider="alibaba-model-studio",
        region=region,
        base_url=base_url.rstrip("/"),
        model=model,
        timeout_seconds=float(getattr(settings, "ALIBABA_LLM_TIMEOUT_SECONDS", 75)),
        max_tokens=int(getattr(settings, "ALIBABA_LLM_MAX_TOKENS", 3000)),
        max_retries=int(getattr(settings, "ALIBABA_LLM_MAX_RETRIES", 2)),
        api_key=api_key,
        enable_thinking=enable_thinking,
        # No official compatibility result says prefill survives tool calling
        # here, so it is off until one does.
        supports_assistant_prefill=False,
        allow_model_discovery=False,
        provider_options={
            # Non-thinking for the first comparison: the local model has already
            # spent whole tool turns on hidden reasoning, and a provider
            # comparison with two variables measures neither.
            "enable_thinking": enable_thinking,
            # Public web search is outside this adviser's evidence and citation
            # contract. Never enabled.
            "enable_search": False,
            # One tool at a time keeps the loop's dedup and budget accounting
            # meaningful.
            "parallel_tool_calls": False,
        },
    )


#: What `backend=local` is allowed to mean. Loopback only.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


def _validate_local_url(base_url: str) -> None:
    """A local backend must actually be local.

    The first version of this guard refused a local-labelled client only when the
    hostname ended in `.aliyuncs.com` — it blocked ONE provider masquerading as
    local and accepted every other. `LocalLLMClient(base_url="https://some-api.example/v1")`
    was accepted, reported `backend="local"`, received `LocalToolBoundary`, and
    would therefore have been handed the complete unprojected student record.
    Naming the provider you happen to know about is a blacklist, and this module
    argues at length against blacklists everywhere else.

    So the contract is positive: loopback, or nothing. An institution-managed
    inference server on the LAN is a real future need and a real trust decision —
    it gets its own backend with its own validation, rather than arriving through
    a compatibility argument that no privacy layer inspects.
    """
    parsed = urlparse(str(base_url or ""))
    host = (parsed.hostname or "").lower()
    if host in _LOOPBACK_HOSTS or host.startswith("127."):
        return
    raise LLMConfigError(
        "a local backend may only address a loopback host; "
        "an external endpoint must be configured as its own backend."
    )


class _RefuseRedirect(HTTPRedirectHandler):
    """Refuse every 30x rather than following it.

    Checking `response.geturl()` afterwards is too late, and that is what the
    first version did. `urlopen` follows redirects itself, so by the time the
    final hostname is available the second host has ALREADY received the request
    — with the `Authorization: Bearer` header attached, because urllib strips
    auth headers only on a same-host downgrade, not on a cross-host redirect.
    The check caught the response; it could not unsend the credential.

    A fixed API endpoint has no operational need for redirects at all, so
    refusing every one — including same-host — is the honest rule.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        raise LLMConfigError(
            f"the provider answered with a {code} redirect; refusing to follow it "
            "rather than present the API key to another destination."
        )


_NO_REDIRECT_OPENER = build_opener(_RefuseRedirect)


def _http_open(request: Request, *, timeout: float, follow_redirects: bool):
    """The ONE seam every HTTP request passes through.

    One function so the repository-wide network guard has a single thing to
    block, and so "which requests may be redirected" is a decision made here
    rather than per call site.
    """
    if follow_redirects:
        return urlopen(request, timeout=timeout)  # noqa: S310  # nosec B310
    return _NO_REDIRECT_OPENER.open(request, timeout=timeout)  # noqa: S310  # nosec B310


def _requires_deployment_approval(backend: str) -> bool:
    """Whether this backend may only talk to the network with explicit approval.

    Keyed on the BACKEND NAME and read from settings at call time. Both halves
    matter: a caller can hand the client any `LLMEndpointConfig` it likes, so a
    switch that consults `config.allow_live_requests` is a switch the caller can
    turn off by constructing a config; and reading settings at call time means
    the flag cannot be captured at import and go stale.
    """
    if str(backend or "").strip().lower() != BACKEND_ALIBABA:
        return False
    return not bool(getattr(settings, "ALIBABA_LLM_ALLOW_LIVE_REQUESTS", False))


def endpoint_config(backend: str | None = None) -> LLMEndpointConfig:
    resolved = (backend or configured_backend()).strip().lower()
    if resolved == BACKEND_LOCAL:
        return _local_config()
    if resolved == BACKEND_ALIBABA:
        return _alibaba_config()
    raise LLMConfigError(
        f"LLM_BACKEND must be one of {', '.join(ALLOWED_BACKENDS)}; got {resolved!r}."
    )


# ── the client ───────────────────────────────────────────────────

#: Bounded, and short. Attempt immediately, then ~0.5s, then ~1.5s.
_RETRY_BACKOFF_SECONDS = (0.5, 1.5)

#: A provider may send anything in `Retry-After`. Honour it only when it is a
#: small sane number of seconds; otherwise a hostile or broken value parks a
#: student's question for an hour.
_MAX_HONOURED_RETRY_AFTER = 10.0


# ── circuit breaker ──────────────────────────────────────────────────
#
# One instance, sixteen gthreads: during a provider incident each thread that
# calls out parks in urlopen for the full timeout-times-retries worst case, and
# enough of them take /health/ down with the chat.  The breaker converts an
# ongoing incident into an immediate LLMUnavailable, which the adviser's existing
# degradation paths already handle (verified fallback / abstention with
# escalation hand-off).  Process-local state is sufficient on a single instance;
# the Telegram worker keeps its own.
#: Three incidents in two minutes, not five in one: a timeout-class failure
#: occupies its thread for up to two clamped attempts, and the semaphore caps
#: the web process at three concurrent turns - five-in-sixty was arithmetically
#: unreachable for the slow-failure incident the breaker was written for.
_BREAKER_THRESHOLD = 3
_BREAKER_WINDOW_SECONDS = 120.0
_BREAKER_OPEN_SECONDS = 60.0
_BREAKER_LOCK = threading.Lock()
#: backend -> [consecutive_failures, window_started, open_until, probe_in_flight]
_BREAKER_STATE: dict[str, list[float]] = {}


def _breaker_guard(backend: str) -> None:
    """Raise immediately while the breaker for this backend is open.

    On expiry the state is HALF-OPEN: exactly one caller is admitted as the
    probe; everyone else keeps failing fast until the probe reports.  Admitting
    every waiting thread at once re-parked all of them for the full timeout the
    moment the window closed.
    """
    with _BREAKER_LOCK:
        state = _BREAKER_STATE.get(backend)
        if not state or state[2] <= 0:
            return
        now = time.monotonic()
        if now < state[2]:
            raise LLMUnavailable(
                f"{backend} circuit breaker is open after repeated failures; "
                "retrying automatically shortly."
            )
        if state[3]:
            raise LLMUnavailable(
                f"{backend} circuit breaker is half-open; a probe is already in flight."
            )
        state[3] = 1.0


def _breaker_record(backend: str, *, failed: bool) -> None:
    with _BREAKER_LOCK:
        now = time.monotonic()
        state = _BREAKER_STATE.get(backend)
        if not failed:
            if state and now < state[2]:
                # A straggler success - a request admitted BEFORE the breaker
                # opened, landing after it did - is evidence about the past,
                # not the present.  Letting it cancel the open window meant the
                # breaker never latched under partial degradation, exactly the
                # case it was built for.
                return
            # A half-open probe's success, or ordinary healthy traffic:
            # the breaker closes.
            _BREAKER_STATE.pop(backend, None)
            return
        if state and state[3]:
            # The probe failed: re-open for another window without needing a
            # fresh threshold's worth of student-facing failures.
            state[2] = now + _BREAKER_OPEN_SECONDS
            state[3] = 0.0
            logger.error("llm circuit breaker RE-OPEN backend=%s (probe failed)", backend)
            return
        state = _BREAKER_STATE.setdefault(backend, [0.0, now, 0.0, 0.0])
        if now - state[1] >= _BREAKER_WINDOW_SECONDS:
            state[0], state[1] = 0.0, now
        state[0] += 1
        if state[0] >= _BREAKER_THRESHOLD:
            state[2] = now + _BREAKER_OPEN_SECONDS
            logger.error(
                "llm circuit breaker OPEN backend=%s failures=%d",
                backend,
                int(state[0]),
            )


def reset_circuit_breaker() -> None:
    """Test hook: forget every breaker's state."""
    with _BREAKER_LOCK:
        _BREAKER_STATE.clear()


class OpenAICompatibleLLMClient:
    """One client, configured for whichever OpenAI-compatible endpoint is in use."""

    def __init__(
        self,
        config: LLMEndpointConfig | None = None,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        if config is None:
            config = endpoint_config()
            if base_url or timeout_seconds is not None:
                # Kept for the existing `LocalLLMClient(base_url=...)` callers and
                # their tests.
                config = LLMEndpointConfig(
                    **{
                        **config.__dict__,
                        "base_url": (base_url or config.base_url).rstrip("/"),
                        "timeout_seconds": float(
                            timeout_seconds
                            if timeout_seconds is not None
                            else config.timeout_seconds
                        ),
                    }
                )
        # REVALIDATED here, not trusted. `LLMEndpointConfig` is a public dataclass:
        # a caller can point `base_url` at a Model Studio workspace while declaring
        # `backend="local"`, or declare `backend="alibaba"` with a URL that never
        # went through `_validate_alibaba_url`. Neither should produce a usable
        # client, and neither is caught by a check that reads `config.is_remote` —
        # that field is caller-supplied too.
        if str(config.backend or "").strip().lower() == BACKEND_ALIBABA:
            _validate_alibaba_url(config.base_url)
            _validate_api_key(config.api_key)
        else:
            _validate_local_url(config.base_url)
        self.config = config

    # Compatibility surface: callers and tests read `.base_url`/`.timeout_seconds`.
    @property
    def base_url(self) -> str:
        return self.config.base_url

    @property
    def timeout_seconds(self) -> float:
        return self.config.timeout_seconds

    @property
    def backend(self) -> str:
        return self.config.backend

    @property
    def supports_assistant_prefill(self) -> bool:
        return self.config.supports_assistant_prefill

    # ── transport ────────────────────────────────────────────────
    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    #: Outbound inference attempts and the ones that came back. Instance state
    #: rather than a global: two clients in one process are two budgets, and a
    #: module-level counter would make a test's calls count against a live run.
    http_calls: int = 0
    http_responses: int = 0

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
    ) -> dict[str, Any]:
        """One HTTP round trip, with bounded retries for the retryable failures.

        SAFE TO RETRY: this is the LLM call itself, which is read-only. The
        caller retries nothing — a local capability that has already run is never
        re-executed because a later provider call failed.

        No response body ever reaches an exception message. The old client put
        the provider's reply into the error string, which is how a student
        record echoed back by a provider would land in a log line.
        """
        # Re-derived from the BACKEND, not read off the config. `is_remote` and
        # `allow_live_requests` are public fields on a dataclass any caller can
        # build, so a client constructed outside `endpoint_config()` could
        # declare itself local and walk straight through. The backend name is
        # the one thing a caller cannot redefine into something harmless.
        if _requires_deployment_approval(self.config.backend):
            # BEFORE the body is built, before a socket exists. Not a policy the
            # caller may talk past: no argument, no keyword, no backend selector
            # reaches around it. The only way through is the environment.
            raise LLMConfigError(
                "outbound requests to this provider are disabled "
                "(ALIBABA_LLM_ALLOW_LIVE_REQUESTS is not true)."
            )
        _breaker_guard(self.config.backend)
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        expected_host = (urlparse(self.config.base_url).hostname or "").lower()
        # Explicit floor, not falsiness: 0.0 silently became the configured 75,
        # and a negative would reach the socket as a ValueError outside the
        # LLMError family.  A sub-second budget is still a real budget.
        configured_timeout = (
            max(1.0, timeout_seconds)
            if timeout_seconds is not None
            else self.config.timeout_seconds
        )
        attempts = self.config.max_retries + 1
        last: LLMError | None = None

        for attempt in range(attempts):
            # Recomputed PER ATTEMPT against the caller's deadline.  Computing
            # the timeout once meant a retry reused the full window: a
            # "60-second" call could legally spend 2 x 60 s, and the wall-clock
            # budget the timeout implements bounded only half the call.
            if deadline_monotonic is not None:
                remaining_deadline = deadline_monotonic - time.monotonic()
                if remaining_deadline < 1.0:
                    raise last or LLMTimeout(
                        f"{self.config.provider} call abandoned: the turn "
                        "deadline passed before this attempt could start."
                    )
                effective_timeout = min(configured_timeout, remaining_deadline)
            else:
                effective_timeout = configured_timeout
            # COUNTED HERE, at the transport, and counted per ATTEMPT. The runner
            # used to add one per question, which was not a cost measurement: a
            # tool-driven answer is two to four outbound calls, and a retried one is
            # more. A retry that ultimately fails still cost a request, so it is
            # counted before the socket is opened rather than after a response
            # arrives — the alternative undercounts exactly the failures a budget
            # exists to stop.
            self.http_calls += 1
            request = Request(
                f"{self.config.base_url}{path}",
                data=body,
                method=method,
                headers=self._headers(),
            )
            try:
                with _http_open(
                    request,
                    timeout=effective_timeout,
                    # From the BACKEND, like every other security decision
                    # here. Reading `config.is_remote` was the residual hole: the
                    # kill switch had been moved off that field and this had not.
                    follow_redirects=not self.config.is_remote,
                ) as response:  # noqa: S310  # nosec B310
                    # Belt and braces. For a remote provider the opener refuses
                    # the redirect BEFORE following it, so this can only fire on
                    # the local backend — but checking where we ended up costs
                    # nothing and a future opener change should not silently
                    # remove the check.
                    final_host = (urlparse(response.geturl()).hostname or "").lower()
                    if final_host != expected_host:
                        raise LLMConfigError(
                            "the request was redirected to a different host; refusing "
                            "to read a response from an unconfigured destination."
                        )
                    text = response.read().decode("utf-8")
                    self.http_responses += 1
            except HTTPError as exc:
                last, retryable, wait = self._classify_http(exc)
            except URLError as exc:
                reason = type(getattr(exc, "reason", exc)).__name__
                last, retryable, wait = (
                    LLMUnavailable(f"{self.config.provider} is not reachable ({reason})."),
                    self.config.max_retries > 0,
                    None,
                )
            except TimeoutError:
                last, retryable, wait = (
                    LLMTimeout(f"{self.config.provider} request timed out."),
                    self.config.max_retries > 0,
                    None,
                )
            else:
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    # HTTP 200 carrying a non-JSON body is the classic
                    # edge/WAF error page - the partial-outage signature the
                    # breaker most needs to see, and the one shape the retry
                    # loop never records on its own.
                    _breaker_record(self.config.backend, failed=True)
                    raise LLMInvalidResponse(
                        f"{self.config.provider} returned invalid JSON."
                    ) from exc
                _breaker_record(self.config.backend, failed=False)
                return parsed

            if not retryable or attempt == attempts - 1:
                # One FINAL failure per call, not one per attempt: the breaker
                # measures incidents, and a single call's retries are one.
                # A 400/401/403 is the provider WORKING - a verdict on this
                # request or this key, not an outage - and counting it opened
                # the breaker for every student because one payload was
                # rejected.  Availability-class failures only.
                if not isinstance(last, LLMAuthenticationError | LLMBadRequest):
                    _breaker_record(self.config.backend, failed=True)
                raise last
            delay = (
                wait
                if wait is not None
                else _RETRY_BACKOFF_SECONDS[min(attempt, len(_RETRY_BACKOFF_SECONDS) - 1)]
            )
            # REGION, not host. A retry storm is exactly when logs get shipped
            # somewhere central, and the workspace id is the first hostname label.
            logger.warning(
                "llm retry backend=%s region=%s attempt=%d/%d category=%s",
                self.config.backend,
                self.config.region,
                attempt + 1,
                attempts,
                type(last).__name__,
            )
            time.sleep(delay)

        raise last or LLMUnavailable(f"{self.config.provider} failed.")

    def _classify_http(self, exc: HTTPError) -> tuple[LLMError, bool, float | None]:
        """Status → typed error, retryability, and any honoured wait.

        The provider's response body is READ AND DISCARDED. Only a status code
        and a parsed error code survive, because the body can contain the
        request echoed back.
        """
        status = int(getattr(exc, "code", 0) or 0)
        code = self._provider_error_code(exc)
        suffix = f" (provider code {code})" if code else ""

        if status == 400:
            return (
                LLMBadRequest(f"{self.config.provider} rejected the request{suffix}."),
                False,
                None,
            )
        if status in (401, 403):
            return (
                LLMAuthenticationError(
                    f"{self.config.provider} rejected the credentials (HTTP {status}){suffix}."
                ),
                False,
                None,
            )
        if status == 429:
            return (
                LLMRateLimited(f"{self.config.provider} rate limited the request{suffix}."),
                self.config.max_retries > 0,
                self._retry_after(exc),
            )
        if 500 <= status <= 599:
            return (
                LLMUnavailable(f"{self.config.provider} returned HTTP {status}{suffix}."),
                self.config.max_retries > 0,
                None,
            )
        return (
            LLMUnavailable(f"{self.config.provider} returned HTTP {status}{suffix}."),
            False,
            None,
        )

    @staticmethod
    def _provider_error_code(exc: HTTPError) -> str:
        """A short machine code from the error body, or nothing.

        Deliberately narrow: one short token, never a message, never a payload.
        """
        try:
            body = exc.read().decode("utf-8", errors="replace")
            parsed = json.loads(body)
        except Exception:  # noqa: BLE001 - a malformed error body is not an error
            return ""
        error = parsed.get("error") if isinstance(parsed, dict) else None
        code = ""
        if isinstance(error, dict):
            code = str(error.get("code") or error.get("type") or "")
        elif isinstance(parsed, dict):
            code = str(parsed.get("code") or "")
        code = code.strip()
        return (
            code[:40] if code.replace("_", "").replace(".", "").replace("-", "").isalnum() else ""
        )

    @staticmethod
    def _retry_after(exc: HTTPError) -> float | None:
        raw = ""
        try:
            raw = str(exc.headers.get("Retry-After") or "").strip()
        except Exception:  # noqa: BLE001
            return None
        try:
            seconds = float(raw)
        except ValueError:
            return None
        if 0 < seconds <= _MAX_HONOURED_RETRY_AFTER:
            return seconds
        return None

    # ── model ────────────────────────────────────────────────────
    def list_models(self) -> list[dict[str, Any]]:
        if not self.config.allow_model_discovery:
            raise LLMConfigError(
                f"{self.config.provider} does not permit model discovery; set an explicit model."
            )
        data = self._request("GET", "/models")
        return [m for m in data.get("data", []) if isinstance(m, dict)]

    def resolve_model(self, requested_model: str | None = None) -> str:
        candidate = (requested_model or self.config.model).strip()
        if candidate:
            return candidate
        if not self.config.allow_model_discovery:
            raise LLMConfigError(
                f"{self.config.provider} requires an explicit model; none is configured."
            )
        for item in self.list_models():
            model_id = str(item.get("id", "")).strip()
            if model_id:
                return model_id
        raise LLMUnavailable("No model is loaded in the local LLM server.")

    # ── payload ──────────────────────────────────────────────────
    def _base_payload(
        self, resolved_model: str, max_tokens: int | None, temperature: float
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": resolved_model,
            "temperature": temperature,
            "max_tokens": int(max_tokens or self.config.max_tokens),
        }
        # Provider options are top-level JSON fields on the raw request, which is
        # how Model Studio's OpenAI-compatible endpoint takes them.
        payload.update(self.config.provider_options)
        return payload

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        assistant_prefill: str | None = None,
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
    ) -> ChatResult:
        resolved_model = self.resolve_model(model)
        request_messages = list(messages)
        if assistant_prefill:
            if not self.config.supports_assistant_prefill:
                # Not silently dropped. A caller asking for prefill is asking for
                # a specific behaviour; on a backend that has never been shown to
                # preserve it, the honest answer is to say so.
                raise LLMConfigError(
                    f"{self.config.provider} has no verified assistant-prefill support; "
                    "call without assistant_prefill on this backend."
                )
            request_messages.append({"role": "assistant", "content": assistant_prefill})

        payload = self._base_payload(resolved_model, max_tokens, temperature)
        payload["messages"] = request_messages
        data = self._request(
            "POST",
            "/chat/completions",
            payload,
            timeout_seconds=timeout_seconds,
            deadline_monotonic=deadline_monotonic,
        )

        choices = data.get("choices") or []
        first = choices[0] if choices and isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = str(message.get("content", "")).strip()
        if not content:
            self._raise_for_empty(message, first, tool_enabled=False)

        return ChatResult(
            content=content,
            model=str(data.get("model") or resolved_model),
            usage=data.get("usage") if isinstance(data.get("usage"), dict) else {},
            model_revision=_provider_model_revision(data),
        )

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        tool_choice: str = "auto",
        timeout_seconds: float | None = None,
        deadline_monotonic: float | None = None,
    ) -> ToolChatResult:
        """One tool-enabled chat turn.

        Unlike `chat`, an empty `content` is valid here when the model returned
        `tool_calls` instead of a final answer. Messages pass through verbatim,
        so callers may include prior assistant messages carrying `tool_calls` and
        `role:"tool"` results keyed by `tool_call_id`.
        """
        resolved_model = self.resolve_model(model)
        payload = self._base_payload(resolved_model, max_tokens, temperature)
        payload["messages"] = list(messages)
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice
        data = self._request(
            "POST",
            "/chat/completions",
            payload,
            timeout_seconds=timeout_seconds,
            deadline_monotonic=deadline_monotonic,
        )

        choices = data.get("choices") or []
        first = choices[0] if choices and isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = str(message.get("content") or "").strip()

        tool_calls: list[ToolCallRequest] = []
        for entry in message.get("tool_calls") or []:
            if not isinstance(entry, dict):
                continue
            function = entry.get("function") if isinstance(entry.get("function"), dict) else {}
            name = str(function.get("name") or "").strip()
            if not name:
                continue
            raw_arguments = str(function.get("arguments") or "")
            try:
                parsed = json.loads(raw_arguments) if raw_arguments.strip() else {}
            except json.JSONDecodeError:
                parsed = {}
            tool_calls.append(
                ToolCallRequest(
                    id=str(entry.get("id") or f"call_{len(tool_calls)}"),
                    name=name,
                    arguments=parsed if isinstance(parsed, dict) else {},
                    raw_arguments=raw_arguments,
                )
            )

        if not content and not tool_calls:
            self._raise_for_empty(message, first, tool_enabled=True)

        assistant_message: dict[str, Any] = {"role": "assistant", "content": content or ""}
        if message.get("tool_calls"):
            assistant_message["tool_calls"] = message["tool_calls"]

        return ToolChatResult(
            content=content,
            tool_calls=tuple(tool_calls),
            model=str(data.get("model") or resolved_model),
            usage=data.get("usage") if isinstance(data.get("usage"), dict) else {},
            assistant_message=assistant_message,
            model_revision=_provider_model_revision(data),
        )

    def _raise_for_empty(
        self, message: dict[str, Any], choice: dict[str, Any], *, tool_enabled: bool
    ) -> None:
        """A 200 with nothing usable in it.

        `reasoning_content` is INSPECTED to classify the failure and never
        quoted: it is the model's hidden thinking, it is not for students, and it
        is not for logs.
        """
        has_reasoning = bool(str(message.get("reasoning_content", "")).strip())
        finish_reason = str(choice.get("finish_reason", "")).strip()
        if has_reasoning and finish_reason == "length":
            raise LLMInvalidResponse(
                f"{self.config.provider} used the full token budget for hidden reasoning "
                "before a final answer. Raise the token limit or disable thinking mode."
            )
        if has_reasoning and not tool_enabled:
            raise LLMInvalidResponse(
                f"{self.config.provider} returned hidden reasoning but no final answer. "
                "Choose a model that emits message.content for advisor responses."
            )
        if tool_enabled:
            raise LLMInvalidResponse(
                f"{self.config.provider} returned neither content nor tool calls "
                "for a tool-enabled turn."
            )
        raise LLMInvalidResponse(f"{self.config.provider} returned an empty response.")


class LocalLLMClient(OpenAICompatibleLLMClient):
    """The pre-existing name, pinned to the LOCAL backend.

    Kept so that `LocalLLMClient(base_url="http://localhost:1234/v1")` in the
    existing tests, and the two evaluation scripts, keep meaning what they meant.
    It never follows `LLM_BACKEND` — a class called *Local* that quietly spoke to
    a paid API would be the worst possible surprise.
    """

    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None) -> None:
        config = _local_config()
        if base_url or timeout_seconds is not None:
            config = LLMEndpointConfig(
                **{
                    **config.__dict__,
                    "base_url": (base_url or config.base_url).rstrip("/"),
                    "timeout_seconds": float(
                        timeout_seconds if timeout_seconds is not None else config.timeout_seconds
                    ),
                }
            )
        super().__init__(config)


def get_llm_client(backend: str | None = None) -> OpenAICompatibleLLMClient:
    """THE factory. One call site decides the backend; nothing else branches."""
    return OpenAICompatibleLLMClient(endpoint_config(backend))


# ── health ───────────────────────────────────────────────────────


def check_llm_health(backend: str | None = None) -> dict[str, Any]:
    """Configuration-only. Never makes a paid inference call.

    What it reports is deliberately narrow: enough to diagnose a misconfiguration,
    never enough to leak one. No API key, no full URL — the hostname alone, because
    a Model Studio URL can carry a workspace path.
    """
    try:
        config = endpoint_config(backend)
    except LLMConfigError as exc:
        return {
            "ok": False,
            "configured": False,
            "backend": str(getattr(settings, "LLM_BACKEND", BACKEND_LOCAL)).strip().lower(),
            "provider": "",
            "region": "",
            "model": "",
            "error_category": type(exc).__name__,
            "error": str(exc),
            "models": [],
        }

    payload: dict[str, Any] = {
        "ok": True,
        "configured": True,
        "backend": config.backend,
        "provider": config.provider,
        # REGION, never the host. The workspace id is the first hostname label.
        "region": config.region,
        "model": config.model,
        "models": [],
    }

    if config.backend == BACKEND_LOCAL:
        # A local model list is free and is the only useful local diagnostic.
        try:
            client = OpenAICompatibleLLMClient(config)
            payload["models"] = [
                {"id": str(m.get("id", "")).strip(), "object": str(m.get("object", ""))}
                for m in client.list_models()
                if str(m.get("id", "")).strip()
            ]
        except LLMError as exc:
            payload.update({"ok": False, "error_category": type(exc).__name__, "error": str(exc)})
    return payload


def check_local_llm_health() -> dict[str, Any]:
    """Compatibility wrapper. Reports whichever backend is configured."""
    health = check_llm_health()
    # The old shape carried `base_url` and `default_model`; keep them meaningful
    # without widening what a browser can see.
    health.setdefault("default_model", health.get("model", ""))
    # The old key is kept so existing callers do not break, but it carries the
    # REGION now. A workspace endpoint has no browser-safe half.
    health["base_url"] = health.get("region", "")
    return health


__all__ = [
    "ALLOWED_ALIBABA_REGIONS",
    "ALLOWED_BACKENDS",
    "BACKEND_ALIBABA",
    "BACKEND_LOCAL",
    "ChatResult",
    "LLMAuthenticationError",
    "LLMBadRequest",
    "LLMConfigError",
    "LLMEndpointConfig",
    "LLMError",
    "LLMInvalidResponse",
    "LLMPrivacyError",
    "LLMRateLimited",
    "LLMTimeout",
    "LLMUnavailable",
    "LocalLLMBadRequest",
    "LocalLLMClient",
    "LocalLLMConfigError",
    "LocalLLMError",
    "LocalLLMUnavailable",
    "OpenAICompatibleLLMClient",
    "ToolCallRequest",
    "ToolChatResult",
    "UsageTotals",
    "check_llm_health",
    "check_local_llm_health",
    "configured_backend",
    "endpoint_config",
    "get_llm_client",
]
