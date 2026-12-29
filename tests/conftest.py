import pytest

# The module of every page, and the one that only the advisor chat loads, are loaded before the
# first test. A module that takes a function by name (`from ... import recommend_next_courses`)
# and was first loaded while a test had a fake in its place kept that fake for every test file
# after it: two tests of the chat passed or failed by the order of the files.
import config.urls  # noqa: F401
import core.services.course_choice_comparison  # noqa: F401
from core.services import llm_backend, rbac
from tests import browser_isolation, live_server_idle

# Every browser context a test opens stays on the test server: no page load
# or "networkidle" waits on the internet (see tests/browser_isolation.py).
browser_isolation.install()
# Every live-server test's flush waits until the server has finished what the
# test's pages asked for: a request still running would lock the flush out
# (see tests/live_server_idle.py).
live_server_idle.install()


@pytest.fixture(autouse=True)
def _disable_otp_response_floor_in_tests(settings) -> None:  # noqa: PT004
    """Ordinary tests send sign-in codes inside the request and never sleep.

    Production sends from a thread pool, which cannot share the in-memory SQLite
    database of a test; a test opts in to it.
    """

    settings.STUDENT_OTP_BACKGROUND_DELIVERY = False
    settings.STUDENT_OTP_BACKGROUND_FLOOR_SECONDS = 0
    settings.STUDENT_OTP_RESPONSE_FLOOR_SECONDS = 0


@pytest.fixture(autouse=True)
def _roles_decide(request) -> None:  # noqa: PT004
    """Only with ACCESS_ROLES_SWEEP=1: the whole suite through the new roles."""
    from tests import access_sweep

    if access_sweep.sweeps(request.node.nodeid):
        why = access_sweep.known(request.node.nodeid)
        if why:
            request.applymarker(pytest.mark.xfail(reason=why, strict=False))
        access_sweep.switch_on(
            request.getfixturevalue("settings"), request.getfixturevalue("monkeypatch")
        )


@pytest.fixture(autouse=True)
def _reset_generation_slots() -> None:  # noqa: PT004
    """Fresh generation slots per test.

    The semaphore is process-global; a test that acquires without releasing
    would 503 every later conversation test in the session with no pointer
    back to the culprit.
    """
    import threading

    from core.services import advisor_turn

    advisor_turn._GENERATION_SLOTS = threading.BoundedSemaphore(3)
    yield
    advisor_turn._GENERATION_SLOTS = threading.BoundedSemaphore(3)


@pytest.fixture(autouse=True)
def _exam_actions_answer_synchronously(settings) -> None:  # noqa: PT004
    """Background jobs are on in production; a test opts in to them.

    Every other test drives the build endpoint and reads the action's own
    answer. With jobs on it would get a 202 and a job to follow instead.
    """
    settings.EXAM_JOBS_ENABLED = False


@pytest.fixture(autouse=True)
def _reset_solver_slot() -> None:  # noqa: PT004
    """A fresh solver slot per test.

    It is process-global too, and every exam job waits on it: one test that
    leaked it would hang every later job test forever instead of failing one.
    """
    import threading

    from core.services import job_runtime

    job_runtime._SOLVER = threading.BoundedSemaphore(1)
    job_runtime._holder = None
    yield
    job_runtime._SOLVER = threading.BoundedSemaphore(1)
    job_runtime._holder = None


@pytest.fixture(autouse=True)
def _reset_llm_circuit_breaker() -> None:  # noqa: PT004
    """The breaker is process-global by design; tests must each start closed.

    Without this, five parametrized failure cases open the breaker and the
    sixth test's first attempt is refused before it reaches the fake - the
    retry matrix then counts the wrong number of attempts.
    """
    llm_backend.reset_circuit_breaker()
    yield
    llm_backend.reset_circuit_breaker()


@pytest.fixture(autouse=True)
def _reset_course_catalogue_cache() -> None:  # noqa: PT004
    """The existence floor's catalogue is a process-global TTL cache.

    Without this, one test's warm read on an empty database disabled the
    floor for every later test in the same process, and rows created inside a
    rolled-back test transaction leaked into other tests' catalogues - proven
    order-dependence.  Every test starts cold.
    """
    from core.services.course_catalogue import invalidate_cache

    invalidate_cache()
    yield
    invalidate_cache()


