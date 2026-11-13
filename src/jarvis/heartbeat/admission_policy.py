from datetime import datetime, timedelta

from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts.events.human_state import HumanState
from jarvis.heartbeat.admission import Admission
from jarvis.heartbeat.quiet_hours import QuietHours


class AdmissionPolicy:
    """The code-only rules that admit a heartbeat tick.

    A tick is admitted outside quiet hours, with no conversation open, at least
    `after_conversation_min` after the last turn, one interval after the last tick, and with the
    daily budget unspent; the first failing rule names the rejection. The interval is
    `present_interval_min` while the owner is present and `absent_interval_min` while absent,
    times `backoff`. Presence comes from the human state when a camera supplies one; without it, the
    owner is present while the latest user turn ended at most `presence_window_min` ago.
    """

    def __init__(self, config: HeartbeatConfig) -> None:
        self._quiet = QuietHours(config.quiet_start, config.quiet_end)
        self._after_turn_s = config.after_conversation_min * 60.0
        self._present_s = config.present_interval_min * 60.0
        self._absent_s = config.absent_interval_min * 60.0
        self._presence_s = config.presence_window_min * 60.0

    def decide(
        self,
        now: float,
        local: datetime,
        last_turn_ts: float | None,
        last_user_turn_ts: float | None,
        human: HumanState | None,
        budget_ok: bool,
        last_tick_ts: float | None,
        backoff: int,
        conversation_open: bool,
    ) -> Admission:
        """Decides whether a tick runs at `now`.

        Args:
            now: The wall-clock time of the check.
            local: `now` as a local datetime.
            last_turn_ts: The end of the latest turn, or None before the first turn.
            last_user_turn_ts: The end of the latest user turn, spoken or typed, or None.
            human: The latest human state, or None without a camera.
            budget_ok: Whether the `heartbeat` role is within its daily budget.
            last_tick_ts: The time of the latest tick, or None before the first tick.
            backoff: The interval multiplier.
            conversation_open: Whether a conversation is open.

        Returns:
            The verdict, with the seconds until the next check worth making.
        """
        if human is not None:
            present = human.present
        else:
            present = last_user_turn_ts is not None and now - last_user_turn_ts <= self._presence_s
        interval = (self._present_s if present else self._absent_s) * backoff
        if self._quiet.contains(local):
            return _reject("quiet hours", self._quiet.seconds_to_end(local))
        if conversation_open:
            return _reject("conversation open", self._after_turn_s)
        if last_turn_ts is not None and now - last_turn_ts < self._after_turn_s:
            return _reject("recent turn", last_turn_ts + self._after_turn_s - now)
        if last_tick_ts is not None and now - last_tick_ts < interval:
            return _reject("interval", last_tick_ts + interval - now)
        if not budget_ok:
            tomorrow = local + timedelta(days=1)
            midnight = tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)
            return _reject("daily budget spent", (midnight - local).total_seconds())
        return Admission(admit=True, reason="due", next_check_s=interval)


def _reject(reason: str, next_check_s: float) -> Admission:
    return Admission(admit=False, reason=reason, next_check_s=next_check_s)
