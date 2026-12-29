from jarvis.contracts import FinalTranscript, Word

TERMS = [
    "Jarvis",
    "Moreau",
    "Alex",
    "Varga",
    "Klibanoff",
    "Marinacci",
    "Mukerji",
    "Gilboa",
    "Schmeidler",
    "Knightian",
    "maxmin",
    "ambiguity aversion",
    "Ellsberg",
]

CORRECTED = [
    ("Hey Javis, how are you doing today?", "Hey Jarvis, how are you doing today?"),
    (
        "Jarvis, what do Klibinov, Merinaxi and Mukurji say about smooth ambiguity?",
        "Jarvis, what do Klibanoff, Marinacci and Mukerji say about smooth ambiguity?",
    ),
    (
        "Summarize the maximum expected utility model of Jilbo and Schmiedler.",
        "Summarize the maximum expected utility model of Gilboa and Schmeidler.",
    ),
    (
        "Ask Vargo whether the Maximan model fits the Ellsberg data.",
        "Ask Varga whether the maxmin model fits the Ellsberg data.",
    ),
    (
        "This is Alix Moreo. Please remind me to call my father.",
        "This is Alex Moreau. Please remind me to call my father.",
    ),
    (
        "Read me the Klibanov paper and then the one by Mukarjee.",
        "Read me the Klibanoff paper and then the one by Mukerji.",
    ),
    ("as Jervis, so my personal assistant", "as Jarvis, so my personal assistant"),
]

CONTROLS = [
    "I jarred my shoulder carrying the jars to the garage.",
    "I jarg my shoulder carrying the jars to the garage.",
    "The maximum and the minimum are both shown in the table.",
    "We walked along the marina and drank from a large mug.",
    "He has lofty goals and a nightly routine of reading.",
    "Gilbert and Sullivan wrote comic operas in London.",
    "The service was nervous about the zenith of the curve.",
    "My night in the chess game was lost early.",
    "Elsewhere, the bell rang twice and everyone left.",
    "I write JavaScript and Python every day.",
    "The ambiguity in the contract caused a long argument.",
    "How are you doing JavaScript?",
    "What is the difference between risk and nation uncertainty?",
]


def final(text: str) -> FinalTranscript:
    words = [Word(text=w, start_ts=10.0 + i, end_ts=10.5 + i) for i, w in enumerate(text.split())]
    return FinalTranscript(
        ts=20.0,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words,
        tokens=[],
        corrections=[],
        t_start=10.0,
        t_end=10.0 + len(words),
        mean_confidence=0.9,
    )
