from pathlib import Path

import pytest

from archer_processor.services.browser_review import BrowserReviewCancelled, BrowserReviewService
from archer_processor.services.capture_areas import LayoutChanged
from archer_processor.services.capture_validation import CaptureValidation


class Panel:
    url = "https://franklin.genoox.com/clinical-db/variant/snp/example?app=assessment-tools"
    elapsed = 0
    shots = 0

    def wait_for_timeout(self, ms):
        self.elapsed += ms

    def bounding_box(self):
        return dict(x=10, y=80, width=600, height=60)

    def evaluate(self, script):
        return dict(x=10, y=80, width=600, height=236, text="Score", bars=[42], pending=False)

    def screenshot(self, path, clip):
        self.shots += 1
        Path(path).write_bytes(str(self.shots).encode())


def capture(panel, directory, label="Predictions", **kwargs):
    service = BrowserReviewService(
        capture_validator=lambda path: CaptureValidation(True, "ok", 600, 236, 10), **kwargs
    )
    path = directory / "capture.png"
    service._capture_franklin_panel(panel, panel, panel, label, panel.url, path)
    return path


def test_loading_then_gray_then_changing_bars_at_constant_height(tmp_path):
    class Delayed(Panel):
        def evaluate(self, script):
            if self.elapsed < 2000:
                return None
            return dict(super().evaluate(script), pending=self.elapsed < 6500,
                        bars=[41 if self.elapsed < 8000 else 42])

    panel = Delayed()
    capture(panel, tmp_path)
    assert panel.elapsed == 10000
    assert panel.shots == 1


def test_change_during_screenshot_discards_first_frame(tmp_path):
    class Repaint(Panel):
        def evaluate(self, script):
            return dict(super().evaluate(script), bars=[41 if not self.shots else 42])

    panel = Repaint()
    assert capture(panel, tmp_path).read_bytes() == b"2"
    assert panel.shots == 2


class Gray(Panel):
    def evaluate(self, script):
        return dict(super().evaluate(script), pending=True, allUnavailable=True, bars=[0], text="N/A")


def test_unresolved_predictions_never_replace_previous_file(tmp_path):
    path = tmp_path / "capture.png"
    path.write_bytes(b"previous")
    panel = Gray()
    with pytest.raises(TimeoutError, match="Predictions"):
        capture(panel, tmp_path)
    assert panel.shots == 0
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"previous"


def test_population_all_na_is_allowed_after_extended_wait(tmp_path):
    panel = Gray()
    capture(panel, tmp_path, "Population frequencies")
    assert panel.elapsed == 12000


def test_stop_during_loading(tmp_path):
    panel = Gray()
    with pytest.raises(BrowserReviewCancelled):
        capture(panel, tmp_path, stop_requested=lambda: panel.elapsed >= 750)
    assert panel.elapsed == 750 and not panel.shots


def test_navigation_during_screenshot_rejected(tmp_path):
    class Redirect(Panel):
        def screenshot(self, **kwargs):
            super().screenshot(**kwargs)
            self.url = "https://franklin.genoox.com/login"

    with pytest.raises(LayoutChanged):
        capture(Redirect(), tmp_path)
    assert not list(tmp_path.iterdir())
