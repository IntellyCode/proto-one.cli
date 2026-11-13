import asyncio
import threading
from contextlib import ExitStack
from pathlib import Path

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.config.vision_config import VisionConfig
from jarvis.contracts.events.human_state import HumanState
from jarvis.contracts.records.face_frame import FaceFrame
from jarvis.vision.activity_classifier import ActivityClassifier
from jarvis.vision.affect_analyzer import NO_AFFECT, AffectAnalyzer
from jarvis.vision.blendshapes import face_frame_fields
from jarvis.vision.camera import Camera
from jarvis.vision.face_analyzer import FaceAnalyzer
from jarvis.vision.face_observation import FaceObservation
from jarvis.vision.face_ring_buffer import FaceRingBuffer
from jarvis.vision.frame_ring_buffer import FrameRingBuffer
from jarvis.vision.gaze_classifier import GazeClassifier
from jarvis.vision.model_files import AFFECT_MODEL, FACE_MODEL, POSE_MODEL
from jarvis.vision.pose_analyzer import PoseAnalyzer
from jarvis.vision.state_aggregator import StateAggregator
from jarvis.vision.timed_frame import TimedFrame

JOIN_TIMEOUT_S = 2.0


class VisionService:
    """Owns the camera and the vision thread; implements `FaceSourcePort`.

    The vision thread reads every camera frame and runs the face analyzer at `face_hz`, the pose
    analyzer at `pose_hz` and the affect analyzer at `affect_hz` (at `face_hz` when `affect_hz`
    is 0, which disables affect). Every face frame enters the face ring buffer and the state
    aggregator, whose events reach the bus through `publish_threadsafe`. Every capture-resolution
    frame is offered to the frame ring buffer, which serves `recent_frames`. Frames stay in
    memory.
    """

    def __init__(self, config: VisionConfig, models_dir: Path, bus: EventBus) -> None:
        self._config = config
        self._models_dir = models_dir
        self._bus = bus
        self._periods = {
            "face": 1 / config.face_hz,
            "pose": 1 / config.pose_hz,
            "affect": 1 / (config.affect_hz or config.face_hz),
        }
        self._due_ts = dict.fromkeys(self._periods, 0.0)
        self._ring = FaceRingBuffer()
        self._frame_buffer = FrameRingBuffer()
        self._gaze = GazeClassifier(config)
        self._activity = ActivityClassifier()
        self._aggregator = StateAggregator(config.debounce_s)
        self._latest: HumanState | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._face: FaceAnalyzer | None = None
        self._pose: PoseAnalyzer | None = None
        self._affect: AffectAnalyzer | None = None
        self._camera: Camera | None = None
        self._loading: asyncio.Task[None] | None = None
        self._release_lock = threading.Lock()

    async def start(self) -> None:
        """Loads the models, opens the camera and starts the vision thread when enabled.

        The load runs to its end on its own thread when `start` is cancelled, and `stop` waits
        for it.
        """
        if not self._config.enabled:
            return
        self._loading = asyncio.create_task(asyncio.to_thread(self._load))
        await asyncio.shield(self._loading)
        self._thread = threading.Thread(target=self._run, name="vision", daemon=True)
        self._thread.start()
        logger.info("Vision started")

    async def stop(self) -> None:
        """Stops the vision thread and releases the open camera and the loaded models.

        A load in progress runs to its end first, and a load that ended with an error logs it at
        INFO. The vision thread gets `JOIN_TIMEOUT_S` to finish; a daemon thread still running after
        that is logged as a warning and releases the camera and the models itself when it ends.
        Each release runs whatever the outcome of the others, and a second call finds everything
        released.
        """
        self._stop.set()
        if self._loading is not None:
            await asyncio.wait([self._loading])
            if not self._loading.cancelled() and (error := self._loading.exception()) is not None:
                logger.info("Vision load ended with {}", error)
        if self._thread is not None:
            await asyncio.to_thread(self._thread.join, JOIN_TIMEOUT_S)
            if self._thread.is_alive():
                logger.warning(
                    "Vision thread still running after {} s; it releases the camera and models "
                    "when it ends",
                    JOIN_TIMEOUT_S,
                )
        if self._thread is None or not self._thread.is_alive():
            self._release()
        logger.info("Vision stopped")

    def window(self, ms: int) -> list[FaceFrame]:
        """Returns the face frames of the last `ms` milliseconds, oldest first."""
        return self._ring.window(ms)

    def latest_state(self) -> HumanState | None:
        """Returns the most recent human state, or None before the first one."""
        return self._latest

    def recent_frames(self, n: int = 4, spacing_s: float = 0.5) -> list[TimedFrame]:
        """Returns up to `min(n, 8)` recent camera frames at least `spacing_s` apart, newest last.

        Each frame's long side is at most 768 px; the buffer covers the last 5 s.
        """
        return self._frame_buffer.recent(n, spacing_s)

    def _load(self) -> None:
        self._face = FaceAnalyzer(self._models_dir / FACE_MODEL)
        self._pose = PoseAnalyzer(self._models_dir / POSE_MODEL)
        self._affect = AffectAnalyzer(self._models_dir / AFFECT_MODEL, self._config.affect_hz > 0)
        camera = Camera(self._config.camera_index)
        camera.open()
        self._camera = camera

    def _run(self) -> None:
        try:
            self._frames()
        except Exception:
            logger.exception("Vision thread failed")
        finally:
            self._release()

    def _release(self) -> None:
        """Releases the affect analyzer, the pose and face analyzers and the camera, each once."""
        with self._release_lock:
            resources = (self._affect, self._pose, self._face, self._camera)
            self._affect = self._pose = self._face = self._camera = None
        with ExitStack() as stack:
            for resource in resources:
                if resource is not None:
                    stack.callback(resource.close)

    def _frames(self) -> None:
        activity = ("absent", 0.0)
        expression = NO_AFFECT
        n_poses = 0
        head_pitch_deg = None
        while not self._stop.is_set():
            frame = self._camera.read()
            if frame is None:
                self._stop.wait(0.1)
                continue
            rgb, full, ts = frame
            self._frame_buffer.push(full, ts)
            if self._due("pose", ts):
                pose = self._pose.analyze(rgb, ts)
                n_poses = pose.n_people
                activity = self._activity.update(pose, head_pitch_deg)
            if not self._due("face", ts):
                continue
            observation = self._face.analyze(rgb, ts)
            if self._due("affect", ts):
                expression = self._affect.analyze(rgb, observation.face_box)
            face = self._face_frame(observation)
            head_pitch_deg = face.head_pitch_deg
            self._ring.push(face)
            n_people = max(observation.n_faces, n_poses)
            for event in self._aggregator.update(face, activity, expression, n_people, ts):
                if isinstance(event, HumanState):
                    self._latest = event
                self._bus.publish_threadsafe(event)

    def _due(self, name: str, ts: float) -> bool:
        period = self._periods[name]
        due = self._due_ts[name]
        if ts < due - period / 4:
            return False
        self._due_ts[name] = due + period if due + period > ts else ts + period
        return True

    def _face_frame(self, observation: FaceObservation) -> FaceFrame:
        if observation.n_faces == 0:
            return FaceFrame(
                ts=observation.ts,
                face_present=False,
                gaze=None,
                gaze_conf=0.0,
                head_yaw_deg=None,
                head_pitch_deg=None,
                jaw_open=None,
                brow_lowerer=None,
                eyes_closed=None,
                lip_corner_pull=None,
                upper_lip_raiser=None,
                mouth_funnel_or_pucker=None,
            )
        gaze, gaze_conf = self._gaze.classify(
            observation.head_yaw_deg, observation.head_pitch_deg, observation.iris_offset
        )
        return FaceFrame(
            ts=observation.ts,
            face_present=True,
            gaze=gaze,
            gaze_conf=gaze_conf,
            head_yaw_deg=observation.head_yaw_deg,
            head_pitch_deg=observation.head_pitch_deg,
            **face_frame_fields(observation.blendshapes),
        )
