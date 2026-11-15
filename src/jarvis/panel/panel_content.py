from typing import Any

from AppKit import NSURL, NSColor, NSViewHeightSizable, NSViewWidthSizable
from ModelIO import MDLAsset
from SceneKit import SCNCamera, SCNNode, SCNScene, SCNVector3, SCNView
from WebKit import (
    WKAudiovisualMediaTypeAll,
    WKPreferences,
    WKWebsiteDataStore,
    WKWebView,
    WKWebViewConfiguration,
)

from jarvis.panel.local_only import LocalOnly
from jarvis.panel.panel_geometry import camera_place

OFF_FEATURES = (
    "WebTransportEnabled",
    "SpeechSynthesisAPIEnabled",
    "SpeechRecognitionEnabled",
    "PeerConnectionEnabled",
    "MediaDevicesEnabled",
    "ScreenCaptureEnabled",
    "GeolocationAPIEnabled",
    "LinkDNSPrefetchEnabled",
    "LinkPreconnect",
    "LinkPreconnectEarlyHintsEnabled",
    "LinkPrefetchEnabled",
    "SpeculationRulesPrefetchEnabled",
)


class PanelContent:
    """Builds a panel's content view: a web view for pages and pictures, a scene view for models.

    Every web view takes `configuration`: the content rule list `rules`, which blocks network
    loads, the WebKit features in `OFF_FEATURES` switched off for the page, its frames and its
    workers, media that plays only after a click, and a non-persistent data store; it carries a
    `LocalOnly` delegate bounded to the page's folder. A WebKit that lacks a feature in
    `OFF_FEATURES` makes `configuration` raise `ValueError`, so every page and picture show
    answers a `load:` error.
    A model loads through ModelIO into a SceneKit scene with default lighting, mouse camera
    control and a camera framing the model.
    """

    def __init__(self, rules: Any):
        self._rules = rules

    def configuration(self) -> WKWebViewConfiguration:
        """Returns the configuration every panel web view takes.

        It carries the content rule list `rules` when one compiled, every feature of
        `OFF_FEATURES` switched off through `WKPreferences`, every media type set to play after a
        click, and a non-persistent website data store.

        Raises:
            ValueError: When this WebKit lacks a feature of `OFF_FEATURES`.
        """
        features = {feature.key(): feature for feature in WKPreferences._features()}
        missing = [key for key in OFF_FEATURES if key not in features]
        if missing:
            raise ValueError(f"this WebKit lacks the feature switches {', '.join(missing)}")
        configuration = WKWebViewConfiguration.alloc().init()
        configuration.setWebsiteDataStore_(WKWebsiteDataStore.nonPersistentDataStore())
        configuration.setMediaTypesRequiringUserActionForPlayback_(WKAudiovisualMediaTypeAll)
        preferences = configuration.preferences()
        for key in OFF_FEATURES:
            preferences._setEnabled_forFeature_(False, features[key])
        controller = configuration.userContentController()
        if self._rules is not None:
            controller.addContentRuleList_(self._rules)
        return configuration

    def web(self, file: str, root: str, frame: Any) -> tuple[WKWebView, LocalOnly]:
        """Returns the web view that loads `file` and the delegate that keeps it inside `root`.

        Args:
            file: The page or picture the view loads.
            root: The folder the page may read.
            frame: The view's frame as an `NSRect`.

        Returns:
            The web view and its `LocalOnly` delegate.
        """
        configuration = self.configuration()
        web = WKWebView.alloc().initWithFrame_configuration_(frame, configuration)
        guard = LocalOnly.alloc().init()
        guard.root = root
        web.setNavigationDelegate_(guard)
        web.setUIDelegate_(guard)
        web.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
        web.loadFileURL_allowingReadAccessToURL_(
            NSURL.fileURLWithPath_(file), NSURL.fileURLWithPath_isDirectory_(root, True)
        )
        return web, guard

    def model(self, file: str, frame: Any) -> SCNView:
        """Returns the scene view that shows `file` from a camera framing its bounds.

        Args:
            file: The model file the view loads.
            frame: The view's frame as an `NSRect`.

        Returns:
            The scene view that shows the model.
        """
        asset = MDLAsset.alloc().initWithURL_(NSURL.fileURLWithPath_(file))
        if asset.count() == 0:
            raise ValueError("the model file holds 0 triangles")
        scene = SCNScene.sceneWithMDLAsset_(asset)
        _, low, high = scene.rootNode().getBoundingBoxMin_max_(None, None)
        center, distance = camera_place((low.x, low.y, low.z), (high.x, high.y, high.z))
        camera = SCNCamera.camera()
        camera.setZNear_(distance / 100)
        camera.setZFar_(distance * 10)
        node = SCNNode.node()
        node.setCamera_(camera)
        node.setPosition_(SCNVector3(center[0], center[1], center[2] + distance))
        scene.rootNode().addChildNode_(node)
        view = SCNView.alloc().initWithFrame_options_(frame, None)
        view.setScene_(scene)
        view.setPointOfView_(node)
        view.setAllowsCameraControl_(True)
        view.setAutoenablesDefaultLighting_(True)
        view.setBackgroundColor_(NSColor.windowBackgroundColor())
        view.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
        return view
