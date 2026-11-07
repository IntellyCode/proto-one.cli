import re

from jarvis.contracts import WorkerTaskRecord

OPEN_STATE = re.compile(r"\b(still|remain\w*|stays?)\b.*\b(open|running|queued|pending)\b", re.I)
TASK_WORD = re.compile(r"\b(task|research|worker|question|comparison)", re.I)
FINISHED = frozenset({"done", "cancelled"})
OPEN = frozenset({"queued", "running"})
TASK_STATE_RULE = (
    "A claim about the state at the end of the conversation is checked against the latest "
    "evidence. The task records give each task's current status and the stored memories show "
    "what Jarvis saved from the conversation; both outrank anything a turn said earlier. A "
    "request to remember or save something is fulfilled when a stored memory records it. A "
    "question, plan or discussion that a turn raised and no later evidence closes is open, so a "
    "claim that it stays open is supported. A claim about mood or presence is checked against "
    "the presence lines and the turns."
)


class TaskStateGuard:
    """The code check of task-state claims, run before any model check of a conversation.

    `OPEN` holds the statuses of unfinished tasks; `TASK_STATE_RULE` is the rule the sentence
    check of the same claims follows.
    """

    def fails(self, sentence: str, tasks: list[WorkerTaskRecord]) -> bool:
        """Returns whether `sentence` calls work open while every task of `tasks` is finished.

        The sentence fails when `tasks` holds at least one task, every task is done or
        cancelled, and the sentence matches `OPEN_STATE` and holds a `TASK_WORD`.
        """
        return (
            bool(tasks)
            and all(task.status in FINISHED for task in tasks)
            and OPEN_STATE.search(sentence) is not None
            and TASK_WORD.search(sentence) is not None
        )