@pytest.fixture(autouse=True)
def _reset_rbac_flags() -> None:  # noqa: PT004
    """Reset module-level flags so ensure_role_groups() re-creates groups after
    each test's transaction rollback."""
    rbac._groups_ensured = False
    rbac._scope_schema_ensured = False


@pytest.fixture(autouse=True)
def forbid_llm_network(monkeypatch) -> None:  # noqa: PT004
    """No test, anywhere, may make a real LLM request.

    REPOSITORY-WIDE, AND WITH NO ESCAPE HATCH. Not a marker, not an environment
    variable — a test that needs a transport installs its own fake over this one,
    which is explicit and local to that test.

    It exists because the failure already happened. A secret-containment test
    defined its HTTP stub and never installed it, so the client made a genuine
    https request to Alibaba's public endpoint, and the assertions were reading
    the LIVE server's error code instead of the fixture's. The test failed for
    the right reason by luck: the only reason anyone noticed is that the code the
    server returned differed from the code the fixture sent.

    A stub that is written but not installed reads exactly like a stub that is.
    This converts "remember to patch" into "cannot forget", for every test file
    including the ones not written yet.

    The paid smoke test lives in a management command, outside pytest, and stays
    there deliberately.
    """

    def blocked(request, *args, **kwargs):  # noqa: ARG001
        url = getattr(request, "full_url", request)
        raise AssertionError(
            f"a test attempted a real LLM network request to {url!r}. "
            "Install a fake over core.services.llm_backend._http_open in the test."
        )

    # BOTH seams. `_http_open` is what the transport calls; `urlopen` is what it
    # delegates to for a redirect-following (local) request. Blocking only the
    # outer one would leave a direct `urlopen` added later uncovered, and the
    # whole point of this fixture is that it cannot be forgotten.
    monkeypatch.setattr(llm_backend, "_http_open", blocked)
    monkeypatch.setattr(llm_backend, "urlopen", blocked)


@pytest.fixture(autouse=True)
def _no_real_provider_settings(settings) -> None:  # noqa: PT004
    """No test sees the developer's real Alibaba configuration.

    A `.env` with genuine values made two tests pass locally and fail in CI —
    and worse, one of them built a client against the REAL workspace URL to
    assert a refusal. A test that only passes where the secrets live is not
    testing the code, and one that reads them is a test that could one day send
    them somewhere.

    Neutralised for every test; a test that needs a provider configuration
    declares a synthetic one with `override_settings`, which wins over this.
    """
    settings.LLM_BACKEND = "local"
    settings.ALIBABA_LLM_BASE_URL = ""
    settings.ALIBABA_LLM_API_KEY = ""
    settings.ALIBABA_LLM_MODEL = ""
    settings.ALIBABA_LLM_ALLOW_LIVE_REQUESTS = False


@pytest.fixture(autouse=True)
def forbid_headless_browser(monkeypatch) -> None:  # noqa: PT004
    """No test starts Chromium.

    `telegram_gateway.rendering` documents this rule and, until now, nothing
    enforced it: `set_renderer(None)` restores the lazy REAL renderer, so a test
    decorated with the image settings but missing its fixture would launch a
    browser, pass on the author's machine, and behave differently wherever the
    browser is slower or absent. That is exactly the accident `forbid_llm_network`
    above was written after — the same hazard, one module over.

    A test that wants recorded bytes installs its own renderer with
    `set_renderer(...)`, which replaces this one.
    """
    from telegram_gateway import rendering

    class _Refuse:
        def render(self, url: str):
            raise AssertionError(
                "a test tried to start a real browser; install a RecordingRenderer"
            )

        def render_many(self, urls):
            return [self.render(u) for u in urls]

    monkeypatch.setattr(rendering, "_RENDERER", _Refuse(), raising=False)


@pytest.fixture
def greedy_optimise(settings) -> None:  # noqa: PT004
    """Optimize on the greedy path (EXAM_OPTIMISE_EXACT off), the documented rollback.

    Tests that pin the greedy path (parity with master, its post-pass, its
    stages) or that need an Optimize that always saves use this; the solver
    path is tested in tests/test_exam_optimise_http.py.
    """
    settings.EXAM_OPTIMISE_EXACT = False
