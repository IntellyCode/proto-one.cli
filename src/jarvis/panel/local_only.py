# ruff: noqa: N802
import sys

import objc
from Foundation import NSObject
from WebKit import (
    WKNavigationActionPolicyAllow,
    WKNavigationActionPolicyCancel,
)

from jarvis.panel.local_url import allowed

LOG_CHARS = 200


class LocalOnly(NSObject):
    """The delegate of one web view.

    It loads URLs inside `root`; a navigation outside `root` is cancelled and logged, cut at
    `LOG_CHARS` characters. The decision handler is a block that takes one `NSInteger`, and
    `window.open` returns an object.
    """

    @objc.typedSelector(b"v@:@@@?<v@?q>")
    def webView_decidePolicyForNavigationAction_decisionHandler_(self, web, action, handler):
        """Allows a load inside `root` and cancels every other navigation.

        The handler is called once for every action; an action whose URL fails to parse is
        cancelled.
        """
        url = ""
        try:
            url = str(action.request().URL().absoluteString())
            inside = allowed(url, self.root)
        except Exception:
            inside = False
        if inside:
            handler(WKNavigationActionPolicyAllow)
            return
        print(f"Blocked navigation to {url[:LOG_CHARS]}", file=sys.stderr, flush=True)
        handler(WKNavigationActionPolicyCancel)

    @objc.typedSelector(b"@@:@@@@")
    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
        self, web, configuration, action, features
    ):
        """Returns None for every `window.open`."""
        return None
