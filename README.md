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

This repository holds the initial working draft of RFC-0001, the RFC-0002 ATProto projection draft and Lexicons, Draft 2020-12 JSON Schemas, a reference Python CLI (`reposync.py`) and standalone tools, an example Fossil hook, a live GitHub Pages demo, and a test suite.

**Live demo:** <https://maphew.github.io/vcss/> (GitHub-like multi-VCS discovery directory built over static `repo.json` descriptors, plus `/.well-known/repo.json`, `feed.xml`, `catalog.json`, and an ATProto dry-run payload).

## Quick Start

Install dependencies (or use `uv run`, which installs `jsonschema` from `pyproject.toml` automatically):

```bash
uv run python src/reposync.py generate /path/to/repo \
  --authority-url https://code.example.org/my-repo \
  --clone-url https://code.example.org/my-repo \
  --also-known-as https://mastodon.social/@example \
  -o .well-known/repo.json

uv run python src/reposync.py validate .well-known/repo.json

# Fetch and strictly validate the live GitHub Pages demo over HTTPS
uv run python src/reposync.py feed --strict --format atom \
  https://maphew.github.io/vcss/.well-known/repo.json \
  https://maphew.github.io/vcss/demo/fossil-demo/repo.json \
  https://maphew.github.io/vcss/demo/jj-demo/repo.json

# Preview ATProto Lexicon records without contacting a PDS
uv run python src/reposync.py publish atproto .well-known/repo.json \
  --feed-url https://code.example.org/my-repo/.well-known/repo.json \
  --post-bsky --dry-run

uv run python -m unittest discover -s tests -v
```

## Directory Layout

- `spec/RFC-0001-repo-json.md` - RFC-style specification for `repo.json`.
- `spec/RFC-0002-atproto.md` - Experimental ATProto syndication and bidirectional DID ownership binding draft.
- `schema/repo-scm-agnostic.schema.json` - Draft 2020-12 JSON Schema allowing open lowercase `vcs`, transport protocols, and `also_known_as` URIs.
- `schema/repo-v1.schema.json` - Earlier Draft 2020-12 JSON Schema variant.
- `lexicons/io/github/maphew/vcss/` - Interim ATProto Lexicon v1 definitions (`repo.json`, `release.json`).
- `src/reposync.py` - Combined CLI (`generate`, `validate`, `feed`, `publish atproto` subcommands).
- `src/gen_repo_json.py` - Standalone repository descriptor generator.
- `src/validate_repo_json.py` - Standalone schema validator CLI.
- `src/feed_repo_json.py` - Standalone remote `repo.json` fetcher/validator emitting Markdown, JSON catalog, or Atom 1.0 feeds.
- `scripts/on-fossil-event.sh` - Example shell hook for generating and validating `repo.json` on Fossil check-ins/tags.
- `scripts/build_demo_site.py` - Builds the static GitHub Pages discovery demo site (`_site/`) from `site/` assets and validated `repo.json` descriptors.
- `site/` - Static CSS, JS, and seed data for the interactive discovery directory (`style.css`, `app.js`, `seed_repos.json`).
- `.github/workflows/pages.yml` - Runs tests, builds the demo site, and deploys to GitHub Pages.
- `tests/test_gen_repo_json.py` - `unittest` suite covering VCS detection, CLI overrides, error handling, and JSON output.
- `tests/test_reposync_and_validators.py` - `unittest` suite covering JSON schemas, ATProto Lexicons/publishing, demo site generation, `validate_repo_json.py`, `feed_repo_json.py`, and `reposync.py`.
