"""Measure the first-line draft latency of a single-use Haiku session and of a warm spare.

Run from the repository root:

    uv run --no-sync python -I tools/draft_probe.py

Each variant runs 20 drafts with the voice prompt rendered as the app renders it and the opening
prompt built from the first tick of a stored pause (`data/jarvis.db`, opened read-only). The
`single` variant opens a session per draft and times connect to reply; the `spare` variant opens
the session ahead, keeps it idle for `WARM_S`, and times the query to reply. The cover fraction
joins the latency samples with the onset-to-commit times of the stored pauses. The run makes
`2 * DRAFTS` live Haiku queries and writes nothing under `data/`.
"""

import asyncio
import json
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

from jarvis.bus.event_bus import EventBus
from jarvis.config.jarvis_config import JarvisConfig
from jarvis.contracts import Heard, HeardRun
from jarvis.contracts.records.sdk_run_record import SdkRunRecord
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.sdk.text_delta import TextDelta
from jarvis.voice.prompt_rendering import opening_prompt

ROOT = Path(__file__).resolve().parents[1]
DATABASE = f"file:{ROOT / 'data' / 'jarvis.db'}?immutable=1"
DRAFTS = 20
WARM_S = 3.0
STYLE = "Warm, brief and natural."


class NullSink:
    """A run sink that keeps nothing."""

    async def record(self, run: SdkRunRecord):
        """Drops the record."""

    async def spent_today(self, role) -> float:
        """Returns zero."""
        return 0.0


def stored_pauses() -> list[dict]:
    """Returns every stored pause with its duration, outcome and first and last tick words."""
    rows = sqlite3.connect(DATABASE, uri=True).execute(
        "SELECT started_ts, ended_ts, verdict, outcome, ticks FROM pauses ORDER BY started_ts"
    )
    pauses = []
    for started, ended, verdict, outcome, ticks in rows:
        ticks = json.loads(ticks)
        words = [" ".join("".join(t["text"] for t in tick["tokens"]).split()) for tick in ticks]
        pauses.append(
            {
                "duration_s": ended - started,
                "verdict": verdict,
                "outcome": outcome,
                "first": words[0] if words else "",
                "last": words[-1] if words else "",
            }
        )
    return pauses


def sample(pauses: list[dict], count: int) -> list[str]:
    """Returns `count` evenly spaced non-empty onset transcripts."""
    texts = [pause["first"] for pause in pauses if pause["first"]]
    step = len(texts) / count
    return [texts[int(index * step)] for index in range(count)]


async def draft(session: SdkSession, prompt: str) -> tuple[float, str]:
    """Returns the seconds from sending `prompt` to the result, and the reply."""
    started = time.perf_counter()
    parts = []
    async for message in session.ask(prompt):
        if isinstance(message, TextDelta):
            parts.append(message.text)
        elif isinstance(message, RunResult):
            assert not message.is_error, message.result
    return time.perf_counter() - started, "".join(parts)


async def run(texts: list[str]) -> dict[str, list[float]]:
    """Runs both variants over `texts` and returns the latencies in seconds."""
    config = JarvisConfig.load(ROOT / "config" / "jarvis.yaml")
    workdir = Path(tempfile.mkdtemp(prefix="draft_probe_")).resolve()
    prompts = PromptLibrary(ROOT / "config" / "prompts", workdir / "run", config.owner.name)
    system_prompt = workdir / "voice.md"
    system_prompt.write_text(f"{prompts.text('voice').strip()}\n\n## How I talk now\n{STYLE}\n")
    gateway = ClaudeGateway(
        config.claude,
        config.budget,
        NullSink(),
        EventBus(asyncio.get_running_loop()),
    )
    voice = config.voice

    async def open_session() -> SdkSession:
        return await gateway.open(
            "voice",
            voice.effort,
            "draft_probe",
            system_prompt=system_prompt,
            cwd=workdir,
            max_turns=voice.max_turns,
            max_budget_usd=voice.max_budget_usd,
            partial=True,
            thinking=voice.thinking,
            auto_compact=False,
        )

    latencies: dict[str, list[float]] = {"single": [], "spare": []}
    for index, text in enumerate(texts):
        heard = Heard(
            runs=[
                HeardRun(
                    person_id="owner",
                    display=config.owner.name,
                    band="known",
                    text=text,
                    start_ts=0.0,
                    end_ts=0.0,
                )
            ]
        )
        prompt = opening_prompt(heard, [], STYLE)
        started = time.perf_counter()
        session = await open_session()
        connected = time.perf_counter() - started
        try:
            asked, reply = await draft(session, prompt)
        finally:
            await session.close()
        latencies["single"].append(connected + asked)
        print(f"single {index:2d} connect {connected:.2f} ask {asked:.2f} {reply!r}", flush=True)

        session = await open_session()
        try:
            await asyncio.sleep(WARM_S)
            asked, reply = await draft(session, prompt)
        finally:
            await session.close()
        latencies["spare"].append(asked)
        print(f"spare  {index:2d} ask {asked:.2f} {reply!r}", flush=True)
    return latencies


def quantiles(values: list[float]) -> tuple[float, float, float]:
    """Returns the median, the 90th percentile and the maximum of `values`."""
    return (
        statistics.median(values),
        statistics.quantiles(values, n=10, method="inclusive")[-1],
        max(values),
    )


def cover(pauses: list[dict], latencies: list[float]) -> float:
    """Returns the mean over committed pauses of the share of latencies within the pause."""
    committed = [pause for pause in pauses if pause["verdict"] == "commit"]
    return statistics.mean(
        statistics.mean(latency <= pause["duration_s"] for latency in latencies)
        for pause in committed
    )


def report(pauses: list[dict], latencies: dict[str, list[float]]):
    """Prints the latency table, the cover fractions and the wasted-draft fraction."""
    print("\nvariant  median_s  p90_s  max_s  cover")
    for name, values in latencies.items():
        median, p90, high = quantiles(values)
        print(f"{name:7s}  {median:8.2f}  {p90:5.2f}  {high:5.2f}  {cover(pauses, values):.3f}")
    committed = [pause for pause in pauses if pause["verdict"] == "commit"]
    durations = [pause["duration_s"] for pause in committed]
    resumed = [pause for pause in pauses if pause["verdict"] == "resume"]
    same = [pause for pause in committed if pause["first"] == pause["last"]]
    print(
        f"\npauses {len(pauses)}: commit {len(committed)}, resume {len(resumed)}; "
        f"wasted drafts {len(resumed) / len(pauses):.3f}"
    )
    print(
        "onset-to-commit s: median {:.2f} p10 {:.2f} p90 {:.2f}".format(
            statistics.median(durations),
            statistics.quantiles(durations, n=10, method="inclusive")[0],
            statistics.quantiles(durations, n=10, method="inclusive")[-1],
        )
    )
    print(f"onset words equal commit words: {len(same) / len(committed):.3f} of commit pauses")


def main():
    """Runs the probe and prints the report."""
    pauses = stored_pauses()
    latencies = asyncio.run(run(sample(pauses, DRAFTS)))
    report(pauses, latencies)


if __name__ == "__main__":
    main()
