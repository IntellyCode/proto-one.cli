# Contributing

## Branches

- `dev` is where work happens. Branch from it, and open your pull request against it.
- `main` holds what has been tested in daily use. `dev` merges into `main`; nothing else does.

```
git clone https://github.com/IntellyCode/proto-one.cli
cd proto-one.cli
git switch dev
git switch -c my-change
```

GitHub proposes `main` as the target of a new pull request: change it to `dev`.

## Setting up

[Getting started](docs/guide/getting-started.md) covers the installation. Your own settings go into
`config/local.yaml`, which git ignores. To run Jarvis without a microphone, on typed input and a
data folder of its own:

```
uv run jarvis --text --data-dir /tmp/jarvis-data
```

## Before you open a pull request

```
uv run ruff format src tests tools
uv run ruff check src tests
uv run pytest -q
```

A test describes behaviour a person or a caller can observe, through a package's public class or
through the whole app. Examples in tests and prompts use invented names.

## Finding your way

[docs/ai/MAP.md](docs/ai/MAP.md) shows the packages and how they talk. Each package has a dossier
beside it: what it owns, its contracts and the decisions behind it. Read it before you change the
package, and update it in the same commit. [docs/ai/testing.md](docs/ai/testing.md) explains the
tests.

## Other systems

Jarvis is built for macOS on Apple silicon. Code that needs macOS loads only there, so a driver for
another system is a new file beside the Mac one. Such drivers are welcome as pull requests.
