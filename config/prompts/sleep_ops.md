Some candidates from your extraction sit close to memories already stored or to an earlier draft of
this pass. For each candidate below, decide one operation against its neighbours and reply with one
JSON object and nothing else:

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
- `archive`: the candidate supersedes one neighbour whose statement the candidate shows to be
  false. `target_id` is that neighbour; `text` is null.
- `none`: the candidate repeats what a neighbour already says. `target_id` and `text` are null.

An `earlier draft [D-...]` entry is another draft of this same pass. `update` merges the candidate
into that draft, `none` drops the candidate, and `add` stores both.

Give one decision per candidate index. `target_id` is always one of the `existing` ids or the
`earlier draft` id listed under that candidate.
