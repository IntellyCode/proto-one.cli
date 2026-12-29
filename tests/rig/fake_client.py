"""One `ClaudeSDKClient`: the CLI's messages, hooks, tools and transcript."""

import asyncio
import inspect
import json
import uuid

from claude_agent_sdk import (
    AssistantMessage,
    CLIConnectionError,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

from tests.rig.permission import PREFIX, denial, invoke, served, standing
from tests.rig.query import Query

FORK_S = 0.35
"""The time a resumed session takes to connect, as the CLI's does."""


class FakeClient:
    """Plays one CLI process against the shared transcripts of `FakeClaude`."""

    def __init__(self, claude, options):
        self.claude = claude
        self.options = options
        extra = options.extra_args or {}
        self.replays = "replay-user-messages" in extra
        self.sid = options.resume or extra.get("session-id") or str(uuid.uuid4())
        self.queue: asyncio.Queue = asyncio.Queue()
        self.turn: asyncio.Task | None = None
        self.connected = False
        self.kind = self._kind(extra)
        self.open_calls: list[str] = []

    def _kind(self, extra) -> str:
        if "speak" in served(self.options):
            return "system1"
        return "pass" if "no-session-persistence" in extra else "agent"

    @property
    def history(self) -> list[tuple]:
        """The session's transcript."""
        return self.claude.transcripts.setdefault(self.sid, [])

    async def connect(self, prompt=None):
        """Opens the session, resumed or forked as its options say."""
        if self.options.resume:
            await asyncio.sleep(FORK_S)
        if self.options.fork_session:
            await self.claude.before_fork()
            kept = self.claude.transcripts[self.options.resume]
            ids = [entry[0] for entry in kept]
            end = ids.index(self.options.resume_session_at) + 1
            self.sid = (self.options.extra_args or {}).get("session-id") or str(uuid.uuid4())
            self.claude.transcripts[self.sid] = kept[:end]
        self.connected = True
        self.claude.clients.append(self)
        self._write()

    async def disconnect(self):
        """Ends the session."""
        self.connected = False
        if self.turn:
            self.turn.cancel()

    async def query(self, prompt, session_id="default"):
        """Takes one query and starts its turn."""
        if self.claude.unreachable:
            raise CLIConnectionError("unreachable")
        if not isinstance(prompt, str):
            blocks = [message["message"]["content"] async for message in prompt]
            prompt = "\n".join(
                content if isinstance(content, str) else content[0].get("text", "")
                for content in blocks
            )
        self.turn = asyncio.create_task(self._run(prompt))

    async def receive_messages(self):
        """Yields the CLI's messages; a lost connection raises."""
        while True:
            message = await self.queue.get()
            if isinstance(message, Exception):
                raise message
            yield message

    async def interrupt(self):
        """Cuts the running turn; open tool calls end as interrupted."""
        if self.turn is None or self.turn.done():
            return
        self.turn.cancel()
        await asyncio.gather(self.turn, return_exceptions=True)
        for call in self.open_calls:
            self._tool_result(call, "[Request interrupted by user]", True)
        self.open_calls = []
        self._result("error_during_execution", True)

    def _put(self, message):
        self.queue.put_nowait(message)

    def _keep(self, *entry) -> str:
        entry_id = str(uuid.uuid4())
        self.history.append((entry_id, *entry))
        self._write()
        return entry_id

    def _write(self):
        """Keeps the session's transcript file where the CLI keeps it, with `claude.disk` on."""
        if not self.claude.disk or "no-session-persistence" in (self.options.extra_args or {}):
            return
        folder = _get_project_dir(_canonicalize_path(str(self.options.cwd)))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{self.sid}.jsonl").write_text(json.dumps(self.history, default=str))

    def _event(self, event):
        self._put(StreamEvent(uuid=str(uuid.uuid4()), session_id=self.sid, event=event))

    def _result(self, subtype="success", error=False, result=""):
        self._put(
            ResultMessage(
                subtype=subtype,
                duration_ms=1,
                duration_api_ms=1,
                is_error=error,
                num_turns=1,
                session_id=self.sid,
                stop_reason="end_turn",
                total_cost_usd=0.0,
                result=result,
                usage=self._usage(),
            )
        )

    def _usage(self) -> dict | None:
        tokens = self.claude.context_tokens
        return None if tokens is None else {"input_tokens": tokens}

    def _assistant(self, block, *entry):
        entry_id = self._keep(*entry)
        self._put(AssistantMessage(content=[block], model="m", session_id=self.sid, uuid=entry_id))

    def _tool_result(self, call: str, text: str, failed: bool):
        entry_id = self._keep("result", call, text, failed)
        block = ToolResultBlock(tool_use_id=call, content=text, is_error=failed)
        self._put(UserMessage(content=[block], uuid=entry_id))

    async def _context(self) -> str:
        parts = []
        for matcher in (self.options.hooks or {}).get("UserPromptSubmit", []):
            for hook in matcher.hooks:
                answer = await hook({"hook_event_name": "UserPromptSubmit"}, None, None)
                parts.append(answer["hookSpecificOutput"]["additionalContext"])
        return "\n".join(parts)

    async def _run(self, prompt: str):
        entry_id = self._keep("user", prompt)
        if self.replays:
            self._put(UserMessage(content=prompt, uuid=entry_id))
        if self.claude.spent:
            self._result(error=True, result="Claude usage limit reached")
            return
        context = await self._context()
        asked = Query(self, prompt, context, list(self.history))
        self.claude.queries.append(asked)
        steps = self.claude.answer(asked)
        generator = steps if inspect.isgenerator(steps) else None
        answer = None
        iterator = iter(steps)
        while True:
            try:
                step = generator.send(answer) if generator else next(iterator)
            except StopIteration:
                break
            answer = None
            match step:
                case ("text", text):
                    self._event(
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "text_delta", "text": text},
                        }
                    )
                    self._assistant(TextBlock(text=text), "text", text)
                case ("tool", name, args):
                    full = name if name[0].isupper() else PREFIX + name
                    answer = await self._call(full, args)
                case ("wait", event):
                    await event.wait()
                case ("lose",):
                    self._put(CLIConnectionError("connection lost"))
                    return
        self._result()

    async def _call(self, name: str, args: dict) -> str:
        call = f"toolu_{uuid.uuid4().hex[:24]}"
        self._event(
            {
                "type": "content_block_start",
                "index": 1,
                "content_block": {"type": "tool_use", "id": call, "name": name, "input": {}},
            }
        )
        self._event(
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)},
            }
        )
        self.open_calls.append(call)
        self._assistant(ToolUseBlock(id=call, name=name, input=args), "call", call, name, args)
        short = name.removeprefix(PREFIX)
        refused = await denial(self.options, name, args, call=call)
        if refused is None and standing(self.options, name) == "closed":
            refused = f"{name} is closed to this session."
        if refused is not None:
            text, failed = refused, True
        elif name.startswith(PREFIX):
            self.claude.started.append(short)
            text, failed = await invoke(self.options, short, args)
        else:
            text, failed = "done", False
        self.claude.results.append((self.kind, short, args, text, failed))
        self.open_calls.remove(call)
        self._tool_result(call, text, failed)
        return text
