# vcss - RSS for Code Repositories (RFC-0001)

*Interim working name: `vcss` (VCS/SCM RSS).*

**Self-hosted code repositories pay an obscurity tax.** If your project lives on Fossil, a bare Git server, Jujutsu, or Mercurial instead of a centralized forge, humans, aggregators, and tools have no standard way to find it, track its releases, or tell which mirror is the real upstream.

`vcss` solves repository discovery and syndication with a single static file: `repo.json`, served over HTTPS (at `/.well-known/repo.json` or Fossil's `/uv/repo.json`). Like RSS 2.0 did for independent websites, it lets any repository announce where it lives, how to clone it, where its mirrors are, and what it just released - without migrating to a platform or running a federation server.

## Why this approach is worth your attention

Most attempts to decentralize code hosting (such as ForgeFed or ActivityPub-based forges) try to federate *everything*: issues, pull requests, user identities, and write permissions. That demands complex server daemons, live cross-forge state sync, and adoption by every host involved.

`vcss` draws a hard line at **announcement and discovery**:

- **Your repository stays sovereign.** All writes, tickets, and authority stay at `authority_url`. Directories, indexers, and feed readers are unprivileged pull clients.
- **No server daemon required.** Generate `repo.json` on commit or tag, serve it as a static file (or Fossil unversioned file), and any reader can subscribe.
- **SCM-agnostic from day one.** Works for Fossil, Git, Jujutsu, Mercurial, Pijul, or custom VCSs. Explicitly distinguishes `exact` mirrors from `export` mirrors (for example, a Fossil authority mirroring read-only to GitHub), so contributors know where upstream actually lives.
- **Works with tools people already use.** The included aggregator validates remote `repo.json` descriptors (enforcing HTTPS, host matching, and a 1 MiB limit) and emits a Markdown directory, a JSON catalog, or a standard Atom 1.0 feed for any feed reader.

This repository holds the initial working draft of RFC-0001, Draft 2020-12 JSON Schemas, a reference Python CLI (`reposync.py`) and standalone tools, an example Fossil hook, and a test suite.

## Quick Start

Install dependencies (or use `uv run`, which installs `jsonschema` from `pyproject.toml` automatically):

```bash
uv run python src/reposync.py generate /path/to/repo \
  --authority-url https://code.example.org/my-repo \
  --clone-url https://code.example.org/my-repo \
  -o .well-known/repo.json

uv run python src/reposync.py validate .well-known/repo.json
uv run python src/reposync.py feed --format atom https://code.example.org/my-repo/.well-known/repo.json
uv run python -m unittest discover -s tests -v
```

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
