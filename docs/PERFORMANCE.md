# Performance

Measured on this machine (M1 Pro, 32 GB, macOS 26.6.2, Python 3.13) on 2026-11-07: the four
slow paths, turn to first audio, task launch, startup and shutdown. The evidence is five notes
in research/notes/: perf_turn, perf_task, perf_startup, perf_shutdown and perf_prior_art. Targets
from perf_prior_art: first sound under 700 ms (Kendrick and Torreira, 2015) and replies heard
within 1.5 s (an in-vehicle assistant evaluation, 2024). Our own design targets: startup a
couple of seconds and shutdown under a second.

## Reply speed

The floor: a fresh SDK session's first text delta measures 1075 ms on Haiku, 1478 ms on Sonnet
and 1993 ms on Opus (perf_prior_art). A line prepared before the owner stops is the only path under
700 ms; a fresh query starts above that. The bridge lane is gated by Haiku's latency against
the 1600 ms take deadline: a fresh query takes 969 to 1816 ms, and at commit `_covers` measures
word-level Levenshtein distance between the prefetched words and the final words against
`cover_slack`, so a prefetch that finishes inside the deadline carries the line (perf_turn). Opus
then answers 7.4 to 8.4 s after commit and first audio lands 9 to 12 s after commit (perf_turn).

1. **Coverage rule.** At commit the prefetch holds 132 words against 131 heard, and `_covers`
   scores the difference as word-level Levenshtein distance inside `cover_slack` (3), capped at a
   quarter of the words for a floor-taking line, so the prefetch carries the first line. The
   covering prefetch finishes in 1.0 to 1.6 s (perf_turn).
2. **The interrupt that returns an empty reply.** The take path interrupts the in-flight ask,
   which drains to a result with zero text deltas in 48 ms and returns an empty floor line
   (perf_turn). The turn then records an empty bridge line and opens in silence. Fixing the
   interrupt keeps the prefetched line in play.
3. **The deadline against Haiku's floor.** A fresh take query runs 969 to 1816 ms, and
   `take_deadline_s` (1.6) bounds the wait for it, so a query that finishes inside the deadline
   speaks at 1.0 to 1.8 s (perf_turn).
4. **Speaking at first token, ahead of the JSON.** The bridge speaks only after the full JSON
   reply parses into a FloorLine (perf_turn). Streaming the text as the tokens arrive shaves the
   tail of the 969 to 1816 ms query.
5. **Prefetch cadence against a 1.2 s query.** The prefetch restarts every 1.0 s
   (config/jarvis.yaml) while each Haiku query runs 969 to 1816 ms, so a restart overtakes the
   previous reply (perf_turn). A cadence tuned to the query length keeps a finished line ready
   at commit.
6. **Opus first text and what composes it.** Opus reaches its first text 7.4 to 8.4 s after
   commit (perf_turn). The query carries a 10,760 byte system prompt, a 1730 token context
   budget, six MCP tools, adaptive thinking and medium effort (perf_task). Trimming any of these
   moves first text, and first audio with it, earlier.
7. **The mute and half-duplex path.** While a lane plays and for 300 ms after it drains, the
   gate drops microphone blocks, so words spoken over a reply are lost (perf_turn,
   speech_input.py:122, half_duplex.py:28-45). `_user_muted` stays set across turns until M is
   pressed again, so a muted microphone takes turns only after that toggle (perf_turn). Voice
   barge-in keeps the blocks flowing.

## Task launch

The worker runs on its own asyncio task and the launch returns once the task is queued
(perf_task). The launch costs the responder one tool call before its first text, and first audio
follows the queued task by 3.4 to 5.0 s (perf_task).

1. **Open speech before the tool call.** A generated opener streamed from the responder's first
   tokens, before it issues start_task, puts speech ahead of the call (perf_task). Prior art
   speaks a 5 to 10 word acknowledgement of the action, stating the action only (perf_prior_art).
2. **First sentence precedes start_task.** The opening sentence belongs ahead of start_task, so
   Jarvis says it is looking into it while the tool registers; the worker keeps running on its
   own task and the finished answer returns later as a WorkerEvent (perf_task).

## Startup

4.3 s of the 6 to 7 s is Python import, and 2.06 s of that is pocket_tts importing torch and
scipy (perf_startup). Pocket TTS then loads in 1052 ms, Parakeet in 439 ms and the embedder in
432 ms, nearly all sequential (perf_startup).

1. **Defer the torch import.** pocket_tts imports torch (772 ms) and scipy.signal (922 ms) for
   2.06 s of the 4.3 s Python import (perf_startup). Moving the import into load() pushes it
   past the first frame.
2. **Load the models concurrently.** Pocket TTS 1052 ms, Parakeet 439 ms and the embedder 432 ms
   run nearly all sequential, 1923 ms together against 1052 ms for the longest alone
   (perf_startup). Gathering the three loads saves about 870 ms.
3. **Preload.** Warm the model weights through the OS page cache before start, on the pattern of
   a Piper server caching voices to save 2.5 to 5.5 s per load (perf_prior_art). Saving:
   estimate, up to the full load time on a cold start.
4. **The one-time wiki harvest.** The first boot adds 910 ms for the wiki harvest, which runs
   once per fresh data dir (perf_startup). It recurs only on a new database.
5. **Textual and SDK spawn costs.** One CLI spawn measures 300.7 ms; the responder and bridge
   connects are awaited and the narrator connect runs concurrently, so the connects cost 600 to
   900 ms before the first frame (perf_startup). Textual's own import adds about 340 ms on a
   cold start (perf_prior_art, secondary).

## Shutdown

Shutdown runs three sequential Claude calls before the terminal returns: sleep ingest, lessons
capture and appraisal. The drain spans 9 to 22 s in the logs and is bounded by 120 s
(perf_shutdown).

1. **Move the drain off the exit path.** The sleep ingest, lessons capture and appraisal run
   before the terminal returns, 9 to 22 s (perf_shutdown). Running them in the background after
   exit frees the exit path for the 1.0 s restore.
2. **Run the three concurrently.** The three Claude calls run sequentially (perf_shutdown);
   gathered they finish at the longest single call, cutting the 9 to 22 s span to a few seconds.
3. **A shorter conversation-end pass.** A lighter end pass shrinks the 9 to 22 s drain directly
   (perf_shutdown). The three calls each spend a full Sonnet query on the conversation.
4. **The 1 s terminal restore.** ui.close takes about 1.0 s after "Jarvis stopped" in every
   measured run (perf_shutdown).
