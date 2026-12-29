import os
from datetime import datetime
from pathlib import Path

from loguru import logger

from jarvis.app.log_retention import LogRetention
from jarvis.app.log_rotation import MEGABYTE, LogRotation
from jarvis.config import JarvisConfig
from jarvis.config.logging_config import DEBUG_LOG_STEM, LOG_STEM
from jarvis.ids import new_id

LOG = f"{LOG_STEM}.log"
DEBUG_LOG = f"{DEBUG_LOG_STEM}.log"
LIVE_LOGS = frozenset({LOG, DEBUG_LOG, "native.log"})
RAW_LOGS = ("native.log", "stalls.log")


def _private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


class LogSetup:
    """Prepares `data/logs/` and installs the log sinks of one run.

    `install` creates the folder with mode `0o700`, renames each raw log over `file_mb` with its
    date stamp, sweeps the folder through `LogRetention`, then adds `jarvis.log` at INFO and,
    when `logging.debug` is on, `debug.log` at DEBUG. Both sinks rotate through `LogRotation` and
    create their files with mode `0o600`. The run's first line names the run id `R-`, the process
    id, the data folder and the debug setting.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def install(self) -> None:
        """Prepares the folder, installs the sinks and logs the run's starting line."""
        config = self._config
        settings = config.logging
        logs = config.paths.data_dir / "logs"
        logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._stamp_raw(logs)
        retention = LogRetention(logs, settings.keep_days, settings.max_total_mb, LIVE_LOGS)
        retention.sweep()
        logger.remove()
        for name, level in ((LOG, "INFO"), (DEBUG_LOG, "DEBUG")):
            if name == DEBUG_LOG and not settings.debug:
                continue
            logger.add(
                logs / name,
                level=level,
                rotation=LogRotation(settings.file_mb),
                retention=retention,
                diagnose=False,
                enqueue=True,
                opener=_private,
            )
        logger.info(
            "Jarvis starting: run={} pid={} data_dir={} debug={}",
            new_id("R"),
            os.getpid(),
            config.paths.data_dir,
            "on" if settings.debug else "off",
        )

    def _stamp_raw(self, logs: Path) -> None:
        limit = self._config.logging.file_mb * MEGABYTE
        for name in RAW_LOGS:
            path = logs / name
            if path.is_file() and path.stat().st_size > limit:
                stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d_%H%M%S")
                path.rename(logs / f"{path.stem}.{stamp}.log")
