from jarvis.config import JarvisConfig

EVENTKIT_FULL_ACCESS = 3


class MacPermissions:
    """The macOS permissions that the features switched on in `config` need.

    `check` returns each needed permission's name with whether the running terminal holds it,
    read without a prompt: Accessibility for `automation.screen` and for the `ui.global_keys`
    transcribe key, Screen Recording for `automation.screen`, Calendars and Reminders for
    `automation.calendar`. `automation_apps` returns the apps whose Automation permission the
    switched-on apps of `jarvis.mac.apps` ask for at their first use; Microphone and Automation have
    no prompt-free check.
    """

    def __init__(self, config: JarvisConfig) -> None:
        self._config = config

    def check(self) -> dict[str, bool]:
        """Returns the granted state of each needed, checkable permission, keyed by its name."""
        import ApplicationServices
        import EventKit
        import Quartz

        config = self._config
        status = EventKit.EKEventStore.authorizationStatusForEntityType_
        granted: dict[str, bool] = {}
        if config.automation.screen or "transcribe" in (config.ui.global_keys or {}):
            granted["Accessibility"] = bool(ApplicationServices.AXIsProcessTrusted())
        if config.automation.screen:
            granted["Screen Recording"] = bool(Quartz.CGPreflightScreenCaptureAccess())
        if config.automation.calendar:
            granted["Calendars"] = status(EventKit.EKEntityTypeEvent) == EVENTKIT_FULL_ACCESS
            granted["Reminders"] = status(EventKit.EKEntityTypeReminder) == EVENTKIT_FULL_ACCESS
        return granted

    def automation_apps(self) -> list[str]:
        """Returns the apps the switched-on `automation` areas control, in the order of `APPS`."""
        from jarvis.mac.apps import APPS

        return [
            name
            for app in APPS
            if getattr(self._config.automation, app.switch)
            for name in app.automation
        ]
