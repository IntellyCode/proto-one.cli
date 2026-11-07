import json

from pydantic import BaseModel


class JsonReply:
    """Parser for model replies that carry one JSON object inside free text."""

    @staticmethod
    def parse[T: BaseModel](text: str, model: type[T]) -> T:
        """Validates the first JSON object in `text` against `model`.

        Args:
            text: The reply text, with any prose or code fences around the object.
            model: The pydantic model the object describes.

        Returns:
            The validated model.

        Raises:
            ValueError: When `text` holds no JSON object.
        """
        decoder = json.JSONDecoder()
        start = text.find("{")
        while start != -1:
            try:
                value, _ = decoder.raw_decode(text, start)
            except json.JSONDecodeError:
                start = text.find("{", start + 1)
                continue
            if isinstance(value, dict):
                return model.model_validate(value)
            start = text.find("{", start + 1)
        raise ValueError(f"No JSON object in reply: {text[:200]!r}")
