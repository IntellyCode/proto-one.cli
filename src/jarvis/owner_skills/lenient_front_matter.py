from jarvis.worker_types.skill_file import front_matter


def lenient_front_matter(text: str) -> tuple[dict, str]:
    """Splits `SKILL.md` text into its front matter mapping and its body, as Claude Code reads it.

    The block reads as YAML. When the YAML is unreadable, each top-level `key: value` line
    (a line starting in column 0, split at its first `: `) gives one field, and the lines
    indented under it join its value.

    Raises:
        ValueError: The text opens without a `---` block or the block is unclosed.
    """
    try:
        return front_matter(text)
    except ValueError:
        if not text.startswith("---\n") or text.find("\n---\n", 4) == -1:
            raise
    end = text.find("\n---\n", 4)
    front: dict[str, str] = {}
    key = None
    for line in text[4:end].splitlines():
        if line[:1].isspace() and key is not None:
            front[key] = f"{front[key]} {line.strip()}".strip()
        elif ": " in line and not line[:1].isspace():
            key, value = line.split(": ", 1)
            front[key] = value.strip()
        elif line.endswith(":") and not line[:1].isspace():
            key = line[:-1]
            front[key] = ""
    return front, text[end + 5 :]

