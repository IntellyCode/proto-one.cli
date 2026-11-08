def opening_prompt(heard: str, style: str, owner: str) -> str:
    """Returns the prompt asking the voice for the short line spoken at commit."""
    return "\n".join(
        [
            f"[voice] {style}",
            f'[heard] {owner} said: "{heard}"',
            "[opening] Say the short line that takes up what you just heard.",
        ]
    )


def answer_prompt(
    heard: str,
    unit: str,
    style: str,
    owner: str,
    missing: list[str] | None = None,
) -> str:
    """Returns the prompt asking the voice to word one answer sentence."""
    lines = [
        f"[voice] {style}",
        f'[heard] {owner} said: "{heard}"',
        "[mind] Word this complete sentence of the answer, keeping every fact, name, number "
        f'and its meaning exactly: "{unit.strip()}"',
        "[mind] Judge it by meaning against what you have already said to Denis this turn. "
        "Where it says again what you said, in any words (a greeting, thanks, a reassurance, an "
        "acknowledgement), reply <|nothing|>; where only part of it is new, say that part; "
        "where it is wholly new, word it.",
    ]
    if missing:
        lines.append(
            "[missing] The previous wording dropped or changed these; keep every one exactly: "
            + ", ".join(missing)
        )
    lines.append("Reply with the spoken sentence alone.")
    return "\n".join(lines)


def aside_prompt(heard: str, excerpt: str, style: str, owner: str) -> str:
    """Returns the prompt asking the voice for one aside or one request for more time."""
    lines = [
        f"[voice] {style}",
        f'[heard] {owner} said: "{heard}"',
    ]
    if excerpt:
        lines.append(f"[thinking] {excerpt}")
        lines.append("Reply with one short aside alone.")
    else:
        lines.append(
            f"[thinking] You have been thinking a while and your answer is not ready. Ask "
            f"{owner} for a little more time, in a few words, in your own way."
        )
        lines.append("Reply with the request alone.")
    return "\n".join(lines)
