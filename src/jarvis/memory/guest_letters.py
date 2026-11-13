from string import ascii_uppercase


class GuestLetters:
    """Letters the persons a transcript names who are absent from the stored people.

    The letters run in order of first appearance: `A` to `Z`, then `AA`, `AB` and on.
    """

    def __init__(self) -> None:
        self._letters: dict[str, str] = {}

    def letter(self, person_id: str) -> str:
        """Returns the letter of `person_id`, assigning the next letter on its first appearance."""
        if person_id not in self._letters:
            self._letters[person_id] = _letter(len(self._letters))
        return self._letters[person_id]


def _letter(index: int) -> str:
    if index < len(ascii_uppercase):
        return ascii_uppercase[index]
    return ascii_uppercase[index // len(ascii_uppercase) - 1] + ascii_uppercase[
        index % len(ascii_uppercase)
    ]
