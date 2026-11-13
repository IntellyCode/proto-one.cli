from typing import get_args

from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.sdk_message import SdkMessage


def test_a_prompt_echo_carries_its_text():
    assert PromptEcho(text="Also say DONE-TWO.").text == "Also say DONE-TWO."


def test_a_prompt_echo_is_an_sdk_message():
    assert PromptEcho in get_args(SdkMessage)
