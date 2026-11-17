from collections.abc import Awaitable, Callable

from loguru import logger


async def logged(action: str, facts: str, run: Callable[[], Awaitable[str]]) -> str:
    """Runs one outward Mail action between two INFO lines and returns its result.

    The first line names `action` and its `facts` (account, recipients, subject, id) when the
    action is submitted; the second line gives the outcome, a failure included, which then
    propagates.
    """
    logger.info("Mail {} submitted: {}", action, facts)
    try:
        result = await run()
    except Exception as error:
        logger.info("Mail {} outcome: failed, {}: {}", action, type(error).__name__, error)
        raise
    logger.info("Mail {} outcome: {}", action, result)
    return result
