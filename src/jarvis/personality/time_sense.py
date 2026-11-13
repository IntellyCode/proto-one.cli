from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from jarvis.contracts import ConversationRecord
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.turn_log import TurnLog
from jarvis.people.owner_name import OwnerName

BANDS = (
    (5, "night"),
    (8, "early_morning"),
    (12, "morning"),
    (17, "afternoon"),
    (21, "evening"),
    (24, "late_evening"),
)


class TimeSense:
    """Clock arithmetic rendered in words, in the configured time zone.

    Durations show their two largest units, the second only when nonzero: "3 min 20 s",
    "20 h 32 min", "2 d 4 h". A moment shows its day relative to now ("today", "yesterday", the
    weekday within a week, the date beyond) with its clock time and its age. The time-of-day bands
    end at 05:00 (night), 08:00 (early morning), 12:00 (morning), 17:00 (afternoon), 21:00 (evening)
    and midnight (late evening). An unset time zone uses the system local zone.
    """

    def __init__(
        self,
        turns: TurnLog,
        conversations: ConversationStore,
        heartbeats: HeartbeatLog,
        timezone: str | None,
        owner: OwnerName,
    ) -> None:
        self._turns = turns
        self._conversations = conversations
        self._heartbeats = heartbeats
        self._zone = None if timezone is None else ZoneInfo(timezone)
        self._owner = owner

    async def block(self, now: float, conversation: ConversationRecord | None) -> str:
        """Returns the time block of a prompt at `now`.

        The block names the local date, time and time-of-day band; how long `conversation` has
        run; the time since the owner's last message; when the previous conversation ended; and
        the uningested heartbeat findings since then. Lines without data are left out.
        """
        local = self.local(now)
        band = self.band(now).replace("_", " ")
        lines = [f"Now: {local:%a %Y-%m-%d %H:%M} {local.tzname()}, {band}."]
        if conversation is not None:
            lines.append(f"This conversation started {self.ago(conversation.started_ts, now)}.")
        last = await self._turns.last_user_turn()
        if last is not None:
            lines.append(f"Last message from {self._owner.label}: {self.ago(last.t_end, now)}.")
        previous = await self._conversations.previous()
        since, label = 0.0, "so far"
        if previous is not None:
            since, label = previous.ended_ts, "since then"
            lines.append(f"Previous conversation ended {self.moment(previous.ended_ts, now)}.")
        findings = [record for record in await self._heartbeats.uningested() if record.ts >= since]
        if findings:
            lines.append(
                f"Heartbeat findings {label}: {len(findings)}, the latest "
                f"{self.moment(findings[-1].ts, now)}."
            )
        return "\n".join(lines)

    def local(self, ts: float) -> datetime:
        """Returns `ts` as an aware datetime in the configured zone."""
        return datetime.fromtimestamp(ts, UTC).astimezone(self._zone)

    def parse(self, text: str) -> float:
        """Returns the epoch time of an ISO 8601 date or date-time; one without offset is local."""
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is None and self._zone is not None:
            moment = moment.replace(tzinfo=self._zone)
        return moment.timestamp()

    def band(self, now: float) -> str:
        """Returns the time-of-day band of `now`, for example `late_evening`."""
        hour = self.local(now).hour
        return next(name for end, name in BANDS if hour < end)

    def duration(self, seconds: float) -> str:
        """Returns `seconds` in words, for example "3 min 20 s"."""
        days, rest = divmod(round(seconds), 86_400)
        hours, rest = divmod(rest, 3_600)
        minutes, secs = divmod(rest, 60)
        units = [(days, "d"), (hours, "h"), (minutes, "min"), (secs, "s")]
        first = next((i for i, (value, _) in enumerate(units) if value), len(units) - 1)
        shown = [units[first], *(unit for unit in units[first + 1 : first + 2] if unit[0])]
        return " ".join(f"{value} {unit}" for value, unit in shown)

    def ago(self, ts: float, now: float) -> str:
        """Returns the age of `ts` at `now`, for example "3 min 20 s ago"."""
        return f"{self.duration(now - ts)} ago"

    def moment(self, ts: float, now: float) -> str:
        """Returns `ts` relative to `now`, for example "yesterday 22:40 (20 h 32 min ago)"."""
        local = self.local(ts)
        days = (self.local(now).date() - local.date()).days
        match days:
            case 0:
                day = "today"
            case 1:
                day = "yesterday"
            case _ if days < 7:
                day = f"{local:%a}"
            case _:
                day = f"{local:%Y-%m-%d}"
        return f"{day} {local:%H:%M} ({self.ago(ts, now)})"
