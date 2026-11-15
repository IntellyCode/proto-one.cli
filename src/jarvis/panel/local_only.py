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
MEASURE = (
    "(()=>{const i=document.images,b=document.body;"
    "if(i.length===1&&b&&b.children.length===1)"
    "return[i[0].naturalWidth/(window.devicePixelRatio||1),"
    "i[0].naturalHeight/(window.devicePixelRatio||1)];"
    "const e=document.documentElement,r=[...b.children].map(c=>c.getBoundingClientRect());"
    "const w=e.scrollWidth>e.clientWidth?e.scrollWidth:Math.max(...r.map(c=>c.right));"
    "const m=parseFloat(getComputedStyle(b).marginBottom)||0;"
    "return[Math.ceil(w+window.scrollX),"
    "Math.ceil(Math.max(...r.map(c=>c.bottom))+m+window.scrollY)]})()"
)


class LocalOnly(NSObject):
    """The delegate of one web view.

    It loads URLs inside `root`; a navigation outside `root` is cancelled and logged, cut at
    `LOG_CHARS` characters. The decision handler is a block that takes one `NSInteger`, and
    `window.open` returns an object. The first finished navigation of a guard measures its page
    with `MEASURE` and hands the two numbers to `on_size`; a later navigation keeps the size the
    panel holds.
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

    @objc.typedSelector(b"v@:@@")
    def webView_didFinishNavigation_(self, web, navigation):
        """Measures the loaded page once and hands its size to `on_size`."""
        on_size = getattr(self, "on_size", None)
        if on_size is None:
            return
        self.on_size = None

        def measured(result, error):
            if error is not None or result is None:
                return
            try:
                width, height = (float(value) for value in result)
            except (TypeError, ValueError):
                return
            if width > 0 and height > 0:
                on_size(width, height)

        web.evaluateJavaScript_completionHandler_(MEASURE, measured)
