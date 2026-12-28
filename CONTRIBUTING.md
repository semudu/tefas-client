# Contributing to `tefas-client`

Thank you for your interest in contributing to `tefas-client`!

## Development Setup

We use [uv](https://docs.astral.sh/uv/) for dependency and environment management.

```bash
git clone https://github.com/semudu/tefas-client.git
cd tefas-client
uv sync --extra dev
```

## Running Checks

Before opening a pull request, make sure all checks pass:

```bash
# Lint & format
uv run ruff check src tests examples
uv run ruff format --check src tests examples

# Strict type checking
uv run mypy src

# Unit tests (fully mocked — no live TEFAS requests)
uv run pytest -v
```

## Guidelines

- **Python 3.10+** with full type annotations (`mypy --strict` must pass).
- **No live network calls in unit tests** — use `pytest-httpx` fixtures under `tests/fixtures/`.
- **Backward compatibility** — avoid breaking existing public signatures or Pydantic model fields without discussion.
- **Documentation** — if you add or change public APIs, update `README.md`, `README.tr.md`, and `LLM_USAGE.md`.
