from loguru import logger
from pydantic import BaseModel

from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.sdk_session import SdkSession

REPAIR = (
    "Your reply failed validation:\n{error}\n\n"
    "Reply with the corrected JSON object only, every field with a value of its type."
)


class RepairedReply:
    """Parser for a session's JSON reply that asks the session once to correct an invalid one."""

    @staticmethod
    async def parse[T: BaseModel](
        session: SdkSession, text: str, model: type[T]
    ) -> tuple[T, float | None]:
        """Validates `text` against `model`, repairing it once through `session`.

        An invalid reply is logged whole with its validation error, and the session receives one
        follow-up that shows the error and asks for the corrected object; that reply is parsed
        whole.

        Args:
            session: The session that wrote `text`.
            text: The reply text.
            model: The pydantic model the reply describes.

        Returns:
            The validated model and the cost of the repair query, None when `text` holds.

        Raises:
            ValueError: When the repaired reply also fails validation or holds no JSON object.
        """
        try:
            return JsonReply.parse(text, model), None
        except ValueError as error:
            logger.warning("Reply invalid as {}: {}\nReply: {}", model.__name__, error, text)
            repaired, result = await session.text(REPAIR.format(error=error))
            return JsonReply.parse(repaired, model), result.cost_usd
