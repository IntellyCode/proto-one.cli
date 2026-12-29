# Decisions: The screen

- Three views on one visual language; the screen learns everything from bus events (D-517).
- The owner draws as You; tool rows appear as tools are called (D-503, D-534).

## D-458 The submitted turn shows when System 1 starts on it
**Status:** accepted, 2026-11-22, Denis.
**Amended by:** D-578.
**Decision:** a provisional line turns full colour at `TurnReceived`, System 1's first event on that
utterance. The reply-latency log line times from the end of the owner's last words to the first
playing tick.
**Why:** Denis: the turn is on screen the moment System 1 starts on it, and the wait he feels runs
from his last word.
A withdrawn turn whose words are dropped leaves the screen (D-578).

## D-495 The transcript is the main view; tool calls are collapsible blocks
**Status:** accepted, 2026-11-26.
**Amended by:** D-496, D-503, D-514, D-578.

**Decision:** the Textual screen opens on the transcript (`VIEWS = ["transcript", "brain"]` **(the
Brain view is first, D-496; Tasks is third, D-514)**). Turns
draw under `Denis` and `Jarvis`; each `[Action]` line of an `ExchangeRecorded` draws as a one-line
block (glyph, tool name, arguments cut to the pane width) that Enter with the view
focused opens to show the result. A click on a block toggles it; Ctrl-O opens every block and, with
all
open, collapses every block; the scroll position holds. Tab and Shift-Tab choose the block. The
input prompt `❯` sits at
the bottom and keeps focus. The status bar keeps its three slots and the muted and transcribing
marks. The line UI keeps its `You` label.

**Why:** the owner reads a conversation with actions the way he reads a Claude Code transcript.

## D-496 The Brain view draws the parts that remain
**Status:** accepted, 2026-11-26.
**Amends:** D-495.
**Amended by:** D-514.

**Decision:** the Brain view is the first view and the screen opens on it (`VIEWS = ["brain",
"transcript"]`). The die holds the performance cores, GPU, system cache, enclave, audio ADC and DAC
and power manager. The image processor and clock PLL blocks, their captions and the system-to-block
entries of the cut reflection, heartbeat, vision, maintenance and worker systems are gone.

**Why:** every block shows a part that exists after the cut.

## D-503 The transcript draws the owner as You and the owner's name comes from the owner
**Status:** accepted, 2026-11-26.
**Amends:** D-495.
**Amended by:** D-578.

**Decision:** the owner's turns draw under `You` in the transcript view and the live text; no
person's name sits in UI code. A blank line precedes each turn whose speaker differs from the
previous entry and the first tool block after a turn; the blocks of one turn stay together.
System 1 holds the tool `owner_name(name)` (`OwnerTools`, `brain/owner_tools.py`, served through
`Brain`'s `extra` hook by `MindBuilder`), which records the name through `OwnerName.learn`;
`responder.md` tells System 1 to call it when the owner gives his name or what to call him. The
reply states that the name holds from the next session, since prompts read the label when a
session opens.

**Why:** `OwnerName.label` is the one source of the owner's name for prompts and records, and the
transcript names the owner by role.

## D-517 The redesigned views; agents carry a title
**Status:** accepted, 2026-11-27. Amends D-514 and D-516.
**Amends:** D-514, D-516.
**Amended by:** D-518.

**Decision:**
- The Brain, Transcript and Tasks views share one visual language: stepped margins, labelled turns
  in `TurnBlock`, tool lines with status marks (`tool_frame`), `terminal_text.clean` on every tool
  text, a status bar that counts `working N` and `asks N`.
- Tasks: a `TaskCard` is one slot tall (Ctrl-O doubles it) with `Core N · title` and the status on
  its top edge; the cards of odd cores fill the left column and those of even cores the right one
  from 120 cells; Recent is an inbox grouped by day with the status mark, title, finish time and
  gist. A click selects, a double-click or Enter opens, Ctrl-O expands, Ctrl-X, Ctrl-K and Delete
  act on the selection. The agent view carries `Now` and `Brief` blocks under the header.
- `agent_start` takes `title`, a few words in the owner's terms on what the agent is for.
  `AgentRecord.title` stores it and `AgentRecord.heading` returns it, or the humanised name for a
  record stored without one. Cards, Recent items, the agent view header, the transcript's
  `agent_start` line, the `agent_start` reply and `agent_list` show the heading; `name` stays the
  agent's unique handle for the agent tools.
- A turn of an agent that opens with tool calls shows its first tool line on the label's row.

**Why:** the owner approved the redesign renders; a title in the owner's terms reads faster than a
slug, and `name` keeps addressing stable.

## D-518 Selection copies to the clipboard; interruptions draw as a line
**Status:** accepted, 2026-11-27. Amends D-517.
**Amends:** D-517.

**Decision:**
- A mouse selection in any view is copied to the macOS clipboard through `Clipboard` at
  `TextSelected` (`SelectionCopier`) and the status bar shows `copied` for a second. In the
  Transcript and the agent view the copy holds the logical text of the selected rows (`RowTexts`):
  wrapped lines join with single spaces, real breaks stay, labels, times and margins are left out.
- `AgentHistory` turns Claude Code's `[Request interrupted by user…]` messages into entries of kind
  `interrupted`; the agent view draws them as the dim line `✕ interrupted` without a speaker.
- Every hint line reads `ctrl+o fold/unfold`; a click on the Brief block folds it alone.
- The text column of the Transcript and the agent view holds up to 160 cells; the tab underline
  moves in 0.15 s (`SnapTabs`).
- UI tests wait on events and conditions (`until`, `relayout`, `wait_for_animation`).

**Why:** Terminal.app ignores OSC 52, so Textual's own copy never reaches the clipboard.

## D-534 Tool rows appear as System 1 calls the tool
**Status:** accepted, 2026-11-29.

**Decision:** when the transcript shows System 1's tool calls.

**Chosen option:** `ResponderSession` hands each main-thread `ToolCall` to `on_call` and each
`ToolOutcome` to `on_outcome`, cut or not, and closes a call still open at the stream's end as
`Interrupted`. `Responder` publishes `ToolCalled` (call id, name, JSON arguments) and
`ToolAnswered` (call id, result text, failed). `JarvisTui` draws a row with `●` at the call and
completes it with `✓` or `✕` at the answer; `ExchangeRecorded` keeps its `[Action]` lines and
the transcript draws from the two tool events alone. A `jarvis` tool whose handler raises
answers with `is_error`.

**Reason:** Denis's decision of 2026-11-29: the transcript follows the work as it happens.
