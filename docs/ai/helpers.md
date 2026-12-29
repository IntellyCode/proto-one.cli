# helpers: helper processes

**Owns.** `Helper` keeps one `python -m <module>` child alive (spec on stdin, `ready` within 10 s,
restart on an unplanned exit, stop with one ERROR after three exits in 60 s); `HelperProcess`,
`HelperChannel` (the child's side, standard library only), `SampleRing` (shared-memory ring).
Users: the audio helper, the hot-key host, the badge. D-473. The protocol runs over stdin and
stdout alone; a wake is one zero byte on stdout, between JSON lines.

**Lifetime.** A helper ends at end of input, and the pipes stay out of a replaced process image,
so a helper ends with Jarvis, a reload included. The sample rings belong to Jarvis: a restarted
audio helper attaches them and plays on from their positions.

**Rule.** A helper module imports only what its own work needs; its package exports its class
lazily.

**Tests.** `tests/helpers/`, `tests/fakes/stand_in_helper.py`. Evidence: `r11_helpers.md`.
