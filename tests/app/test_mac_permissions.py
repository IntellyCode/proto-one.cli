from jarvis.app.mac_permissions import MacPermissions


def test_check_reads_every_permission_without_a_prompt():
    granted = MacPermissions().check()
    assert list(granted) == [
        "Accessibility",
        "Screen Recording",
        "Input Monitoring",
        "Calendars",
        "Reminders",
    ]
    assert all(isinstance(value, bool) for value in granted.values())
