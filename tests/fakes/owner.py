from jarvis.memory.kv_store import KvStore
from jarvis.personality.owner_name import OwnerName


def owner(name: str | None = "Alex", kv: KvStore | None = None) -> OwnerName:
    """Returns an `OwnerName` holding `name`, over `kv` for a test that learns a name."""
    named = OwnerName(kv)
    named.name = name
    return named
