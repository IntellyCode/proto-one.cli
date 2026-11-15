import inspect
import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from AppKit import NSApplication, NSMakeRect
from Foundation import NSDate, NSRunLoop
from WebKit import WKPreferences

from jarvis.panel.panel_content import OFF_FEATURES, PanelContent

FEATURE_PAGE = (
    "<!doctype html><script>"
    "window.reading = {transport: typeof WebTransport, speech: typeof speechSynthesis, "
    "utterance: typeof SpeechSynthesisUtterance, rtc: typeof RTCPeerConnection, "
    "channel: typeof RTCDataChannel, media: typeof navigator.mediaDevices, "
    "location: typeof navigator.geolocation, recognition: typeof webkitSpeechRecognition};"
    "const worker = new Worker(URL.createObjectURL(new Blob("
    "['postMessage(typeof WebTransport)'], {type: 'text/javascript'})));"
    "worker.onmessage = (event) => { window.reading.worker_transport = event.data; };"
    "</script>"
)
READ = "window.reading && window.reading.worker_transport ? JSON.stringify(window.reading) : ''"


def spin_until(done: Callable[[], bool], seconds: float):
    """Runs the main run loop until `done` returns True or `seconds` pass."""
    deadline = time.monotonic() + seconds
    while not done() and time.monotonic() < deadline:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.05))


def test_the_configuration_takes_a_non_persistent_data_store():
    configuration = PanelContent(None).configuration()
    assert configuration.websiteDataStore().isPersistent() is False


def test_every_web_view_takes_the_configuration():
    source = inspect.getsource(PanelContent.web)
    assert "self.configuration()" in source
    assert "WKWebViewConfiguration" not in source


def test_every_switched_off_feature_exists_in_this_webkit():
    keys = {feature.key() for feature in WKPreferences._features()}
    assert set(OFF_FEATURES) <= keys


def test_a_missing_feature_switch_raises(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "jarvis.panel.panel_content.OFF_FEATURES", (*OFF_FEATURES, "NoSuchFeatureEnabled")
    )
    with pytest.raises(ValueError, match="NoSuchFeatureEnabled"):
        PanelContent(None).configuration()


def test_a_page_and_its_worker_read_every_switched_off_feature_as_undefined(tmp_path: Path):
    NSApplication.sharedApplication()
    page = tmp_path / "page.html"
    page.write_text(FEATURE_PAGE)
    web, guard = PanelContent(None).web(str(page), str(tmp_path), NSMakeRect(0, 0, 100, 100))
    reading = ""
    deadline = time.monotonic() + 10
    while not reading and time.monotonic() < deadline:
        answers: list[str] = []
        web.evaluateJavaScript_completionHandler_(
            READ, lambda value, error, received=answers: received.append(value or "")
        )
        spin_until(lambda pending=answers: bool(pending), 2)
        reading = answers[0] if answers else ""
        spin_until(lambda: False, 0.1)
    assert reading, "the page reported nothing within 10 s"
    values = json.loads(reading)
    assert values == {
        "transport": "undefined",
        "speech": "undefined",
        "utterance": "undefined",
        "rtc": "undefined",
        "channel": "undefined",
        "media": "undefined",
        "location": "undefined",
        "recognition": "undefined",
        "worker_transport": "undefined",
    }
    assert guard is not None
