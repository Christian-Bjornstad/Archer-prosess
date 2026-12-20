from dataclasses import replace

import pytest

from archer_processor.gui.widgets.search_plan import SearchPlanDialog
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.capture_areas import EXAMPLES, LayoutChanged
from archer_processor.services.profile_store import connect_folder, save_profile, refresh_profile
from archer_processor.services.settings import AppSettings
from archer_processor.services.source_profiles import decode_profile, encode_profile
from archer_processor.services.survey import apply_survey, dismiss_survey


RULE = {"ClinVar": {"steps": {}, "reject": False, "survey": "No thanks"}}


def test_survey_only_save_reload_and_remove(qt_app):
    d = SearchPlanDialog(AppSettings(), [], {})
    d.database.setCurrentText("ClinVar")
    assert d.survey_choice.currentText() == "Av"
    d.survey_choice.setCurrentText("No thanks")
    assert d.actions == RULE and not d.areas and d.survey_demo.isEnabled()
    d.database.setCurrentText("Franklin")
    assert d.survey_choice.currentText() == "Av"
    d.database.setCurrentText("ClinVar")
    d.save_button.click()
    saved = AppSettings.load()
    assert saved.edge_actions == RULE
    assert decode_profile(encode_profile({}, {}, {}, saved.edge_actions))[-1] == RULE
    again = SearchPlanDialog(saved, [], {})
    again.database.setCurrentText("ClinVar")
    assert again.survey_choice.currentText() == "No thanks"
    again.survey_choice.setCurrentText("Av")
    again.save_button.click()
    assert not AppSettings.load().edge_actions


def test_survey_follows_shared_revision(tmp_path):
    folder = str(tmp_path / "team")
    a = connect_folder(AppSettings(), folder)
    b = connect_folder(AppSettings(), folder)
    save_profile(replace(a, edge_actions=RULE))
    assert refresh_profile(b).edge_actions == RULE


def test_survey_survives_cookie_and_area_changes(qt_app):
    d = SearchPlanDialog(AppSettings(edge_actions=RULE, capture_areas={"ClinVar": ["#summary"]}), [], {})
    d.database.setCurrentText("ClinVar")
    d.reject_box.click()
    d.clear_area()
    assert d.actions["ClinVar"] == dict(RULE["ClinVar"], reject=True)
    d.reset_source()
    assert not d.actions and d.survey_choice.currentText() == "Av"


@pytest.mark.parametrize("label", ["Submit", "Accept all", "No thanks;click()", None, [], 1])
def test_import_only_allows_known_opt_out_labels(label):
    with pytest.raises(ValueError):
        encode_profile({}, {}, {}, {"ClinVar": dict(RULE["ClinVar"], survey=label)})


class Page:
    url = EXAMPLES["ClinVar"]
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def evaluate(self, script):
        self.calls.append(script)
        return next(self.responses)

    def wait_for_timeout(self, ms):
        pass


def test_delayed_survey_on_active_source_only():
    p = Page("absent", "clicked", "blocked", "absent")
    service = BrowserReviewService(edge_actions=RULE)
    service._apply_dialog_rules(p, "Franklin")
    assert not p.calls
    service._apply_dialog_rules(p, "ClinVar")
    assert p.survey_rule == ("ClinVar", "No thanks")
    assert dismiss_survey(p, *p.survey_rule)
    assert len(p.calls) == 4


@pytest.mark.parametrize("url", ["https://www.ncbi.nlm.nih.gov/login", "http://www.ncbi.nlm.nih.gov/clinvar/",
                                 "https://www.ncbi.nlm.nih.gov.invalid/clinvar/", EXAMPLES["Franklin"]])
def test_survey_not_run_outside_source(url):
    p = Page()
    p.url = url
    apply_survey(p, "ClinVar", "No thanks")
    assert not p.calls


@pytest.mark.parametrize("responses", [("blocked",), ("navigated",), ("clicked", "navigated"),
                                        ("clicked",) + ("blocked",) * 10])
def test_survey_does_not_retry_an_ambiguous_click(responses):
    p = Page(*responses)
    with pytest.raises(LayoutChanged):
        apply_survey(p, "ClinVar", "No thanks")
    assert len(p.calls) == len(responses)


def test_editor_can_set_survey_without_changing_frames(qt_app, monkeypatch):
    from archer_processor.gui.widgets import search_plan
    from time import monotonic, sleep

    settings = AppSettings(capture_areas={"ClinVar": ["#summary"]})
    d = SearchPlanDialog(settings, [], {})
    d.database.setCurrentText("ClinVar")
    monkeypatch.setattr(search_plan, "example_session", lambda *a, **kw: {"survey": "No thanks"})
    d.pick_button.click()
    end = monotonic() + 3
    while d.worker and monotonic() < end:
        qt_app.processEvents()
        sleep(.01)
    assert not d.worker
    assert d.survey_choice.currentText() == "No thanks"
    assert d.areas == settings.capture_areas
    assert not settings.edge_actions
    assert d.actions == RULE
    d.reject()
