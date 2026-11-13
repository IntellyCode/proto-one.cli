def kept_turns(alias: str) -> str:
    """The SQL condition on the turns table under `alias` that keeps a turn for memory.

    A kept turn is spoken on the record and lies outside the source turns of every forgotten
    memory.
    """
    return (
        f"{alias}.off_record = 0 AND {alias}.turn_id NOT IN (SELECT j.value FROM memories f, "
        "json_each(f.source_turn_ids) j WHERE json_extract(f.attrs, '$.forgotten') IS NOT NULL)"
    )
