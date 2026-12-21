# Contributing to placeprobe

Thanks for helping. Small, focused pull requests are easiest to review.

## Setup

```bash
git clone https://github.com/Skelf-Research/placeprobe.git
cd placeprobe
uv sync
uv run pytest
```

You do not need an API key to run the tests. They use a fake model client
(`tests/conftest.py`). Please keep it that way: tests must never call a real model or
any other network service.

## Before opening a pull request

```bash
uv run ruff check .
uv run ruff format .
uv run pytest
```

CI runs the same commands on Python 3.11, 3.12 and 3.13 and builds the Docker image.

## Guidelines

- Keep the tool single-user and self-hosted. Features aimed at running a paid or
  multi-tenant service are out of scope.
- Do not weaken privacy defaults: uploads must stay metadata-free, and images should
  not be kept longer than the configured retention.
- Do not add features whose main use is identifying or tracking people.
- If you change the prompt, explain why in the pull request and include a few before
  and after examples. Never commit real photos of people.
- Add or update tests for behaviour changes.

## Reporting bugs

Open an issue with what you did, what you expected, and what happened. Include the
model and provider you used. Do not attach images you do not have the right to share.

## Releasing

1. Move the `[Unreleased]` entries in `CHANGELOG.md` under a new `## [X.Y.Z] - YYYY-MM-DD` heading and set the same version in `pyproject.toml`.
2. Commit, then tag and push the tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. The Release workflow creates the GitHub Release with that changelog section as its notes. It fails if the section is missing.
