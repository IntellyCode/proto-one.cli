import json

from jarvis.sdk.json_reply import JsonReply
from jarvis.worker_types.new_type import NewType
from jarvis.worker_types.rule_citation import RuleCitation
from jarvis.worker_types.skill_escalation import SkillEscalation
from jarvis.worker_types.skill_reply import SkillReply
from jarvis.worker_types.type_revision import TypeRevision


def test_a_fenced_reply_reads_new_types_revisions_escalations_and_citations():
    payload = {
        "new": [
            {
                "name": "Email drafts",
                "when": "Drafting an email.",
                "skill": "## The work\nWrite it.",
                "tasks": ["K-1", "K-2"],
                "reason": "Three drafts in one week.",
                "citations": [{"rule": "Write it.", "tasks": ["K-1", "K-2"]}],
            }
        ],
        "revise": [
            {
                "type": "email-drafts",
                "when": "Drafting a reply.",
                "skill": "## The work\nWrite it shorter.",
                "tasks": ["K-3"],
            }
        ],
        "escalate": [
            {
                "item": "email-drafts",
                "tasks": ["K-3"],
                "question": "Which tone fits the owner?",
                "reason": "The corrections disagree.",
            }
        ],
    }
    text = f"Here it is.\n```json\n{json.dumps(payload)}\n```"

    reply = JsonReply.parse(text, SkillReply)

    assert reply.new == [
        NewType(
            name="Email drafts",
            when="Drafting an email.",
            skill="## The work\nWrite it.",
            tasks=["K-1", "K-2"],
            reason="Three drafts in one week.",
            citations=[RuleCitation(rule="Write it.", tasks=["K-1", "K-2"])],
        )
    ]
    assert reply.revise == [
        TypeRevision(
            type="email-drafts",
            when="Drafting a reply.",
            skill="## The work\nWrite it shorter.",
            tasks=["K-3"],
        )
    ]
    assert reply.escalate == [
        SkillEscalation(
            item="email-drafts",
            tasks=["K-3"],
            question="Which tone fits the owner?",
            reason="The corrections disagree.",
        )
    ]
