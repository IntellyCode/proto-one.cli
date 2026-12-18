# signals: the line format

**Owns.** The paradigm (D-065): every context and reply is lines `[tag]: text`.
`SignalRenderer` writes them, `SignalParser` reads them, `ReplyReader` reads a model reply
(recognises `<|nothing|>`, strips markdown, reads humour tags, closes unfinished text, D-067).

**Example.** `[Context]: It is 14:02, Thursday.` / `[Person]: what's the weather` /
`[Hearing]: unsure of one word`. Prompts pull the grammar from `config/prompts/paradigm.md`.

**Tests.** `tests/signals/`.
