from jarvis.machine.macos.permissions import MacPermissions


def switched(config, **automation):
    off = {name: False for name, value in config.automation if isinstance(value, bool)}
    return config.model_copy(
        update={"automation": config.automation.model_copy(update={**off, **automation})}
    )


def test_check_reads_only_the_permissions_of_the_switched_on_features(base_config):
    config = switched(base_config, screen=True, calendar=True)
    config = config.model_copy(update={"ui": config.ui.model_copy(update={"global_keys": None})})
    granted = MacPermissions(config).check()
    assert list(granted) == ["Accessibility", "Screen Recording", "Calendars", "Reminders"]
    assert all(isinstance(value, bool) for value in granted.values())


def test_a_calendar_alone_asks_for_calendars_and_reminders(base_config):
    config = switched(base_config, calendar=True)
    config = config.model_copy(update={"ui": config.ui.model_copy(update={"global_keys": None})})
    assert list(MacPermissions(config).check()) == ["Calendars", "Reminders"]


def test_the_transcribe_key_asks_for_accessibility(base_config):
    keys = {"transcribe": "ctrl+cmd+z"}
    config = switched(base_config)
    config = config.model_copy(update={"ui": config.ui.model_copy(update={"global_keys": keys})})
    granted = MacPermissions(config).check()
    assert list(granted) == ["Accessibility"]


def test_automation_apps_follow_the_switches(base_config):
    config = switched(base_config, mail=True, iwork=True, safari=True)
    assert MacPermissions(config).automation_apps() == [
        "Mail",
        "Safari",
        "Pages",
        "Keynote",
        "Numbers",
    ]
    assert MacPermissions(switched(base_config)).automation_apps() == []
