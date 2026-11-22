# Talking to Jarvis

You talk to Jarvis the way you talk to a person in the room. This page covers when he listens,
how to wake and mute him, how to type, and how to cut in.

## Speaking

Speak normally. When you pause, Jarvis starts on his answer, and he speaks once he has
something to say. If you keep talking, he keeps listening.

A big job, such as reading a long document or searching the web, goes to a background worker.
Jarvis tells you he started it, keeps talking with you, and tells you the result when it is
ready and you are quiet.

Sometimes Jarvis corrects himself in the middle of a sentence. That is his second thought, the
slower part of him that listens along and catches mistakes.

## When he listens

At the start Jarvis listens to everything. He stops listening, which the screen shows as
muted, in three cases:

- five quiet minutes after the last thing you said;
- when you press the M key;
- when you ask him to stop listening, or when he hears speech meant for something else: you
  dictating to another program, a phone call, people talking among themselves, a text read
  aloud.

## Waking him

While he is muted, say his name followed by a short pause, the way you call a person:
"Jarvis, what is on my calendar today?" The name at the end works too: "What time is it,
Jarvis?" A short sound, a soft "tink", tells you he is listening again.

He listens for his name as a call. "I told Jarvis yesterday" in the middle of a sentence leaves
him muted.

## Muting with the M key

The M key works when the cursor is out of the input line. Press Esc to leave the input line,
then M. Press M again to unmute. The top bar shows when he is muted.

From any app, press Control+Command+M to toggle the mute. The key is a physical position, so it
works under every keyboard layout, and in the input line M still types the letter.

You can also just ask: "Jarvis, stop listening for a while."

## When he stays quiet

Jarvis answers when you talk to him. When you talk to someone else in the room, or say something
that needs no answer, he stays quiet and listens on.

## Typing

Type in the input line at the bottom and press Enter. A typed line reaches him at once when he
is quiet. While he speaks, your typed line waits until he finishes; start it with his name,
"Jarvis, ...", to cut in.

To run Jarvis with typing only, with written answers and no microphone, start him with
`uv run jarvis --text`.

## Interrupting

- Press Enter on an empty input line. He stops speaking at once.
- From any app, press Option+Command+` (the key left of Z on an ISO keyboard). He stops speaking
  at once.
- Or speak over him. He stops and listens.

Jarvis removes his own voice from what the microphone hears, so your voice comes through over
his. Any voice that rises above the room's sound for `audio.barge_in_ms` (300 ms) stops him,
after the first 600 ms of each reply. Speech meant for someone else reaches him as a garbled
turn, and he carries on.

## Off the record

Say "this is off the record" and Jarvis keeps the following conversation out of his memory.
Say "back on the record" to end it. The record also resumes by itself when the conversation
ends, after ten quiet minutes.

## Closing

Press Ctrl-D, or say "Jarvis, shut down." He saves the conversation to memory first, which takes
up to two minutes.

## Global keys

Option+Command+\` interrupts and Control+Command+M toggles the mute, from any app and under every
keyboard layout. `ui.global_keys` sets both ([Settings](settings.md)); they need no macOS
permission.
