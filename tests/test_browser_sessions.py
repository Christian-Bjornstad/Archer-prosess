from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from archer_processor.services.browser_review import BROWSER_DATABASES, BrowserReviewService


class Page:
    def __init__(self, url, *, selectors=(), controls=(), body=""):
        self.url = url
        self.selectors = set(selectors)
        self.controls = set(controls)
        self.body = body
        self.navigations = []

    def goto(self, url, **kwargs):
        self.navigations.append(url)

    def wait_for_timeout(self, milliseconds):
        pass

    def evaluate(self, script, *, timeout_ms):
        import re
        return {
            "url": self.url,
            "login_form": bool(self.selectors & {"input[type='password']", "#password"}),
            "sign_out": any(re.fullmatch(r"\s*(?:log\s*out|sign\s*out)\s*", text, re.I) for text in self.controls),
            "mtbp_form": "#variant-input" in self.selectors,
            "franklin_search": "input[placeholder='Enter variant, gene or select an example above']" in self.selectors,
            "clinvar_page": "ClinVar" in self.body,
            "access_error": "Access denied" in self.body,
        }


@pytest.mark.parametrize("database,url", [
    ("OncoKB", "https://www.oncokb.org/"),
    ("Franklin", "https://franklin.genoox.com/clinical-db/home"),
    ("COSMIC", "https://cancer.sanger.ac.uk/cosmic/"),
    ("MTBP", "https://mtbp.org/analyse/"),
])
def test_absence_of_login_form_never_confirms_authentication(tmp_path, database, url):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    checker = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path))

    result = checker.inspect_page(database, Page(url))

    assert result.status == "unknown"


@pytest.mark.parametrize("database,url,selectors,controls,status", [
    ("COSMIC", "https://cancer.sanger.ac.uk/cosmic/", (), ("Log out",), "authenticated"),
    ("OncoKB", "https://www.oncokb.org/", (), ("Sign out",), "authenticated"),
    ("MTBP", "https://mtbp.org/analyse/", ("#variant-input",), (), "authenticated"),
    ("Franklin", "https://franklin.genoox.com/clinical-db/home", ("input[placeholder='Enter variant, gene or select an example above']",), (), "authenticated"),
    ("Franklin", "https://franklin.genoox.com/login", ("#email", "#password"), (), "login_required"),
    ("OncoKB", "https://www.oncokb.org/login", ("input[type='password']",), (), "login_required"),
    ("MTBP", "https://id.mtbp.org/auth/", ("#username", "#password"), (), "login_required"),
    ("ClinVar", "https://www.ncbi.nlm.nih.gov/clinvar/", (), (), "public"),
])
def test_provider_page_evidence_classifies_session(tmp_path, database, url, selectors, controls, status):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    checker = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path))

    result = checker.inspect_page(database, Page(url, selectors=selectors, controls=controls, body="ClinVar"))

    assert result.database == database
    assert result.status == status
    assert result.message


@pytest.mark.parametrize("database,url", [
    ("ClinVar", "about:blank"),
    ("OncoKB", "https://www.oncokb.org.attacker.test/"),
    ("Franklin", "https://franklin.genoox.com/login"),
    ("MTBP", "https://unexpected.test/analyse/"),
])
def test_redirect_or_loading_page_is_not_success(tmp_path, database, url):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    checker = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path))

    result = checker.inspect_page(database, Page(url, selectors=("#variant-input",), controls=("Sign out",)))

    assert result.status == "unknown"


