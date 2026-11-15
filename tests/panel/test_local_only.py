from types import SimpleNamespace

from jarvis.panel.local_only import LocalOnly

DECISION = "webView_decidePolicyForNavigationAction_decisionHandler_"


def action(url: str) -> SimpleNamespace:
    """Returns a stand-in for a navigation action that asks for `url`."""
    return SimpleNamespace(
        request=lambda: SimpleNamespace(
            URL=lambda: SimpleNamespace(absoluteString=lambda: url)
        )
    )


def guard() -> LocalOnly:
    """Returns a delegate bounded to `/tmp/show/K-1`."""
    delegate = LocalOnly.alloc().init()
    delegate.root = "/tmp/show/K-1"
    return delegate


def test_the_decision_handler_carries_a_block_signature():
    metadata = getattr(LocalOnly, DECISION).__metadata__()
    assert metadata["full_signature"] == b"v@:@@@?<v@?q>"
    assert "callable" in metadata["arguments"][4]


def test_a_load_inside_the_root_calls_the_handler_with_allow():
    answers = []
    getattr(guard(), DECISION)(None, action("file:///tmp/show/K-1/page.html"), answers.append)
    assert answers == [1]


def test_a_navigation_outside_the_root_calls_the_handler_with_cancel():
    answers = []
    getattr(guard(), DECISION)(None, action("https://example.com/x"), answers.append)
    assert answers == [0]


def test_window_open_returns_nothing_and_keeps_its_object_signature():
    name = "webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_"
    assert getattr(LocalOnly, name).__metadata__()["full_signature"] == b"@@:@@@@"
    assert getattr(guard(), name)(None, None, None, None) is None


def test_a_navigation_whose_url_cannot_be_read_calls_the_handler_with_cancel():
    answers = []
    broken = SimpleNamespace(request=lambda: SimpleNamespace(URL=lambda: None))
    getattr(guard(), DECISION)(None, broken, answers.append)
    assert answers == [0]


def test_a_blocked_navigation_logs_its_url(capsys):
    delegate = LocalOnly.alloc().init()
    delegate.root = "/x"
    answers = []
    getattr(delegate, DECISION)(None, action("file:x/a"), answers.append)
    assert answers == [0]
    assert "file:x/a" in capsys.readouterr().err
