import ApplicationServices
import EventKit
import Quartz

EVENTKIT_FULL_ACCESS = 3


class MacPermissions:
    """The macOS permissions that the running terminal holds, read without a prompt.

    `check` returns each permission's name with whether it is granted: Accessibility, Screen
    Recording, Input Monitoring, Calendars and Reminders. Microphone and Automation have no
    prompt-free check and ask at their first use.
    """

    def check(self) -> dict[str, bool]:
        """Returns the granted state of each checkable permission, keyed by its name."""
        status = EventKit.EKEventStore.authorizationStatusForEntityType_
        return {
            "Accessibility": bool(ApplicationServices.AXIsProcessTrusted()),
            "Screen Recording": bool(Quartz.CGPreflightScreenCaptureAccess()),
            "Input Monitoring": bool(Quartz.CGPreflightListenEventAccess()),
            "Calendars": status(EventKit.EKEntityTypeEvent) == EVENTKIT_FULL_ACCESS,
            "Reminders": status(EventKit.EKEntityTypeReminder) == EVENTKIT_FULL_ACCESS,
        }