def test_check_all_releases_each_profile_and_continues_after_provider_error(tmp_path, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=2_000)
    pages = {name: Page(review.login_url(name), body="ClinVar" if name == "ClinVar" else "") for name in BROWSER_DATABASES}
    closed = []
    launches = []

    class Context:
        def __init__(self, database):
            self.database = database
            self.pages = [pages[database]]

        def close(self):
            closed.append(self.database)

    def launch(profile, **kwargs):
        name = next(name for name in BROWSER_DATABASES if name.lower() == Path(profile).name)
        launches.append((name, kwargs))
        assert closed == [item[0] for item in launches[:-1] if item[0] != "OncoKB"]
        if name == "OncoKB":
            raise RuntimeError("managed Edge blocked startup")
        return Context(name)

    @contextmanager
    def browser():
        yield SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))

    monkeypatch.setattr(review, "_browser_api", lambda: (browser, RuntimeError, TimeoutError))
    emitted = []

    results = BrowserSessionCheckService(review, settle_timeout_ms=0).check_all(on_result=emitted.append)

    assert [result.database for result in results] == list(BROWSER_DATABASES)
    assert [result.status for result in results] == ["unknown", "error", "unknown", "public", "unknown"]
    assert emitted == results
    assert closed == ["COSMIC", "Franklin", "ClinVar", "MTBP"]
    assert all(kwargs["accept_downloads"] is False for _, kwargs in launches)
    assert all(page.navigations == [review.login_url(name)] for name, page in pages.items() if name != "OncoKB")


def test_check_all_stops_before_starting_a_profile_when_cancelled(tmp_path, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path, stop_requested=lambda: True)
    monkeypatch.setattr(review, "_browser_api", lambda: pytest.fail("No browser should start"))

    results = BrowserSessionCheckService(review).check_all()

    assert len(results) == len(BROWSER_DATABASES)
    assert all(result.status == "unknown" and "cancel" in result.message.lower() for result in results)


def test_clinvar_requires_provider_content_for_public_access(tmp_path):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    checker = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path))

    result = checker.inspect_page("ClinVar", Page("https://www.ncbi.nlm.nih.gov/clinvar/", body="Loading"))

    assert result.status == "unknown"


def test_session_dom_probe_is_one_bounded_call(tmp_path):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    class BoundedPage:
        def evaluate(self, script, *, timeout_ms):
            assert timeout_ms <= 2_000
            return {"url": "https://www.oncokb.org/", "login_form": False, "sign_out": True,
                    "mtbp_form": False, "franklin_search": False, "clinvar_page": False, "access_error": False}

    result = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path)).inspect_page("OncoKB", BoundedPage())

    assert result.status == "authenticated"


def test_malformed_session_probe_cannot_confirm_access(tmp_path):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    page = SimpleNamespace(evaluate=lambda *args, **kwargs: {"url": "https://www.oncokb.org/", "sign_out": "false"})

    result = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path)).inspect_page("OncoKB", page)

    assert result.status == "unknown"


def test_unrelated_redirect_with_password_form_does_not_claim_provider_login(tmp_path):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    page = Page("https://unrelated.example/login", selectors=("#password",))

    result = BrowserSessionCheckService(BrowserReviewService(profile_root=tmp_path)).inspect_page("OncoKB", page)

    assert result.status == "unknown"


def test_single_provider_check_opens_and_releases_only_requested_profile(tmp_path, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path)
    # Simulate the login page redirecting to the signed-in provider home.
    page = Page("https://www.oncokb.org/", controls=("Sign out",))
    launches, closed = [], []

    def launch(profile, **kwargs):
        launches.append(Path(profile).name)
        return SimpleNamespace(pages=[page], close=lambda: closed.append("OncoKB"))

    @contextmanager
    def browser():
        yield SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))

    monkeypatch.setattr(review, "_browser_api", lambda: (browser, RuntimeError, TimeoutError))

    result = BrowserSessionCheckService(review).check("OncoKB")

    assert result.database == "OncoKB"
    assert result.status == "authenticated"
    assert launches == ["oncokb"]
    assert closed == ["OncoKB"]
    assert page.navigations == [review.login_url("OncoKB")]


def test_single_provider_check_rejects_unknown_provider_before_browser_launch(tmp_path, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path)
    monkeypatch.setattr(review, "_browser_api", lambda: pytest.fail("Unknown provider must never launch Edge"))

    with pytest.raises(ValueError):
        BrowserSessionCheckService(review).check("Unexpected")


