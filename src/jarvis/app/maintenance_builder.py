import asyncio
import time
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from jarvis.app.app_parts import AppParts
from jarvis.app.appraisal_queue import AppraisalQueue
from jarvis.config import JarvisConfig
from jarvis.heartbeat import Heartbeat
from jarvis.heartbeat.admission_policy import AdmissionPolicy
from jarvis.heartbeat.curiosity import Curiosity
from jarvis.heartbeat.document_picker import DocumentPicker
from jarvis.heartbeat.steer_picker import SteerPicker
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.lessons import LessonsConsolidator
from jarvis.mac.book_chapters import BookChapters
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.sdk.read_check import ReadCheck
from jarvis.sleep import SleepAgent
from jarvis.sleep.core_pass import CorePass
from jarvis.sleep.daily_pass import DailyPass
from jarvis.sleep.gist_light_pass import GistLightPass
from jarvis.sleep.gist_long_pass import GistLongPass
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.identity_pass import IdentityPass
from jarvis.sleep.maintenance_jobs import MaintenanceJobs, attempt
from jarvis.sleep.maintenance_runner import MaintenanceRunner
from jarvis.sleep.pass_retry import PassRetry
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.sleep.use_pass import UsePass


class MaintenanceBuilder:
    """Builds the self-maintenance of a run: the maintenance tiers, their runner and the heartbeat.

    `build` starts the background character seed and sets the `MaintenanceRunner` over the jobs
    of every tier: the end tier's sleep ingest and lessons capture, each under its `PassRetry`,
    and character appraisal, and the
    light, long, daily and weekly passes, the skill pass among the daily ones. `heartbeat` returns
    the heartbeat with its curiosity,
    its document picker, its steer picker and its read tick. Both read the parts of every earlier
    builder.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def build(self, parts: AppParts):
        """Starts the character seed and sets the maintenance runner.

        Args:
            parts: The run's parts, with the parts of the core, worker, mind and voice builders
                set.
        """
        config = self._config
        memory = parts.memory
        sleep = SleepAgent(
            parts.gateway, memory, parts.bus, parts.owner, config, parts.pool.escalate
        )
        lessons = LessonsConsolidator(
            parts.gateway, memory, parts.bus, parts.owner, config, parts.pool.escalate
        )
        checker = SentenceCheck(parts.gateway, parts.prompts, config.sleep.check_budget_usd)
        writer = GistWriter(parts.gateway, parts.prompts, config.sleep.gist_budget_usd)
        verifier = GistVerifier(checker, writer)
        books = self._books(parts)
        gist_long = GistLongPass(
            memory, parts.reader, writer, verifier, parts.gateway, config.memory, books
        )
        appraisals = AppraisalQueue(memory.conversations)
        ingest = PassRetry(memory.conversations, parts.bus, config.sleep, "ingest", "sleep_agent")
        capture = PassRetry(memory.conversations, parts.bus, config.sleep, "capture", "lessons")
        end = [
            (appraisals.watch(memory.conversations.pending_ingest), ingest.guard(sleep.ingest)),
            (
                appraisals.watch(memory.conversations.pending_capture),
                capture.guard(lessons.capture),
            ),
            (appraisals.pending, parts.character.appraise),
        ]
        parts.seeding = asyncio.create_task(attempt("Character seed", parts.character.seed()))
        day_pass = DailyPass(
            parts.gateway,
            memory,
            parts.prompts,
            gist_long,
            config,
            lambda: parts.runner.covered_day(),
        )
        jobs = MaintenanceJobs(
            end=end,
            light={
                "gist_light": GistLightPass(
                    memory, parts.reader, writer, verifier, parts.gateway, config.memory, books
                ).run,
                "lexicon_curate": parts.lexicon.curate,
                "use": UsePass(memory).run,
            },
            long={},
            daily={},
            weekly={
                "character_weekly": partial(_after, parts.seeding, parts.character.weekly),
                "lessons_weekly": lessons.weekly,
            },
            worker_jobs=frozenset({"night_pursue"}),
            day_jobs=frozenset({"day_summary"}),
            day_stale=day_pass.stale,
        )
        jobs.long.update({"drain_end": jobs.drain_end, "gist_long": gist_long.run})
        jobs.daily.update(
            {
                "drain_end": jobs.drain_end,
                "day_summary": day_pass.run,
                "lessons_nightly": lessons.nightly,
                "skills_learn": parts.learned_skills.learn,
                "identity": IdentityPass(
                    SpeakerCorrectionStore(memory.database),
                    parts.people.gallery,
                    memory.persons,
                    lambda: parts.people.roster,
                    config.people,
                ).run,
                "lexicon_harvest": parts.lexicon.harvest,
                "character_duel": parts.character.duel,
                "character_accumulate": parts.character.accumulate,
                "character_export": parts.character.export,
                "core": CorePass(memory.memories, config.memory).run,
                "night_pursue": parts.night.pursue,
            }
        )
        parts.runner = MaintenanceRunner(
            config.sleep,
            parts.bus,
            memory.kv,
            jobs,
            time.time,
            config.character.weekly_at,
            lambda: parts.gateway.available,
        )

    def _books(self, parts: AppParts) -> BookChapters | None:
        """Returns the Apple Books chapters under the read rules of the heartbeat, or None."""
        config = self._config.automation
        if not config.books:
            return None
        import Foundation
        import Quartz

        from jarvis.mac.book_access import BookAccess
        from jarvis.mac.book_file import BookFile
        from jarvis.mac.book_notes import ANNOTATION_DIR, BookNotes
        from jarvis.mac.books_library import LIBRARY_DIR, BooksLibrary

        paths = self._config.paths
        check = ReadCheck(
            [paths.wiki_dir, *parts.policy.trusted()], parts.policy.deny(), paths.wiki_dir
        )
        library = BooksLibrary(LIBRARY_DIR)
        notes = BookNotes(ANNOTATION_DIR)
        access = BookAccess(
            library,
            notes,
            BookFile(Foundation, config.poll_s, config.books_download_s),
            Quartz,
            check.reason,
        )
        return BookChapters(
            access, library, notes, parts.memory.heartbeats.last_reads, config.books_guard
        )

    def heartbeat(self, parts: AppParts) -> Heartbeat:
        """Builds the heartbeat over the wiki.

        Args:
            parts: The run's parts, with the turn controller and the character set.

        Returns:
            The heartbeat, unstarted.
        """
        config = self._config
        paths = config.paths
        memory = parts.memory
        topics = WikiTopics(
            paths.wiki_dir,
            parts.wikis.current,
            parts.embedder,
            config.character.accumulation["cluster_cosine"],
        )
        documents = DocumentPicker(
            paths.wiki_dir,
            parts.file_search,
            memory.heartbeats,
            leave_out=[paths.data_dir],
            deny=config.access.deny_read,
        )
        books = self._books(parts)
        curiosity = Curiosity(
            parts.steers,
            SteerPicker(documents, parts.file_search, parts.reader, parts.wikis.current, books),
            lambda: parts.reading.paused,
            config.heartbeat.steer_share,
            int(time.time()),
        )
        return Heartbeat(
            AdmissionPolicy(config.heartbeat),
            curiosity,
            WikiReadTick(
                parts.gateway,
                config.heartbeat,
                parts.reader,
                parts.prompts,
                parts.character.concerns,
                paths.wiki_dir,
                topics,
                policy=parts.policy,
                search=parts.file_search,
                memories=memory.memories,
                books=books,
            ),
            memory.heartbeats,
            parts.controller,
            parts.vision,
            parts.gateway,
            memory.turns,
            memory.personality,
            parts.bus,
            config.heartbeat,
            config.character.appraisal["source_weight"]["heartbeat_read"],
            wait=parts.shelf.keep,
        )


async def _after(first: asyncio.Task[Any], job: Callable[[], Awaitable[Any]]):
    await asyncio.wait([first])
    await job()
