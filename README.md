# vcss - `repo.json` Repository Syndication (RFC-0001)

*Interim working name: `vcss` (VCS/SCM RSS).*

A lightweight, pull-based repository metadata and discovery syndication format modeled after RSS 2.0, designed to be **SCM-agnostic** (supporting Fossil, Git, Jujutsu, Mercurial, Pijul, or any custom VCS) without requiring cross-forge state synchronization or heavy runtime daemons.

## Directory Layout

- `spec/RFC-0001-repo-json.md` - RFC-style specification for `repo.json`.
- `schema/repo-scm-agnostic.schema.json` - Draft 2020-12 JSON Schema allowing open lowercase `vcs` and transport protocol identifiers.
- `schema/repo-v1.schema.json` - Earlier Draft 2020-12 JSON Schema variant.
- `src/reposync.py` - Combined CLI (`generate`, `validate`, `feed` subcommands).
- `src/gen_repo_json.py` - Standalone repository descriptor generator.
- `src/validate_repo_json.py` - Standalone schema validator CLI.
- `src/feed_repo_json.py` - Standalone remote `repo.json` fetcher/validator emitting Markdown, JSON catalog, or Atom 1.0 feeds.
- `scripts/on-fossil-event.sh` - Example shell hook for generating and validating `repo.json` on Fossil check-ins/tags.
- `tests/test_gen_repo_json.py` - `unittest` suite covering VCS detection, CLI overrides, error handling, and JSON output.
- `tests/test_reposync_and_validators.py` - `unittest` suite covering JSON schemas, `validate_repo_json.py`, `feed_repo_json.py`, and `reposync.py`.

## Quick Start

Install dependencies (or use `uv run`, which installs `jsonschema` from `pyproject.toml` automatically):

```bash
uv run python src/reposync.py generate /path/to/repo \
  --authority-url https://code.example.org/my-repo \
  --clone-url https://code.example.org/my-repo \
  -o .well-known/repo.json

uv run python src/reposync.py validate .well-known/repo.json
uv run python src/reposync.py feed --format markdown https://code.example.org/my-repo/.well-known/repo.json
uv run python -m unittest discover -s tests -v
```
