import json

from jarvis.contracts import (
    Expression,
    FaceFrame,
    HeartbeatRecord,
    HumanState,
    ProposalOutcome,
    SpeechProposal,
)
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage


def human(present: bool) -> HumanState:
    return HumanState(
        ts=0.0,
        present=present,
        n_people=int(present),
        identity=None,
        identity_conf=0.0,
        attention="screen" if present else None,
        head_yaw_deg=None,
        head_pitch_deg=None,
        expression=Expression(top_label=None, valence=None, arousal=None, conf=0.0),
        activity="typing" if present else "absent",
        activity_conf=0.9,
        description="Denis is typing." if present else "Nobody is there.",
        description_source="template",
        description_age_s=0.0,
    )


def record(page: str, ts: float, outcome: str = "quiet") -> HeartbeatRecord:
    return HeartbeatRecord(
        tick_id=f"H-{page}-{ts}",
        tick_type="wiki_read",
        ts=ts,
        page=page,
        outcome=outcome,
        summary=None,
        question=None,
        importance=None,
        proposal_id=None,
        cost_usd=None,
    )


def reply(text: str, cost: float = 0.02) -> list[SdkMessage]:
    return [
        AssistantText(text=text),
        RunResult(
            session_id="s-1",
            num_turns=2,
            cost_usd=cost,
            stop_reason="end_turn",
            is_error=False,
            result=text,
        ),
    ]


GIST = {
    "text": "Knight wrote in 1921 that risk differs from uncertainty.\n\nThe page shows why.",
    "cues": ["risk", "uncertainty", "Knight"],
    "relation": None,
    "concept_slugs": [],
}

APPRAISAL = {
    "source_ref": "page",
    "episode": "Jarvis read the page on Knight.",
    "quote": None,
    "novelty": "surprising",
    "prediction_id": None,
    "prediction_outcome": None,
    "concern_ids": ["K-understand"],
    "conduciveness": "helps",
    "agency": "author",
    "coping": "handled",
    "norm_fit": "fits",
    "norm_commit_id": None,
    "feeling": "fascination",
    "salience": 3,
    "elegance": 1,
    "elegance_reason": None,
    "humour_type": None,
    "bearing": [],
    "reason": "One distinction carries the whole argument.",
}


def prediction() -> list[SdkMessage]:
    return reply(json.dumps({"topic": "risk", "text": "The page defines risk."}), cost=0.01)


def read(
    outcome: str = "quiet",
    importance: int = 0,
    worth_saying: bool = False,
    grade: str = "miss",
    quote: str = "wiki",
    appraisal: dict | None = None,
    relation: str | None = None,
    cost: float = 0.02,
) -> list[SdkMessage]:
    instruction = "Tell Denis the two puzzles share a cause." if worth_saying else None
    return reply(
        json.dumps(
            {
                "outcome": outcome,
                "summary": "The page links two puzzles." if outcome == "finding" else "",
                "question": "Do the puzzles share a cause?" if outcome == "finding" else None,
                "worth_saying": worth_saying,
                "importance": importance,
                "instruction": instruction,
                "gist": {**GIST, "relation": relation},
                "grade": {"prediction_id": "H-x", "outcome": grade, "evidence_quote": quote},
                "appraisal": appraisal,
            }
        ),
        cost=cost,
    )


def tick(**fields) -> tuple[list[SdkMessage], list[SdkMessage]]:
    """The two scripted replies of one tick: the prediction, then the read."""
    return prediction(), read(**fields)


def finding(importance: int, worth_saying: bool) -> tuple[list[SdkMessage], list[SdkMessage]]:
    return tick(outcome="finding", importance=importance, worth_saying=worth_saying)


async def concerns() -> str:
    return "K-understand: understand how the wiki's ideas fit together."


async def no_interest(candidates: list[str]) -> str | None:
    return None


class Faces:
    """`FaceSourcePort` stand-in that returns a fixed human state."""

    def __init__(self, state: HumanState | None):
        self.state = state

    def window(self, ms: int) -> list[FaceFrame]:
        """Returns no frames."""
        return []

    def latest_state(self) -> HumanState | None:
        """Returns the fixed state."""
        return self.state


class Proposals:
    """`ProposalPort` stand-in that accepts every proposal and keeps it."""

    def __init__(self):
        self.proposals: list[SpeechProposal] = []

    async def propose_speech(self, proposal: SpeechProposal) -> ProposalOutcome:
        """Appends `proposal` to `proposals` and accepts it."""
        self.proposals.append(proposal)
        return "accepted"
