import json
from pathlib import Path

from PIL import Image, ImageDraw
import pytest

from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.settings import AppSettings


def example():
    return VariantRecord(Path("local.tsv"), 2, "DEMO", "GENE", "NM_999999.1:c.10A>T", "p.K4*",
                         genomic_location="chr17:1000", ref_allele="A", alt_allele="T")


def area(key, x, y, w=600, h=140):
    return dict(key=key, x=x, y=y, width=w, height=h)


class RecordPage:
    url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/123/"
    text = "NM_999999.1(GENE):c.10A>T\nVariation ID: 123 Accession: VCV000000123.1\n17: 1000 (GRCh37)"
    def __init__(self):
        self.boxes = [area("#title", 30, 100), area("section.summary", 20, 580)]
        self.images = []

    def evaluate(self, script):
        return dict(width=1400, height=1000, boxes=self.boxes)

    def get_by_role(self, *args, **kwargs):
        return self

    def count(self):
        return 0

    def evaluate_all(self, script):
        return []

    def goto(self, url, **kwargs):
        pass

    def locator(self, selector):
        assert selector == "body" or selector.startswith("#onetrust")
        return self

    def inner_text(self, **kwargs):
        return self.text

    def screenshot(self, *, path, clip):
        self.images.append(clip)
        image = Image.new("RGB", (620, 600), "white")
        ImageDraw.Draw(image).rectangle((40, 20, 580, 100), fill="navy")
        image.save(path)


def test_custom_area_follows_changed_position_and_preserves_identity(tmp_path):
    prefs = {"ClinVar": ["#title", "section.summary"]}
    service = BrowserReviewService(capture_areas=prefs)
    page = RecordPage()
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert result.status == "found"
    assert result.raw["identity_verification"]["accepted"]
    assert page.images == [dict(x=20, y=100, width=610, height=620)]
    assert result.raw["capture_area"] == prefs["ClinVar"]
    assert result.raw["screenshots"][0]["label"] != "Classification summary"
    page.boxes[1]["y"] += 90
    service._lookup_clinvar_variant(page, example(), tmp_path)
    assert page.images[-1]["height"] == 710


@pytest.mark.parametrize("mode", ["missing", "ambiguous", "wrong_site", "reversed", "blank"])
def test_invalid_capture_is_retryable_without_attaching_a_wrong_image(mode, tmp_path):
    page = RecordPage()
    if mode == "missing":
        page.boxes.pop()
    elif mode == "ambiguous":
        page.boxes.append(page.boxes[-1])
    elif mode == "wrong_site":
        page.url = "https://example.org/clinvar/variation/123/"
    elif mode == "reversed":
        page.boxes[1]["y"] = 5
    elif mode == "blank":
        page.screenshot = lambda **kwargs: Image.new("RGB", (600, 300), "white").save(kwargs["path"])
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title", "section.summary"]})
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert result.status in {"partial_capture", "error"}
    assert result.raw["query_attempts"] == ["GENE K4*"]
    assert not result.raw.get("screenshots")
    assert not list(tmp_path.glob("*.png"))


def test_oncokb_checks_the_record_before_taking_a_custom_image(tmp_path):
    page = RecordPage()
    page.url = "https://www.oncokb.org/gene/GENE/somatic/K4*"
    service = BrowserReviewService(capture_areas={"OncoKB": ["section.summary"]})
    page.text = "OTHER K4*\nVariant Overview\nOncogenicity\nUnknown"
    mismatch = service._capture_result("OncoKB", example(), page, tmp_path)
    assert mismatch.status == "identity_mismatch"
    assert page.images == []
    page.text = page.text.replace("OTHER", "GENE")
    result = service._capture_result("OncoKB", example(), page, tmp_path)
    assert result.status == "found"
    assert page.images == [dict(x=20, y=580, width=600, height=140)]


@pytest.mark.parametrize("invalid", [
    {"ClinVar": ["#foo,body"]}, {"ClinVar": []}, {"ClinVar": ["body"]},
    {"ClinVar": ["#first", "#next", "#third"]}, {"MTBP": ["#title"]},
    {"ClinVar": ["#a", "#a"]}, {"ClinVar": ["#one", None]},
])
def test_unsafe_or_unusable_capture_configuration_is_rejected(invalid):
    path = AppSettings.config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(capture_areas=invalid)))
    settings = AppSettings.load()
    assert settings.capture_areas == {}
    assert settings.load_warnings


