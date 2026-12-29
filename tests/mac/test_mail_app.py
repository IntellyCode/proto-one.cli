import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import jarvis.mac.mail as mail_package
import jarvis.mac.safari as safari_package
from jarvis.mac.access_error import AccessError
from jarvis.mac.mail.mail_app import LOCATE, TO_BOX
from jarvis.mac.mail.mail_drafts import FIND_DRAFT
from jarvis.mac.mail.mail_settings import TARGET
from jarvis.mac.osa_error import OsaError
from tests.mac.script_fake import mail_app

STUB = """const none={exists:()=>false};const named={byName:()=>none,byId:()=>none,name:()=>[]};
const mail={accounts:named,mailboxes:named,rules:named,signatures:named,ldapServers:named,
outgoingMessages:[]};
const found={exists:()=>true,mailboxes:named};
try{%s}catch(e){console.log(e.message)}"""


async def test_parallel_asks_run_one_script_at_a_time():
    mail, mac = mail_app()
    running: list[int] = [0, 0]

    async def hold(*args: str) -> str:
        running[0] += 1
        running[1] = max(running)
        await asyncio.sleep(0.01)
        running[0] -= 1
        return ""

    mac.rule("probe", hold)
    await asyncio.gather(*(mail.ask("probe", str(i)) for i in range(5)))
    assert running[1] == 1


async def test_a_closed_mail_that_stays_closed_is_still_starting():
    mail, mac = mail_app()
    mac.rule(".running()", "false")
    mac.rule("open -g", "")
    mail._app._launcher._deadline_s = 0.01
    with pytest.raises(AccessError, match="still starting"):
        await mail.ask("probe")
    assert mac.ran("probe") == []


async def test_ask_passes_the_call_limit():
    mail, mac = mail_app("ok")
    await mail.ask("probe", "one", timeout_s=2.5)
    assert mac.limits == [2.5]


async def test_a_loading_inbox_is_asked_again():
    loading = OsaError("execution error: Mail got an error: Invalid index. (-1719)")
    mail, mac = mail_app(loading, "done")
    assert await mail.ask_loaded("probe", "a") == "done"
    assert mac.ran("probe") == [("a",), ("a",)]


async def test_a_1743_error_raises_access_error_naming_automation():
    mail, _ = mail_app(OsaError("execution error: Not authorized to send Apple events. (-1743)"))
    with pytest.raises(AccessError, match="Automation"):
        await mail.ask("probe")


@pytest.mark.skipif(shutil.which("node") is None, reason="runs the script functions under node")
@pytest.mark.parametrize(
    ("functions", "call", "sentence"),
    [
        (LOCATE, 'box(mail,"work","Old")', "No account named work."),
        (LOCATE, 'box(mail,"","Old")', "No mailbox named Old in account ."),
        (LOCATE, 'box(mail,"On My Mac","Old")', "No mailbox named Old in account On My Mac."),
        (
            LOCATE,
            'mail.inbox={messages:named};message(mail,"","inbox","12")',
            "No message 12 in inbox; list or search again to see where it is.",
        ),
        (TO_BOX, 'toBox(mail,"work","Old")', "No destination account named work."),
        (
            TO_BOX,
            'mail.accounts={byName:()=>found};toBox(mail,"work","Old")',
            "No destination mailbox named Old in account work.",
        ),
        (
            LOCATE,
            'mail.accounts={byName:()=>found};box(mail,"work","Old")',
            "No mailbox named Old in account work.",
        ),
        (TO_BOX, 'toBox(mail,"","Old")', "No destination mailbox named Old in account ."),
        (
            FIND_DRAFT,
            'draft(mail,"1","Plans")',
            "No open draft has that position and subject; mail_drafts lists them.",
        ),
        (
            FIND_DRAFT,
            'mail.outgoingMessages=[{subject:()=>"P"},{subject:()=>"P"}];draft(mail,"1","P")',
            "Two open drafts are titled «P»; close or retitle one.",
        ),
        (TARGET, 'target(mail,"account","work")', "No account named work."),
        (
            TARGET,
            'target(mail,"rule","Gone")',
            "Mail holds no rule of that name; mail_settings op rules lists them.",
        ),
        (
            TARGET,
            'target(mail,"ldap","Gone")',
            "Mail holds no ldap of that name; mail_settings op ldap lists them.",
        ),
    ],
)
def test_a_script_refuses_with_its_sentence(functions: str, call: str, sentence: str):
    script = STUB % f"{functions}\n{call}"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == f"JARVIS:{sentence}"


@pytest.mark.parametrize("package", [mail_package, safari_package])
def test_every_thrown_code_of_the_scripts_is_a_sentence(package):
    sources = "".join(p.read_text() for p in Path(package.__file__).parent.glob("*.py"))
    assert re.findall(r'new Error\(\s*"(?!JARVIS:)[^"]*"', sources) == []


async def test_a_thrown_sentence_reaches_the_caller_alone():
    refusal = OsaError("execution error: Error: JARVIS:No account named work. (-2700)")
    mail, _ = mail_app(refusal)
    with pytest.raises(ValueError) as error:
        await mail.ask("probe", json.dumps([]))
    assert str(error.value) == "No account named work."
