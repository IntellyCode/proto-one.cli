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
MIN_ZOOM = 0.5
SCALE = (
    "(()=>{const e=document.documentElement,b=document.body;"
    "if(e.tagName.toLowerCase()==='svg'){const v=e.viewBox&&e.viewBox.baseVal;"
    "const r=v&&v.width?v.width/v.height:(e.width.baseVal.value/e.height.baseVal.value)||0;"
    "if(!(v&&v.width)&&r)e.setAttribute('viewBox',"
    "'0 0 '+e.width.baseVal.value+' '+e.height.baseVal.value);"
    "e.setAttribute('width','100%');e.setAttribute('height','100%');return r}"
    "if(!b)return 0;"
    "const one=b.children.length===1?b.children[0]:null;"
    "if(one&&(one.tagName==='IMG'||one.tagName.toLowerCase()==='svg')){"
    "e.style.height=b.style.height='100%';b.style.margin='0';"
    "one.style.cssText+=';display:block;width:100%;height:100%;object-fit:contain';"
    "if(one.tagName==='IMG')return one.naturalWidth/one.naturalHeight;"
    "const v=one.viewBox&&one.viewBox.baseVal;return v&&v.width?v.width/v.height:0}"
    "e.style.zoom=1;const w=Math.max(e.scrollWidth,1),h=Math.max(e.scrollHeight,1);"
    "const fit=()=>{const z=Math.min(innerWidth/w,innerHeight/h);"
    f"e.style.zoom=z<{MIN_ZOOM}?Math.min(innerWidth/w,1):z}};"
    "fit();addEventListener('resize',fit);return 0})()"
)


class LocalOnly(NSObject):
    """The delegate of one web view.

    It loads URLs inside `root`; a navigation outside `root` is cancelled and logged, cut at
    `LOG_CHARS` characters. The decision handler is a block that takes one `NSInteger`, and
    `window.open` returns an object. Every finished navigation runs `SCALE`: a lone picture or SVG
    fills the window at its own aspect ratio, and a page zooms to fit the window as it resizes,
    fitting its width and scrolling once the fit would shrink it below `MIN_ZOOM`. The first
    finished navigation of a guard hands a picture's aspect ratio to `on_size`.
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
        """Scales the loaded page to its window and hands a picture's ratio to `on_size` once."""
        on_size = getattr(self, "on_size", None)
        self.on_size = None

        def scaled(result, error):
            if on_size is not None and error is None and isinstance(result, (int, float)):
                if result > 0:
                    on_size(float(result))

        web.evaluateJavaScript_completionHandler_(SCALE, scaled)
