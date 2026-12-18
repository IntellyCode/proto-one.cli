# watch: file change wakes

**Owns.** `DirectoryWatch`: kqueue on a directory and named files; `wait` returns once changes
have been quiet for `debounce_s`. Used by `sessions` for the registry and transcripts.

**Tests.** `tests/watch/` (2 files).
