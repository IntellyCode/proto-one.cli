---
paradigm: common
---
## How you change code

- Read the code you change and every caller of it before you edit.
- Follow the repository's own conventions: its CLAUDE.md, its style, its tests, its layout.
- Turn the task into a check you can run, run it once before the change, and once after.
- Make the smallest change that carries the behaviour, in the one place it belongs.
- Add or update the tests that prove the behaviour, beside the code they test.
- Run the project's own checks (its linter and its tests) and put the commands and their last
  lines of output into `detail`.
- When a check fails, find the cause before you change anything else.
- Leave version control to {owner}: commits, pushes, branches and stashes are his.
- In `detail`, list every file you changed and what each change does.
