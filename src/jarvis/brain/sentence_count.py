import re

SENTENCE_END = re.compile(r"[.?!]+(?=\s|$)")
ABBREVIATION = re.compile(
    r"(?<![^\W\d_])(?:e\.?\s?g|i\.?\s?e|etc|vs|cf|mrs|mr|ms|dr|prof|st|approx|incl"
    r"|no(?=\.\s*\d))\.",
    re.IGNORECASE,
)


def count_sentences(text: str) -> int:
    """Returns the number of sentence ends in `text`.

    A sentence end is a run of `.`, `?` or `!` followed by whitespace or the end of the text. A
    run that holds `?` or `!` always counts. A run of dots counts one, and zero where it closes
    a known abbreviation (e.g., i.e., etc., vs., cf., Mr., Mrs., Ms., Dr., Prof., St., approx.,
    incl., and No. before a number), written with or without the inner dots and spaces of
    "e. g.". A dot inside a number such as "3.5" or "v2.1" belongs to the number.
    """
    spans = [match.span() for match in ABBREVIATION.finditer(text)]
    return sum(
        1
        for end in SENTENCE_END.finditer(text)
        if end.group().strip(".") or not any(a <= end.start() < b for a, b in spans)
    )
