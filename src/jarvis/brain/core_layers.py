from jarvis.personality import Personality


class CoreLayers:
    """The layer every session prompt shares: the enclave, the whole essay of `core.md`."""

    def __init__(self, personality: Personality):
        self._personality = personality

    def enclave(self) -> str:
        """Returns the whole essay of `core.md`."""
        return self._personality.core.text()
