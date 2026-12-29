from jarvis.tools.send_approval import CODE_TTL_S, SendApproval


class Clock:
    """A settable clock."""

    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        """Returns the set time."""
        return self.now


class Sender:
    """Counts the sends it runs."""

    def __init__(self):
        self.sent = 0

    async def run(self) -> str:
        """Counts one send."""
        self.sent += 1
        return "Sent."


def reply(result: dict) -> str:
    return result["content"][0]["text"]


def code_of(staged: str) -> str:
    return staged.split("Code: ")[1].split(",")[0]


async def test_a_call_without_a_code_returns_the_preview_and_a_code_and_sends_nothing():
    approval, sender = SendApproval(), Sender()
    staged = reply(await approval.send("mail_send", {}, "Send to anna.", sender.run))
    assert "Send to anna." in staged and "Code: " in staged and "mail_send" in staged
    assert sender.sent == 0


async def test_the_matching_code_sends_once():
    approval, sender = SendApproval(), Sender()
    code = code_of(reply(await approval.send("mail_send", {}, "p", sender.run)))
    result = await approval.send("mail_send", {"confirm": code}, "p", sender.run)
    assert reply(result) == "Sent." and sender.sent == 1


async def test_a_used_code_refuses():
    approval, sender = SendApproval(), Sender()
    code = code_of(reply(await approval.send("mail_send", {}, "p", sender.run)))
    await approval.send("mail_send", {"confirm": code}, "p", sender.run)
    result = await approval.send("mail_send", {"confirm": code}, "p", sender.run)
    assert "unknown or already used" in reply(result) and sender.sent == 1


async def test_a_wrong_code_refuses():
    approval, sender = SendApproval(), Sender()
    await approval.send("mail_send", {}, "p", sender.run)
    result = await approval.send("mail_send", {"confirm": "zzzzzz"}, "p", sender.run)
    assert "unknown or already used" in reply(result) and sender.sent == 0


async def test_an_expired_code_refuses():
    clock = Clock()
    approval, sender = SendApproval(clock=clock), Sender()
    code = code_of(reply(await approval.send("mail_send", {}, "p", sender.run)))
    clock.now = CODE_TTL_S + 1
    result = await approval.send("mail_send", {"confirm": code}, "p", sender.run)
    assert "expired" in reply(result) and sender.sent == 0


async def test_content_changed_after_staging_refuses_and_spends_the_code():
    approval, sender = SendApproval(), Sender()
    code = code_of(reply(await approval.send("mail_send", {}, "to anna", sender.run)))
    changed = await approval.send("mail_send", {"confirm": code}, "to bo", sender.run)
    again = await approval.send("mail_send", {"confirm": code}, "to anna", sender.run)
    assert "differs" in reply(changed) and "unknown" in reply(again) and sender.sent == 0


async def test_a_code_belongs_to_its_tool():
    approval, sender = SendApproval(), Sender()
    code = code_of(reply(await approval.send("mail_send", {}, "p", sender.run)))
    result = await approval.send("whatsapp_send", {"confirm": code}, "p", sender.run)
    assert "differs" in reply(result) and sender.sent == 0


async def test_a_code_is_bound_to_every_argument_of_its_call():
    approval, sender = SendApproval(), Sender()
    call = {"message_id": 7, "to": ["kim@example.com"]}
    code = code_of(reply(await approval.send("mail_redirect", call, "p", sender.run)))
    other = {**call, "message_id": 17, "confirm": code}
    result = await approval.send("mail_redirect", other, "p", sender.run)
    assert "differs" in reply(result) and sender.sent == 0
