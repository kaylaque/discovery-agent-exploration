# discoveryAgent

Research workspace for DiscoveryAgent investigations.

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
```

## Usage

```sh
uv run python -c "import discovery_agent; print(discovery_agent.__version__)"
```

## Development

```sh
uv run pytest        # tests
uv run ruff check    # lint
uv run ruff format   # format
```

Layout: library code in `src/discovery_agent/`, tests in `tests/`.