def test_preview_waits_for_user_verification_and_rejects_redirect(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from archer_processor.services.capture_areas import preview_sections
    from archer_processor.services import edge_cdp
    class Page(RecordPage):
        def __init__(self):
            super().__init__()
            self.chromium = self
            self.polls = 0
            self.front = False

        def launch_persistent_context(self, directory, **kwargs):
            self.background = kwargs["background"]
            return self

        def new_page(self):
            return self

        def goto(self, url, **kwargs):
            self.url = url

        def bring_to_front(self):
            self.front = True

        def wait_for_timeout(self, ms):
            pass

        def inner_text(self, **kwargs):
            self.polls += 1
            return "Checking your browser" if self.polls < 34 else self.text

        def preview_png(self, width, height):
            self.url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/456/"
            return b"unrelated page"

    page = Page()

    @contextmanager
    def runtime():
        yield page
    monkeypatch.setattr(edge_cdp, "sync_edge_cdp", runtime)
    with pytest.raises(ValueError, match="eksempelsiden"):
        preview_sections(tmp_path, "ClinVar")
    assert not page.background and page.front
    assert page.polls >= 34


def test_new_result_page_must_not_be_swapped_after_identity_check(tmp_path):
    page = RecordPage()
    page.url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/456/"
    evidence = DatabaseEvidence("ClinVar", "found", url="https://www.ncbi.nlm.nih.gov/clinvar/variation/123/")
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title"]})
    result = service._capture_clinvar_result(example(), evidence, page, tmp_path)
    assert result.status == "partial_capture"
    assert not page.images


def test_multiple_areas_are_ordered_and_missing_second_is_incomplete(tmp_path):
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title"], "ClinVar:2": ["section.summary"]})
    page = RecordPage()
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert result.status == "found"
    assert [clip["y"] for clip in page.images] == [100, 580]
    paths = {Path(entry["path"]) for entry in result.raw["screenshots"]}
    assert len(paths) == 2 and all(p.is_file() for p in paths)
    page.boxes.pop()
    failed = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert failed.status == "partial_capture"
    assert "2/2" in failed.summary
    assert not failed.raw.get("screenshots")


def test_disallow_missing_area_slots():
    from archer_processor.services.capture_areas import valid_areas
    assert not valid_areas({"ClinVar:2": ["#title"]})
    assert not valid_areas({"ClinVar": ["#title"], "ClinVar:3": ["#info"]})


def test_franklin_uses_custom_capture_only_after_identity_match(tmp_path):
    page = RecordPage()
    page.url = "https://franklin.genoox.com/clinical-db/variant/snpTumor/chr17-1000-A-T"
    page.text = "GENE c.10A>T\nSuggested classification\nUncertain"
    service = BrowserReviewService(capture_areas={"Franklin": ["#title"]})
    result = service._capture_result("Franklin", example(), page, tmp_path)
    assert result.status == "found"
    assert len(page.images) == 1
    page.url = page.url.replace("1000", "1001")
    assert service._capture_result("Franklin", example(), page, tmp_path).status == "identity_mismatch"
    assert len(page.images) == 1


def test_changed_structure_requires_review_before_capture(tmp_path):
    page = RecordPage()
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title"]}, capture_signatures={"ClinVar": "0"*64})
    item = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert item.status == "partial_capture" and item.raw["layout_warning"]
    assert not page.images


def test_observed_change_comes_from_matched_record(tmp_path):
    from archer_processor.gui.widgets.search_plan import observed_identity
    page = RecordPage()
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title"], "OncoKB": ["#title"]})
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert "c.10A>T" in observed_identity(result)
    page.url = "https://www.oncokb.org/gene/GENE/somatic/K4*"
    page.text = "GENE K4*\nVariant Overview\nOncogenicity\nUnknown"
    result = service._capture_result("OncoKB", example(), page, tmp_path)
    assert "GENE K4*" in observed_identity(result)


def test_blank_custom_frame_waits_and_checks_identity_again(tmp_path):
    service = BrowserReviewService(capture_areas={"ClinVar":["#title"]})
    page = RecordPage()
    waited = []
    page.wait_for_timeout = waited.append
    def capture(path,clip):
        if not waited:
            Image.new("RGB",(600,300),"white").save(path)
        else:
            RecordPage.screenshot(page,path=path,clip=clip)
    page.screenshot = capture
    result = service._lookup_clinvar_variant(page,example(),tmp_path)
    assert result.status == "found"
    assert waited and len(page.images) == 1


def test_default_clinvar_capture_failure_reports_first_frame(tmp_path, monkeypatch):
    service = BrowserReviewService()
    def fail(*args, **kwargs):
        raise RuntimeError("missing summary")
    monkeypatch.setattr(service, "_capture_clinvar_result",fail)
    result = service._lookup_clinvar_variant(RecordPage(), example(), tmp_path)
    assert result.status == "partial_capture" and result.raw["failed_frame"] == 1
    assert result.raw["lookup_status"] == "found"


@pytest.mark.parametrize("movement", ["once", "continuous", "redirect"])
def test_retry_only_stable_frames_on_same_record(tmp_path, movement):
    page = RecordPage()
    page.wait_for_timeout = lambda ms: None

    def capture(path, clip):
        RecordPage.screenshot(page, path=path, clip=clip)
        if movement == "redirect":
            page.url = page.url.replace("123/", "456/")
        elif movement == "continuous" or len(page.images) == 1:
            page.boxes[0]["y"] += 50

    page.screenshot = capture
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title"]})
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    if movement == "once":
        assert result.status == "found"
        assert [clip["y"] for clip in page.images] == [100, 150]
    else:
        assert result.status == "partial_capture"
        assert not list(tmp_path.glob("*.png"))
        assert len(page.images) == (1 if movement == "redirect" else 3)


def test_same_url_wrong_clinvar_record_preserves_original(tmp_path):
    from archer_processor.services.capture_areas import capture_selected, LayoutChanged
    from archer_processor.services.capture_validation import validate_capture
    page = RecordPage()
    page.evaluate = lambda script: dict(width=1400, height=1000, boxes=page.boxes,
                                        record="456" if page.images else "123")
    target = tmp_path / "frame.png"
    target.write_bytes(b"original")
    with pytest.raises(LayoutChanged, match="annen variant"):
        capture_selected(page, "ClinVar", ["#title"], target, validate_capture)
    assert target.read_bytes() == b"original"
    assert not list(tmp_path.glob("*.pending.png"))


def test_low_content_then_layout_shift(tmp_path):
    from archer_processor.services.capture_areas import capture_selected
    from archer_processor.services.capture_validation import validate_capture
    page = RecordPage()
    def capture(path, clip):
        if not page.images:
            page.images.append(clip)
            Image.new("RGB", (600,300), "white").save(path)
        else:
            RecordPage.screenshot(page, path=path, clip=clip)
    def wait(ms):
        if ms == 1500:
            page.boxes[0]["y"] += 80
    page.wait_for_timeout = wait
    page.screenshot = capture
    capture_selected(page, "ClinVar", ["#title"], tmp_path / "frame.png", validate_capture)
    assert [box["y"] for box in page.images] == [100,180]


@pytest.mark.parametrize("outcome", ["resume", "cancel", "wrong_record"])
def test_clinvar_example_waits_in_same_tab_for_manual_check(outcome):
    from archer_processor.services.capture_areas import EXAMPLES, prepare_example

    class Page:
        polls = visits = 0

        def goto(self, url, **kwargs):
            self.visits += 1
            self.url = url

        def bring_to_front(self):
            pass

        def evaluate(self, script):
            if "document.title" in script:
                return self.polls < 800

        def wait_for_timeout(self, ms):
            self.polls += 1
            if outcome == "wrong_record":
                self.url = EXAMPLES["ClinVar"].replace("12374", "99999")

        def locator(self, selector):
            assert self.polls >= 800
            return self

        def inner_text(self, **kwargs):
            return "Variation ID"

    page = Page()
    states = []

    def run():
        return prepare_example(page, "ClinVar", lambda: outcome == "cancel" and page.polls > 2,
                               editing=True, on_check=states.append)

    if outcome == "resume":
        assert run() == EXAMPLES["ClinVar"]
    elif outcome == "cancel":
        with pytest.raises(InterruptedError):
            run()
    elif outcome == "wrong_record":
        with pytest.raises(ValueError, match="forlatt"):
            run()
    assert page.visits == 1
    assert states == ([True, False] if outcome in ("resume", "wrong_record") else [True])


@pytest.mark.parametrize("overlay_y, expected", [(0, "found"), (510, "partial_capture")])
def test_clinvar_dialog_over_selected_area_is_rejected(tmp_path, overlay_y, expected):
    class Page(RecordPage):
        def evaluate(self, script):
            return {**super().evaluate(script), "obstacles": [area("#dialog", 50, overlay_y, 400, 90)]}

    page = Page()
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title", "section.summary"]})
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert result.status == expected
    if expected == "partial_capture":
        assert not page.images
        assert not list(tmp_path.rglob("*.png"))


def test_clinvar_popup_during_capture_discards_first_image(tmp_path):
    class Page(RecordPage):
        popup = False

        def evaluate(self, script):
            obstacles = [area("#dialog", 50, 125)] if self.popup else []
            return {**super().evaluate(script), "obstacles": obstacles}

        def screenshot(self, **kwargs):
            super().screenshot(**kwargs)
            if len(self.images) == 1:
                self.popup = True
                Path(kwargs["path"]).write_bytes(b"obscured")

        def wait_for_timeout(self, ms):
            self.popup = False

    page = Page()
    service = BrowserReviewService(capture_areas={"ClinVar": ["#title", "section.summary"]})
    result = service._lookup_clinvar_variant(page, example(), tmp_path)
    assert result.status == "found"
    assert len(page.images) == 2
    assert not list(tmp_path.rglob("*.pending.png"))
    with Image.open(result.raw["screenshot"]) as image:
        image.verify()