def test_single_provider_check_honors_cancellation_before_browser_launch(tmp_path, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path, stop_requested=lambda: True)
    monkeypatch.setattr(review, "_browser_api", lambda: pytest.fail("Cancelled check must never launch Edge"))

    result = BrowserSessionCheckService(review).check("Franklin")

    assert result.database == "Franklin"
    assert result.status == "unknown"
    assert "cancel" in result.message.lower()


@pytest.fixture
def saved_login_check(tmp_path, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path, **{
        f"{provider}_{field}": f"synthetic-{field}"
        for provider in ("cosmic", "oncokb", "franklin", "mtbp")
        for field in ("email", "password")
    })
    closed = []
    page = Page(review.login_url("COSMIC"), selectors=("#password",))

    @contextmanager
    def browser():
        yield SimpleNamespace(chromium=SimpleNamespace(
            launch_persistent_context=lambda *args, **kwargs: SimpleNamespace(
                pages=[page], close=lambda: closed.append(True),
            ),
        ))

    monkeypatch.setattr(review, "_browser_api", lambda: (browser, RuntimeError, TimeoutError))
    return BrowserSessionCheckService(review, settle_timeout_ms=0), page, closed


@pytest.mark.parametrize("database,url,selectors,controls", [
    ("COSMIC", "https://cancer.sanger.ac.uk/cosmic/", (), ("Log out",)),
    ("OncoKB", "https://www.oncokb.org/", (), ("Sign out",)),
    ("Franklin", "https://franklin.genoox.com/clinical-db/home",
     ("input[placeholder='Enter variant, gene or select an example above']",), ()),
    ("MTBP", "https://mtbp.org/analyse/", ("#variant-input",), ()),
])
def test_check_signs_in_with_saved_credentials_and_verifies_page(
    saved_login_check, monkeypatch, database, url, selectors, controls
):
    checker, page, closed = saved_login_check
    page.url = checker.review_service.login_url(database)
    attempts = []

    def login(provider, active_page):
        attempts.append(provider)
        active_page.url = url
        active_page.selectors = set(selectors)
        active_page.controls = set(controls)
        # The final page is authoritative, even if the submit helper timed out.
        return False

    monkeypatch.setattr(checker.review_service, "_try_saved_login", login)

    result = checker.check(database)

    assert result.status == "authenticated"
    assert attempts == [database]
    assert closed == [True]


def test_submit_success_without_authenticated_page_is_not_logged_in(saved_login_check, monkeypatch):
    checker, page, closed = saved_login_check
    calls = []
    monkeypatch.setattr(checker.review_service, "_try_saved_login", lambda *args: calls.append(True) or True)

    result = checker.check("COSMIC")

    assert result.status == "login_required"
    assert calls == [True]
    assert "bekreftet" in result.message
    assert closed == [True]


@pytest.mark.parametrize("missing", ["email", "password"])
def test_check_reports_missing_saved_credentials_without_submitting(saved_login_check, monkeypatch, missing):
    checker, page, closed = saved_login_check
    setattr(checker.review_service, f"cosmic_{missing}", "")
    monkeypatch.setattr(checker.review_service, "_try_saved_login", lambda *args: pytest.fail("Incomplete credentials"))

    result = checker.check("COSMIC")

    assert result.status == "login_required"
    assert "Innstillinger" in result.message
    assert closed == [True]


def test_check_never_submits_credentials_to_an_unrelated_redirect(saved_login_check, monkeypatch):
    checker, page, closed = saved_login_check
    page.url = "https://cancer.sanger.ac.uk.attacker.invalid/cosmic/login"
    monkeypatch.setattr(checker.review_service, "_try_saved_login", lambda *args: pytest.fail("Untrusted page"))

    assert checker.check("COSMIC").status == "unknown"
    assert closed == [True]


def test_check_reuses_authenticated_session_without_submitting(saved_login_check, monkeypatch):
    checker, page, closed = saved_login_check
    page.url = "https://cancer.sanger.ac.uk/cosmic/"
    page.selectors.clear()
    page.controls.add("Log out")
    monkeypatch.setattr(checker.review_service, "_try_saved_login", lambda *args: pytest.fail("Already signed in"))

    assert checker.check("COSMIC").status == "authenticated"
    assert closed == [True]


