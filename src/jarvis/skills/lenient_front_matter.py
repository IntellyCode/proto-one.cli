import yaml


def front_matter(text: str) -> tuple[dict, str]:
    """Splits `SKILL.md` text into its front matter mapping and its body.

    Raises:
        ValueError: The text opens without a `---` block, the block is unclosed, or its YAML is
            unreadable or holds something other than a mapping.
    """
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md opens without a front matter block")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError("the front matter block has no closing --- line")
    try:
        front = yaml.safe_load(text[4:end])
    except yaml.YAMLError as error:
        raise ValueError(f"the front matter is unreadable YAML: {error}") from error
    if not isinstance(front, dict):
        raise ValueError("the front matter holds a list or a plain value where the fields belong")
    return front, text[end + 5 :]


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

