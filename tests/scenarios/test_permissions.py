"""Which tools System 1, an agent and a one-shot session hold, and how each call is let through.

A tool is `approved` (runs at once), `judged` (the classifier decides) or `closed`. The rows
marked as expected failures state what `permissions: safe` is to close: Jarvis looks and changes
nothing, while his own memory and reminders keep working.
"""

import pytest

from tests.rig.capture import open_sessions
from tests.rig.permission import PREFIX, served, standing

SAFE_STEP = "passes with step 9, `safe` closes what acts (T2)"

BUILTIN_READ = "Read Glob Grep ToolSearch Skill".split()
BUILTIN_ACT = "Write Edit NotebookEdit Bash".split()
BUILTIN_WEB = "WebSearch WebFetch".split()
LONG_WORK = "Agent Monitor SendMessage CronCreate".split()

LOOK = """reminders_lists reminders_completed calendar_calendars calendar_events mail_accounts
mail_mailboxes mail_list mail_unread mail_search mail_thread mail_read mail_check mail_drafts
music_now_playing music_search music_playlists music_playlist_tracks spotify_now_playing
whatsapp_chats safari_tabs safari_read safari_find safari_links safari_bookmarks terminal_read
terminal_windows books_search books_contents books_read books_highlights iwork_documents
iwork_read look_at_screen list_sessions sessions_recent read_session watch_session""".split()

OWN = """speak reload shut_down chime off_record lexicon_correct owner_name hold_intention
list_intentions drop_intention recall_thread agent_start agent_list agent_read agent_message
agent_answer agent_interrupt agent_stop agent_delete""".split()

VIEW = """reminders_open whatsapp_open whatsapp_scroll safari_open safari_navigate safari_scroll
safari_close_tab show_app iwork_close""".split()
"""Tools that move what an app shows: `safe` leaves them open to decision."""

CHANGE = """reminder_add reminder_edit reminder_done reminder_flag reminders_list_add
reminders_list_rename calendar_add calendar_edit calendar_create calendar_rename mail_mark
mail_move mail_copy mail_mailbox_add mail_draft_open mail_draft_text mail_draft_save
music_control music_set music_play music_playlist_create music_playlist_rename
music_playlist_add music_rate music_airplay music_eq spotify_control spotify_set spotify_play
safari_fill safari_upload iwork_create iwork_save iwork_export pages_edit keynote_edit
numbers_edit type_text copy_text""".split()

JUDGED = """reminder_delete reminders_list_delete calendar_delete calendar_remove mail_delete
mail_mailbox_delete mail_draft_discard mail_draft_delete mail_settings music_playlist_remove
music_playlist_delete whatsapp_call safari_click safari_js terminal_run terminal_type
iwork_delete message_session interrupt_session""".split()

SEND = "mail_send mail_redirect whatsapp_send whatsapp_send_file safari_submit".split()

SYSTEM1 = [*LOOK, *OWN, *VIEW, *CHANGE, *JUDGED, *SEND]

AGENT = """reminders_lists reminders_completed calendar_calendars calendar_events mail_accounts
mail_mailboxes mail_list mail_unread mail_search mail_thread mail_read mail_check whatsapp_chats
safari_tabs safari_read safari_find safari_links safari_bookmarks safari_open safari_navigate
safari_scroll safari_close_tab books_search books_contents books_read books_highlights
escalate""".split()


@pytest.fixture(scope="module")
def opened(base_config, tmp_path_factory):
    """The sessions of one run per permission mode, started on first use."""
    runs = {}

    def of(mode: str):
        if mode not in runs:
            root = tmp_path_factory.mktemp(mode).resolve()
            runs[mode] = open_sessions(base_config, mode, root)
        return runs[mode]

    return of


def full(name: str) -> str:
    return name if name[0].isupper() else PREFIX + name


def auto_system1(name: str) -> str:
    if name in LONG_WORK:
        return "closed"
    return "judged" if name in [*BUILTIN_ACT, *BUILTIN_WEB, *JUDGED, *SEND] else "approved"


def auto_agent(name: str) -> str:
    if name in [*BUILTIN_READ, *AGENT]:
        return "approved"
    return "judged" if name in [*BUILTIN_ACT, *BUILTIN_WEB] else "closed"


def test_every_served_tool_has_a_row(opened):
    for mode in ("safe", "auto"):
        assert sorted(served(opened(mode).system1)) == sorted(SYSTEM1)
        assert sorted(served(opened(mode).agent)) == sorted(AGENT)


@pytest.mark.parametrize("name", [*BUILTIN_READ, *BUILTIN_ACT, *BUILTIN_WEB, *LONG_WORK, *SYSTEM1])
def test_under_auto_system1(opened, name):
    assert standing(opened("auto").system1, full(name)) == auto_system1(name)


@pytest.mark.parametrize("name", [*BUILTIN_READ, *BUILTIN_ACT, *BUILTIN_WEB, *LONG_WORK, *SYSTEM1])
def test_under_auto_an_agent(opened, name):
    assert standing(opened("auto").agent, full(name)) == auto_agent(name)


def wanted_closed(names: list[str]) -> list:
    """The rows `safe` is to close; today it approves them."""
    mark = pytest.mark.xfail(strict=True, reason=SAFE_STEP)
    return [pytest.param(name, marks=mark) for name in names]


@pytest.mark.parametrize("name", [*BUILTIN_READ, *LOOK, *OWN])
def test_under_safe_system1_looks_and_keeps_its_memory(opened, name):
    assert standing(opened("safe").system1, full(name)) == "approved"


@pytest.mark.parametrize(
    "name", [*BUILTIN_ACT, *LONG_WORK, *wanted_closed([*CHANGE, *JUDGED, *SEND])]
)
def test_under_safe_system1_changes_nothing(opened, name):
    assert standing(opened("safe").system1, full(name)) == "closed"


@pytest.mark.parametrize("name", [*BUILTIN_READ, *AGENT])
def test_under_safe_an_agent_reads(opened, name):
    assert standing(opened("safe").agent, full(name)) == "approved"


@pytest.mark.parametrize(
    "name",
    ["Write", "Edit", "NotebookEdit", *wanted_closed(["Bash"]), *LONG_WORK, *CHANGE, *SEND],
)
def test_under_safe_an_agent_changes_nothing(opened, name):
    assert standing(opened("safe").agent, full(name)) == "closed"


@pytest.mark.parametrize("mode", ["safe", "auto"])
def test_a_one_shot_session_holds_no_tool(opened, mode):
    passes = opened(mode).passes
    assert passes
    for options in passes:
        assert (options.tools, options.allowed_tools, served(options)) == ([], [], [])
