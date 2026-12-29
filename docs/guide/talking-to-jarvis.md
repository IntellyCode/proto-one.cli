# Talking to Jarvis

You talk to Jarvis the way you talk to a person in the room. This page covers when he listens,
how to wake and mute him, how to type, and how to cut in.

## Speaking

Speak normally. Jarvis follows what you say as you say it. At each short pause he starts on
everything you have said in this turn, and when you go on he takes that start back. After about a
second of silence your turn is over: his answer plays and his actions run. If you keep talking, he
keeps listening. Words meant for someone else pass by with no answer.

A correction after that ("make it five o'clock") or "never mind that" stops the answer; what
already happened stays done, and he changes it on your word.

A big research job, such as reading several documents or searching the web, goes to an agent,
which reports back to Jarvis when it is done.

## When he listens

At the start Jarvis listens to everything. He stops listening, which the screen shows as
muted, in three cases:

- five quiet minutes after the last thing you said;
- when you press the M key;
- when you ask him to stop listening, or when he hears speech meant for something else: you
  dictating to another program, a phone call, people talking among themselves, a text read
  aloud.

## Waking him

While he is muted, say his name in a sentence that calls him: "Jarvis, what is on my calendar
today?" or "What time is it, Jarvis?" A small model on your Mac reads the sentence around his name
and judges whether it speaks to him, so "I told Jarvis yesterday" or "Honestly, Jarvis was slow"
leaves him muted. The model judges any name you give him.

He can sound a short note when he wakes: set `listen.wake_sound` to a sound file
([Settings](settings.md)). The shipped setting is silent, and the top bar shows the change.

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

Type in the input line at the bottom and press Enter. Enter means "answer now": the line stops
whatever he is saying or preparing and reaches him at once. A line you type while you are saying
words waits for your next pause, and he answers both together.

To run Jarvis with typing only, with written answers and no microphone, start him with
`uv run jarvis --text`.

## Interrupting

- Press Enter on an empty input line. He stops speaking and stops thinking at once; work he
  started keeps running.
- From any app, press Option+Command+` (the key left of Z on an ISO keyboard). The same stop.
- Or speak. While he thinks, or between two of his sentences, your words stop him; a cough or a
  knock only holds him for a moment. While his voice plays, your voice over it stops him.

Jarvis removes his own voice from what the microphone hears, so your voice comes through over
his. A voice over his speech counts once it rises above the room's sound for `audio.barge_in_ms`
(300 ms). Speech meant for someone else reaches him as a turn he leaves unanswered.

## Closing

Press Ctrl-D, or say "Jarvis, shut down."

## Global keys

Option+Command+\` interrupts and Control+Command+M toggles the mute, from any app and under every
keyboard layout; a `transcribe` key you bind starts and ends a transcription recording
([Features](features.md)). `ui.global_keys` sets them
([Settings](settings.md)); they need no macOS permission. With `listen.wake_sound` set, it plays when the mute key unmutes him or
transcription starts, and `listen.off_sound` plays when the mute key mutes him or the
transcription key ends it.