def test_check_clinvar_never_attempts_sign_in(saved_login_check, monkeypatch):
    checker, page, closed = saved_login_check
    page.url = checker.review_service.login_url("ClinVar")
    page.selectors.clear()
    page.body = "ClinVar"
    monkeypatch.setattr(checker.review_service, "_try_saved_login", lambda *args: pytest.fail("Public provider"))

    assert checker.check("ClinVar").status == "public"
    assert closed == [True]


def test_check_releases_profile_if_cancelled_during_login(saved_login_check, monkeypatch):
    checker, page, closed = saved_login_check
    cancelled = [False]
    checker.review_service.stop_requested = lambda: cancelled[0]

    def login(*args):
        cancelled[0] = True
        return True

    monkeypatch.setattr(checker.review_service, "_try_saved_login", login)

    result = checker.check("COSMIC")

    assert result.status == "unknown"
    assert "cancel" in result.message.lower()
    assert closed == [True]


@pytest.mark.parametrize("error_name", ["RuntimeError", "EdgeCdpError", "EdgeCdpTimeout"])
def test_check_does_not_expose_credentials_from_login_exceptions(saved_login_check, monkeypatch, error_name):
    from archer_processor.services.edge_cdp import EdgeCdpError, EdgeCdpTimeout

    checker, page, closed = saved_login_check
    error_type = {"RuntimeError": RuntimeError, "EdgeCdpError": EdgeCdpError,
                  "EdgeCdpTimeout": EdgeCdpTimeout}[error_name]

    def login(*args):
        raise error_type("synthetic-password synthetic-email")

    monkeypatch.setattr(checker.review_service, "_try_saved_login", login)

    result = checker.check("COSMIC")

    assert result.status == "error"
    assert "synthetic-password" not in result.message
    assert "synthetic-email" not in result.message
    assert closed == [True]


@pytest.mark.parametrize("url,menu,form,error,expected", [
    ("https://www.oncokb.org/", True, False, False, "authenticated"),
    ("https://www.oncokb.org/", False, False, False, "unknown"),
    ("https://www.oncokb.org/", "yes", False, False, "unknown"),
    ("https://www.oncokb.org/login", True, False, False, "unknown"),
    ("https://www.oncokb.org/login", True, True, False, "login_required"),
    ("https://www.oncokb.org/", True, False, True, "error"),
    ("https://unrelated.example/", True, False, False, "unknown"),
    ("http://www.oncokb.org/", True, False, False, "unknown"),
])
def test_oncokb_requires_same_evidence_for_manual_and_automatic_checks(
        tmp_path, url, menu, form, error, expected):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    review = BrowserReviewService(profile_root=tmp_path)
    snapshot = dict(url=url, login_form=form, oncokb_account=menu, access_error=error,
                    sign_out=False, mtbp_form=False, franklin_search=False, clinvar_page=False)
    page = SimpleNamespace(url=url, evaluate=lambda *args, **kwargs: snapshot)
    assert BrowserSessionCheckService(review).inspect_page("OncoKB", page).status == expected
    assert review._session_authenticated("OncoKB", page) == (expected == "authenticated")


def test_interactive_clinvar_access_check_requires_verified_page(saved_login_check):
    checker, page, closed = saved_login_check
    page.url = checker.review_service.login_url("ClinVar")
    page.body = "ClinVar"
    page.selectors.clear()
    events = []
    page.requires_recaptcha = lambda: "manual" not in events
    page.show_for_verification = lambda: events.append("shown")
    page.wait_for_timeout = lambda ms: events.append("manual")
    assert checker.inspect_page("ClinVar", page).status == "verification_required"
    checker.on_verification = lambda item: events.append(item.status)
    assert checker.check("ClinVar").status == "public"
    assert events == ["verification_required", "shown", "manual"]
    assert closed == [True]
