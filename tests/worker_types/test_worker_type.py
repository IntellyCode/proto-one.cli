from jarvis.worker_types.worker_type import WorkerType


def test_section_fills_owner_and_name_and_leaves_other_braces():
    kind = WorkerType(
        slug="email-drafts",
        name="Email drafts",
        when="Drafting an email.",
        skill='Ask {owner} and sign as {name}. Code: {"a": 1}',
    )

    section = kind.section("Ada", "Jo")

    assert section.startswith("## Your way of working: Email drafts\n")
    assert 'Ask Ada and sign as Jo. Code: {"a": 1}' in section
