Some candidates from your extraction sit close to memories already stored. For each candidate below,
decide one operation against its existing neighbours and reply with one JSON object and nothing
else:

```json
{
  "decisions": [
    {"candidate_index": 0, "op": "update", "target_id": "M-...", "text": "..."}
  ]
}
```

- `add`: the candidate is new information beside its neighbours. `target_id` is null; `text` is
  the candidate text or a clearer wording of it.
- `update`: the candidate refines, corrects or extends one neighbour. `target_id` is that
  neighbour; `text` is the merged sentence that replaces it and keeps every detail still true.
- `archive`: the candidate shows that one neighbour is no longer true and adds nothing of its own.
  `target_id` is that neighbour; `text` is null.
- `none`: the candidate repeats what a neighbour already says. `target_id` and `text` are null.

A candidate marked `from notes` states something {owner} asked Jarvis to remember. When it
repeats a neighbour, decide `update` of that neighbour with the merged sentence, so the stored fact
carries the note.

Give one decision per candidate index. `target_id` is always one of the `existing` ids listed under
that candidate.
