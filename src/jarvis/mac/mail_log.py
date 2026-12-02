from collections.abc import Awaitable, Callable

from loguru import logger


async def logged(action: str, target: str, run: Callable[[], Awaitable[str]]) -> str:
    """Runs one outward Mail action between two INFO lines and returns its result.

    The first line names `action` and the `target` id (`draft:4`, `message:7`) when the action is
    submitted; an empty `target` leaves the id out. The second line gives the outcome, `ok` or
    `failed` with the exception type, and the id. A failure propagates after its line. Each line
    holds the action and the id only.
    """
    tail = f", id={target}" if target else ""
    logger.info("Mail {} submitted{}", action, f": id={target}" if target else "")
    try:
        result = await run()
    except Exception as error:
        logger.info("Mail {} outcome: failed, {}{}", action, type(error).__name__, tail)
        raise
    logger.info("Mail {} outcome: ok{}", action, tail)
    return result
