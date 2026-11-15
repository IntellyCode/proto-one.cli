from jarvis.mac.field_finder import AX_TIMEOUT_S, MANUAL, FieldFinder
from tests.mac.fake_ax import FakeAx, FakeElement

TEXT_EDIT = "com.apple.TextEdit"


def app_for(ax: FakeAx, field: FakeElement, title: str = "Mail", pid: int = 501) -> FakeElement:
    app = FakeElement(
        attrs={ax.kAXTitleAttribute: title, ax.kAXFocusedUIElementAttribute: field}, pid=pid
    )
    ax.applications[pid] = app
    return app


def text_area(ax: FakeAx, **attrs) -> FakeElement:
    return FakeElement(
        attrs={ax.kAXRoleAttribute: "AXTextArea", ax.kAXSubroleAttribute: "", **attrs},
        settable={ax.kAXSelectedTextAttribute},
        pid=501,
    )


def test_a_focused_text_area_reads_its_field():
    ax = FakeAx()
    app_for(ax, text_area(ax, **{ax.kAXValueAttribute: "Dear Ada"}), "Mail")

    target = FieldFinder(ax).find(501, "com.apple.mail")

    assert target.app == "Mail"
    assert (target.pid, target.bundle_id) == (501, "com.apple.mail")
    assert (target.role, target.settable, target.value) == ("AXTextArea", True, "Dear Ada")
    assert ax.timeout == AX_TIMEOUT_S


def test_a_full_read_is_known():
    ax = FakeAx()
    app_for(ax, text_area(ax))

    assert FieldFinder(ax).find(501, TEXT_EDIT).known is True


def test_a_failed_role_read_is_unknown():
    ax = FakeAx()
    field = text_area(ax)
    field.read_errors = {ax.kAXRoleAttribute: -25204}
    app_for(ax, field)

    target = FieldFinder(ax).find(501, TEXT_EDIT)

    assert (target.known, target.role) == (False, "")


def test_a_failed_subrole_read_is_unknown():
    ax = FakeAx()
    field = text_area(ax)
    field.read_errors = {ax.kAXSubroleAttribute: -25204}
    app_for(ax, field)

    target = FieldFinder(ax).find(501, TEXT_EDIT)

    assert (target.known, target.subrole) == (False, "")


def test_a_missing_subrole_stays_known():
    ax = FakeAx()
    field = FakeElement(
        attrs={ax.kAXRoleAttribute: "AXTextArea"},
        settable={ax.kAXSelectedTextAttribute},
    )
    app_for(ax, field)

    target = FieldFinder(ax).find(501, TEXT_EDIT)

    assert (target.known, target.subrole) == (True, "")


def test_an_electron_app_builds_its_tree():
    ax = FakeAx()
    field = FakeElement(attrs={ax.kAXRoleAttribute: "AXTextArea"}, takes_text=True)
    app = FakeElement(
        attrs={ax.kAXTitleAttribute: "Slack"}, pid=501, builds_tree=True, focused=field
    )
    ax.applications[501] = app

    target = FieldFinder(ax).find(501, "com.tinyspeck.slackmacgap")

    assert (app, MANUAL, True) in ax.writes
    assert (target.element, target.app) == (field, "Slack")


def test_a_code_editor_label_joins_its_title_description_and_role_description():
    ax = FakeAx()
    field = text_area(
        ax,
        **{
            ax.kAXTitleAttribute: "A",
            ax.kAXDescriptionAttribute: "B",
            ax.kAXRoleDescriptionAttribute: "C",
        },
    )
    app_for(ax, field, "Code")

    assert FieldFinder(ax).find(501, "com.microsoft.VSCode").label == "A B C"


def test_an_app_outside_the_code_editors_reads_an_empty_label():
    ax = FakeAx()
    field = text_area(ax, **{ax.kAXDescriptionAttribute: "Terminal input"})
    app_for(ax, field, "Mail")

    assert FieldFinder(ax).find(501, "com.apple.mail").label == ""
