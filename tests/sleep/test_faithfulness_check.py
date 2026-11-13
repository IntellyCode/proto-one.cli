from jarvis.sleep.faithfulness_check import MARKER_RULE, UNSUPPORTED, FaithfulnessCheck
from jarvis.sleep.ingest_extraction import IngestExtraction
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.sentence_verdict import SentenceVerdict
from tests.sleep.samples import extraction, fact


class StubChecker:
    """Stand-in checker returning one supported verdict per item, except the given indices."""

    def __init__(self, unsupported: set[int] | None = None):
        self.unsupported = unsupported or set()
        self.calls: list[tuple[list[str], str, str, str]] = []

    async def check(self, items, context, rule, job_id):
        """Records the query and returns one verdict per item."""
        self.calls.append((items, context, rule, job_id))
        return [
            SentenceVerdict(index=index, supported=index not in self.unsupported, evidence="e")
            for index in range(len(items))
        ]


class StubResolver:
    """Stand-in resolver recording each resolution it turns unresolved."""

    def __init__(self):
        self.calls: list[tuple[MarkerResolution, str]] = []

    def unresolved(self, resolution: MarkerResolution, reason: str) -> MarkerResolution:
        """Returns `resolution` as `unresolved` with `reason` and records the call."""
        self.calls.append((resolution, reason))
        return resolution.model_copy(update={"outcome": "unresolved", "reason": reason})


def parsed(episode: str, facts: list[dict]) -> IngestExtraction:
    payload = extraction(facts=facts)
    payload["episode"] = {"text": episode, "topics": ["tea"], "importance": 4}
    return IngestExtraction.model_validate(payload)


def resolution(outcome: str = "add") -> MarkerResolution:
    return MarkerResolution(
        note_ids=["N-1"], outcome=outcome, reason="said so", text="Fact.", subject="tea"
    )


async def test_supported_sentences_and_facts_survive_and_unsupported_ones_leave():
    checker = StubChecker(unsupported={1, 2})
    resolution_ = resolution("lessons")
    episode, facts, resolutions = await FaithfulnessCheck(checker, StubResolver()).check(
        parsed("One. Two.", [fact("Fact A."), fact("Fact B.")]),
        [resolution_], "Evidence.", "C-1",
    )
    assert episode == "One."
    assert [draft.text for draft in facts] == ["Fact B."]
    assert resolutions == [resolution_]
    assert checker.calls[0][1:] == ("Evidence.", MARKER_RULE, "C-1")


async def test_an_unsupported_written_resolution_becomes_unresolved():
    checker = StubChecker(unsupported={1})
    resolver = StubResolver()
    episode, facts, resolutions = await FaithfulnessCheck(checker, resolver).check(
        parsed("One.", []), [resolution()], "Evidence.", "C-1"
    )
    assert (episode, facts) == ("One.", [])
    assert [item.outcome for item in resolutions] == ["unresolved"]
    assert resolver.calls[0][1] == UNSUPPORTED


async def test_a_lessons_resolution_is_not_checked():
    checker = StubChecker()
    lesson = resolution("lessons")
    episode, facts, resolutions = await FaithfulnessCheck(checker, StubResolver()).check(
        parsed("One.", []), [lesson], "Evidence.", "C-1"
    )
    assert checker.calls[0][0] == ["One."]
    assert (episode, facts, resolutions) == ("One.", [], [lesson])


async def test_an_empty_pass_checks_no_claims():
    checker = StubChecker()
    resolver = StubResolver()
    episode, facts, resolutions = await FaithfulnessCheck(checker, resolver).check(
        parsed("", []), [], "Evidence.", "C-1"
    )
    assert (episode, facts, resolutions) == ("", [], [])
    assert checker.calls[0][0] == []
    assert resolver.calls == []
