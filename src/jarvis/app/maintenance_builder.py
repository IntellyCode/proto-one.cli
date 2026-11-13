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
from jarvis.heartbeat.folder_walk import FolderWalk
from jarvis.heartbeat.wiki_picker import WikiPicker
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.intentions.intention_store import IntentionStore
from jarvis.lessons import LessonsConsolidator
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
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
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.sleep.use_pass import UsePass
from jarvis.turns.turn_calibrator import TurnCalibrator


class MaintenanceBuilder:
    """Builds the self-maintenance of a run: the maintenance tiers, their runner and the heartbeat.

    `build` starts the background character seed and sets the `MaintenanceRunner` over the jobs
    of every tier: the end tier's sleep ingest, lessons capture and character appraisal, and the
    light, long, daily and weekly passes. `heartbeat` returns the heartbeat with its curiosity,
    its wiki and document pickers and its read tick. Both read the parts of every earlier builder.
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
        gist_long = GistLongPass(
            memory, parts.reader, writer, verifier, parts.gateway, config.memory
        )
        appraisals = AppraisalQueue(memory.conversations)
        end = [
            (appraisals.watch(memory.conversations.pending_ingest), sleep.ingest),
            (appraisals.watch(memory.conversations.pending_capture), lessons.capture),
            (appraisals.pending, parts.character.appraise),
        ]
        parts.seeding = asyncio.create_task(attempt("Character seed", parts.character.seed()))
        jobs = MaintenanceJobs(
            end=end,
            light=[
                GistLightPass(
                    memory, parts.reader, writer, verifier, parts.gateway, config.memory
                ).run,
                parts.lexicon.curate,
                UsePass(memory).run,
            ],
            long=[],
            daily=[],
            weekly=[partial(_after, parts.seeding, parts.character.weekly), lessons.weekly],
            retention=parts.people.retention,
        )
        jobs.long.extend([jobs.drain_end, gist_long.run])
        jobs.daily.extend(
            [
                jobs.drain_end,
                DailyPass(parts.gateway, memory, parts.prompts, gist_long, config).run,
                lessons.nightly,
                TurnCalibrator(memory.pauses, config.turns.eot, parts.calibration).run,
                jobs.retire_guests,
                IdentityPass(
                    SpeakerCorrectionStore(memory.database), parts.people.gallery, config.people
                ).run,
                parts.lexicon.harvest,
                parts.character.duel,
                parts.character.accumulate,
                parts.character.export,
                CorePass(memory.memories, config.memory).run,
            ]
        )
        jobs.daily.append(parts.night.pursue)
        parts.runner = MaintenanceRunner(
            config.sleep,
            parts.bus,
            memory.kv,
            jobs,
            time.time,
            config.character.weekly_at,
            lambda: parts.gateway.available,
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
        curiosity = Curiosity(
            WikiPicker(
                parts.reader,
                memory.heartbeats,
                memory.kv,
                memory.memories,
                config.heartbeat.reread_after_h,
                parts.character.interest_page,
                config.character.interest["pick_share_by_lp"],
                int(time.time()),
            ),
            DocumentPicker(
                paths.wiki_dir,
                parts.wikis.current,
                FolderWalk(config.heartbeat.walk_depth),
                memory.heartbeats,
                memory.turns,
                parts.embedder,
                config.heartbeat.document_days,
                leave_out=[paths.config_dir.parent, paths.data_dir, paths.models_dir],
                deny=parts.policy.deny(),
            ),
            IntentionStore(memory.database),
            lambda: parts.reading.paused,
            config.heartbeat.document_share,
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
