#!/usr/bin/env python3
"""Build the static GitHub Pages discovery demo site for vcss."""

from __future__ import annotations

import argparse
import html
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
SITE_ASSETS_DIR = ROOT_DIR / "site"
SEED_REPOS_PATH = SITE_ASSETS_DIR / "seed_repos.json"
sys.path.insert(0, str(ROOT_DIR / "src"))

import reposync

DEFAULT_BASE_URL = "https://maphew.github.io/vcss"


def _git_head_info(repo_dir: Path) -> tuple[str | None, str | None]:
    def _run(cmd: list[str]) -> str | None:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return proc.stdout.strip() or None if proc.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    sha = _run(["git", "rev-parse", "HEAD"])
    date = _run(["git", "log", "-1", "--format=%cI"])
    return sha, date


def _demo_vcs_descriptors(base: str) -> list[tuple[str, dict[str, Any]]]:
    """Same-origin multi-VCS sample descriptors (kept for --strict CLI verification)."""
    return [
        (
            "demo/fossil-demo/repo.json",
            {
                "version": "1.0",
                "name": "fossil-demo",
                "display_name": "Fossil Authority Demo",
                "description": (
                    "Sovereign Fossil repository exporting a read-only Git mirror so "
                    "contributors can discover it without confusing the mirror for upstream."
                ),
                "vcs": "fossil",
                "authority_url": f"{base}/demo/fossil-demo",
                "clone_urls": [
                    {"protocol": "https", "url": f"{base}/demo/fossil-demo"},
                    {"protocol": "fossil", "url": "fossil://code.example.org/fossil-demo"},
                ],
                "tags": ["fossil", "sqlite", "self-hosted", "syndication"],
                "license": "MIT",
                "maintainer": {
                    "name": "Demo Maintainer",
                    "email": "maintainer@code.example.org",
                    "did": "did:plc:demoexamplefossil1234",
                },
                "mirrors": [
                    {
                        "type": "export",
                        "url": "https://github.com/maphew/vcss.git",
                    }
                ],
                "latest_release": {
                    "tag": "v0.2.0",
                    "artifact": "ec526b372040325fde541105a58d1ff6851954e332ffc09d50ba6a662b3e41ac",
                    "date": "2026-12-04T12:00:00Z",
                },
                "also_known_as": [
                    "at://did:plc:demoexamplefossil1234/io.github.maphew.vcss.repo/fossil-demo",
                ],
            },
        ),
        (
            "demo/jj-demo/repo.json",
            {
                "version": "1.0",
                "name": "jj-demo",
                "display_name": "Jujutsu Patch Demo",
                "description": (
                    "Patch-oriented Jujutsu revset helpers and release tagger for "
                    "colocated Git and standalone Jujutsu repositories."
                ),
                "vcs": "jj",
                "authority_url": f"{base}/demo/jj-demo",
                "clone_urls": [
                    {"protocol": "https", "url": f"{base}/demo/jj-demo.git"},
                    {"protocol": "ssh", "url": "ssh://git@jj.example.net/jj-demo.git"},
                ],
                "tags": ["jj", "vcs", "cli", "rust"],
                "license": "Apache-2.0",
                "maintainer": {
                    "name": "Demo Maintainer",
                },
                "latest_release": {
                    "tag": "v0.1.0",
                    "artifact": "9f81c2b4a6e7d3f1082459b7c1e3a4d8",
                    "date": "2026-12-04T18:00:00Z",
                },
            },
        ),
    ]


def _load_seeded_github_descriptors() -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Load Matt's >1-star GitHub repos from site/seed_repos.json as RFC-0001 descriptors."""
    raw_items = json.loads(SEED_REPOS_PATH.read_text(encoding="utf-8"))
    results: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for item in raw_items:
        slug = item["slug"]
        gh_repo = item["github_repo"]
        authority_url = f"https://github.com/{gh_repo}"
        doc: dict[str, Any] = {
            "version": "1.0",
            "name": slug,
            "display_name": item["display_name"],
            "description": item["description"],
            "vcs": item.get("vcs", "git"),
            "authority_url": authority_url,
            "clone_urls": [
                {"protocol": "https", "url": f"{authority_url}.git"},
                {"protocol": "ssh", "url": f"git@github.com:{gh_repo}.git"},
            ],
            "tags": item.get("tags", []),
            "maintainer": {"name": "Matt Wilkie"},
        }
        if item.get("license"):
            doc["license"] = item["license"]
        if item.get("latest_release"):
            doc["latest_release"] = item["latest_release"]
        if item.get("homepage_url"):
            doc["also_known_as"] = [item["homepage_url"]]

        extra = {
            "source_kind": "github-seed",
            "stars": item.get("stars", 0),
            "language": item.get("language", ""),
            "is_fork": bool(item.get("is_fork", False)),
            "is_archived": bool(item.get("is_archived", False)),
            "pushed_at": item.get("pushed_at", ""),
        }
        results.append((f"seeds/{slug}/repo.json", doc, extra))
    return results


def _render_demo_repo_landing(doc: dict[str, Any]) -> str:
    """Render a minimal sovereign-authority landing page with RFC-0001 <link> discovery."""
    title = html.escape(doc.get("display_name") or doc["name"])
    name = html.escape(doc["name"])
    vcs = html.escape(doc["vcs"])
    desc = html.escape(doc.get("description") or "")
    rel = doc.get("latest_release") or {}
    rel_tag = html.escape(rel.get("tag", "-"))
    clones_li = "".join(
        f"<li><code>{html.escape(c['protocol'])}</code>: <code>{html.escape(c['url'])}</code></li>"
        for c in doc.get("clone_urls", [])
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} - Sovereign Authority Demo</title>
  <link rel="repository" type="application/json" href="repo.json">
  <link rel="stylesheet" href="../../assets/style.css">
</head>
<body>
  <main class="page-shell" style="max-width:760px;">
    <p><a href="../../#repo/{name}">&larr; Back to vcss Discovery Directory</a></p>
    <div class="panel-card">
      <div class="repo-origin" style="margin-bottom:6px;">
        <span class="badge badge-live">Canonical Authority (Demo)</span>
        <span class="badge"><code>{vcs}</code></span>
        <span class="badge">Latest: <code>{rel_tag}</code></span>
      </div>
      <h1 style="margin:6px 0 8px;font-size:24px;">{title} <code style="font-size:14px;color:var(--fg-muted);">{name}</code></h1>
      <p class="repo-desc" style="margin-bottom:16px;">{desc}</p>
      <p style="font-size:13px;color:var(--fg-muted);">
        This static page simulates an independent repository host advertising its descriptor via
        <code>&lt;link rel="repository" type="application/json" href="repo.json"&gt;</code>.
      </p>
      <h3>Clone Endpoints</h3>
      <ul>{clones_li}</ul>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;">
        <a class="btn btn-accent" href="repo.json">View raw repo.json</a>
        <a class="btn" href="../../#repo/{name}">Open in Discovery UI</a>
      </div>
    </div>
  </main>
</body>
</html>
"""


def build_site(out_dir: Path, base_url: str = DEFAULT_BASE_URL) -> dict[str, Any]:
    base = base_url.rstrip("/")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Prevent GitHub Pages Jekyll from hiding .well-known/
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    head_sha, head_date = _git_head_info(ROOT_DIR)

    # 1. Dogfood: generate vcss's own repo.json at /.well-known/repo.json
    self_json_path = out_dir / ".well-known" / "repo.json"
    gen_argv = [
        "generate",
        str(ROOT_DIR),
        "--vcs",
        "git",
        "--name",
        "vcss",
        "--display-name",
        "vcss",
        "--description",
        "Lightweight, SCM-agnostic repo.json repository syndication format, validator, and discovery CLI (RFC-0001).",
        "--authority-url",
        base,
        "--clone-url",
        "https://github.com/maphew/vcss.git",
        "--mirror",
        "exact:https://github.com/maphew/vcss.git",
        "--tag",
        "rfc-0001,syndication,git,fossil,atproto,python",
        "--license",
        "MIT",
        "--maintainer-name",
        "Matt Wilkie",
        "--also-known-as",
        "https://github.com/maphew/vcss",
        "--release-tag",
        "v0.1.0-draft",
        "--release-date",
        head_date or now_iso,
        "-o",
        str(self_json_path),
    ]
    if head_sha:
        gen_argv.extend(["--release-artifact", head_sha])

    if reposync.main(gen_argv) != 0:
        raise RuntimeError("Failed generating .well-known/repo.json")

    self_doc = json.loads(self_json_path.read_text(encoding="utf-8"))
    all_json_paths = [self_json_path]
    strict_descriptors = [f"{base}/.well-known/repo.json"]
    feed_entries: list[dict[str, Any]] = [
        {
            "source_url": f"{base}/.well-known/repo.json",
            "doc": self_doc,
            "extra": {
                "source_kind": "live",
                "language": "Python",
                "pushed_at": head_date or now_iso,
            },
        }
    ]

    # 2. Seed with maphew's public GitHub repositories with > 1 star
    for rel_path, doc, extra in _load_seeded_github_descriptors():
        dest = out_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        all_json_paths.append(dest)
        feed_entries.append({"source_url": f"{base}/{rel_path}", "doc": doc, "extra": extra})

    # 3. Same-origin Fossil and Jujutsu demo descriptors (for --strict CLI verification)
    for rel_path, doc in _demo_vcs_descriptors(base):
        dest = out_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (dest.parent / "index.html").write_text(_render_demo_repo_landing(doc), encoding="utf-8")
        all_json_paths.append(dest)
        url = f"{base}/{rel_path}"
        strict_descriptors.append(url)
        feed_entries.append(
            {
                "source_url": url,
                "doc": doc,
                "extra": {"source_kind": "demo"},
            }
        )

    # 4. Validate every generated descriptor with reposync validate
    if reposync.main(["validate", "--quiet", *[str(p) for p in all_json_paths]]) != 0:
        raise RuntimeError("One or more generated repo.json files failed schema validation")

    # 5. Generate directory.md, catalog.json, and feed.xml using reposync helpers
    directory_md = reposync.render_markdown_directory(feed_entries)
    (out_dir / "directory.md").write_text(directory_md, encoding="utf-8")

    atom_xml = reposync.render_atom_feed(feed_entries, title_text="vcss Live Demo Feed")
    (out_dir / "feed.xml").write_text(atom_xml, encoding="utf-8")

    catalog = []
    for e in feed_entries:
        doc = e["doc"]
        extra = e.get("extra", {})
        item: dict[str, Any] = {
            "name": doc["name"],
            "display_name": doc.get("display_name", doc["name"]),
            "description": doc.get("description", ""),
            "vcs": doc["vcs"],
            "authority_url": doc["authority_url"],
            "clone_urls": doc["clone_urls"],
            "mirrors": doc.get("mirrors", []),
            "latest_release": doc.get("latest_release"),
            "tags": doc.get("tags", []),
            "license": doc.get("license", ""),
            "maintainer": doc.get("maintainer"),
            "also_known_as": doc.get("also_known_as", []),
            "feed_url": e["source_url"],
        }
        item.update(extra)
        catalog.append(item)

    catalog_doc = {"repositories": catalog}
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog_doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # 6. Generate ATProto dry-run payload from .well-known/repo.json
    atproto_dry_run_path = out_dir / "atproto-dry-run.json"
    if (
        reposync.main(
            [
                "publish",
                "atproto",
                str(self_json_path),
                "--feed-url",
                f"{base}/.well-known/repo.json",
                "--did",
                "did:plc:examplemaintainer",
                "--post-bsky",
                "--dry-run",
                "-o",
                str(atproto_dry_run_path),
            ]
        )
        != 0
    ):
        raise RuntimeError("Failed generating ATProto dry-run payload")

    # 7. Copy schemas, ATProto Lexicons, and frontend assets
    shutil.copytree(ROOT_DIR / "schema", out_dir / "schema")
    shutil.copytree(ROOT_DIR / "lexicons", out_dir / "lexicons")
    assets_out = out_dir / "assets"
    assets_out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SITE_ASSETS_DIR / "style.css", assets_out / "style.css")
    shutil.copy2(SITE_ASSETS_DIR / "app.js", assets_out / "app.js")

    # 8. Render GitHub-like discovery experience in index.html
    embedded_catalog_json = json.dumps(catalog_doc, ensure_ascii=False).replace("</", "<\\/")
    cli_sample_urls = " \\\n  ".join(strict_descriptors)
    inspector_buttons_html = "".join(
        [
            '<button type="button" class="btn btn-sm" data-inspect-url=".well-known/repo.json">.well-known/repo.json</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="seeds/mdo/repo.json">seeds/mdo/repo.json</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="seeds/uvs/repo.json">seeds/uvs/repo.json</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="demo/fossil-demo/repo.json">fossil-demo/repo.json</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="demo/jj-demo/repo.json">jj-demo/repo.json</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="catalog.json">catalog.json</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="feed.xml">feed.xml</button>',
            '<button type="button" class="btn btn-sm" data-inspect-url="atproto-dry-run.json">atproto-dry-run.json</button>',
        ]
    )

    index_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>vcss Explore - Decentralized Software Discovery</title>
  <link rel="repository" type="application/json" href=".well-known/repo.json">
  <link rel="alternate" type="application/atom+xml" href="feed.xml" title="vcss Live Demo Feed">
  <link rel="stylesheet" href="assets/style.css">
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="topbar-row">
        <a class="brand" href="#explore">
          <span class="brand-mark">vc</span>
          <span>vcss <span class="brand-sub">Explore</span></span>
        </a>

        <div class="search-wrap">
          <span class="search-icon" aria-hidden="true">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="currentColor">
              <path d="M10.68 11.74a6 6 0 0 1-7.922-8.982 6 6 0 0 1 8.982 7.922l3.04 3.04a.749.749 0 0 1-.326 1.275.749.749 0 0 1-.734-.215ZM11.5 7a4.499 4.499 0 1 0-8.997 0A4.499 4.499 0 0 0 11.5 7Z"></path>
            </svg>
          </span>
          <input
            id="search-input"
            class="search-input"
            type="search"
            placeholder="Search projects, topics, VCS, maintainers, or mirrors..."
            aria-label="Search syndicated repositories"
          >
          <span class="search-kbd" aria-hidden="true">/</span>
        </div>

        <div class="topbar-actions">
          <button type="button" class="btn btn-primary" id="open-add-modal">+ Add repo.json</button>
          <a class="btn" href="feed.xml" title="Subscribe via Atom 1.0">Atom Feed</a>
          <div class="theme-switcher" role="radiogroup" aria-label="Theme">
            <button type="button" class="theme-opt" role="radio" aria-checked="false" data-theme-value="light" title="Light theme">
              <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
                <path d="M8 12a4 4 0 1 1 0-8 4 4 0 0 1 0 8Zm0-1.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Zm5.657-8.157a.75.75 0 0 1 0 1.061l-1.061 1.06a.749.749 0 0 1-1.275-.326.749.749 0 0 1 .215-.734l1.06-1.06a.75.75 0 0 1 1.06 0Zm-9.193 9.193a.75.75 0 0 1 0 1.06l-1.06 1.061a.75.75 0 1 1-1.061-1.06l1.06-1.061a.75.75 0 0 1 1.061 0ZM8 0a.75.75 0 0 1 .75.75v1.5a.75.75 0 0 1-1.5 0V.75A.75.75 0 0 1 8 0ZM3 8a.75.75 0 0 1-.75.75H.75a.75.75 0 0 1 0-1.5h1.5A.75.75 0 0 1 3 8Zm13 0a.75.75 0 0 1-.75.75h-1.5a.75.75 0 0 1 0-1.5h1.5A.75.75 0 0 1 16 8Zm-8 5a.75.75 0 0 1 .75.75v1.5a.75.75 0 0 1-1.5 0v-1.5A.75.75 0 0 1 8 13Zm3.536-1.464a.75.75 0 0 1 1.06 0l1.061 1.06a.75.75 0 0 1-1.06 1.061l-1.061-1.06a.75.75 0 0 1 0-1.061ZM2.343 2.343a.75.75 0 0 1 1.061 0l1.06 1.061a.751.751 0 0 1-.018 1.042.751.751 0 0 1-1.042.018l-1.06-1.06a.75.75 0 0 1 0-1.06Z"></path>
              </svg>
              <span>Light</span>
            </button>
            <button type="button" class="theme-opt" role="radio" aria-checked="false" data-theme-value="dark" title="Dark theme">
              <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
                <path d="M9.598 1.591a.749.749 0 0 1 .785-.175 7.001 7.001 0 1 1-8.967 8.967.75.75 0 0 1 .961-.96 5.5 5.5 0 0 0 7.046-7.046.75.75 0 0 1 .175-.786Zm1.616 1.945a7 7 0 0 1-7.678 7.678 5.499 5.499 0 1 0 7.678-7.678Z"></path>
              </svg>
              <span>Dark</span>
            </button>
            <button type="button" class="theme-opt active" role="radio" aria-checked="true" data-theme-value="system" title="Match system theme">
              <svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
                <path d="M1.75 2h12.5c.966 0 1.75.784 1.75 1.75v7.5A1.75 1.75 0 0 1 14.25 13H9.75v1.5h2a.75.75 0 0 1 0 1.5h-7.5a.75.75 0 0 1 0-1.5h2V13H1.75A1.75 1.75 0 0 1 0 11.25v-7.5C0 2.784.784 2 1.75 2ZM1.5 3.75v7.5c0 .138.112.25.25.25h12.5a.25.25 0 0 0 .25-.25v-7.5a.25.25 0 0 0-.25-.25H1.75a.25.25 0 0 0-.25.25Z"></path>
              </svg>
              <span>System</span>
            </button>
          </div>
        </div>
      </div>

      <nav class="nav-tabs" role="tablist" aria-label="Directory views">
        <button type="button" class="nav-tab active" role="tab" aria-selected="true" data-tab="explore">
          Explore <span class="counter" id="tab-count-explore">0</span>
        </button>
        <button type="button" class="nav-tab" role="tab" aria-selected="false" data-tab="releases">
          Releases <span class="counter" id="tab-count-releases">0</span>
        </button>
        <button type="button" class="nav-tab" role="tab" aria-selected="false" data-tab="protocol">
          Protocol &amp; Feeds
        </button>
      </nav>
    </div>
  </header>

  <main class="page-shell">
    <!-- EXPLORE VIEW -->
    <section id="view-explore" class="view-panel active">
      <div class="hero-strip">
        <div class="hero-copy">
          <h1>Discover independent software across the net</h1>
          <p>
            A GitHub-like directory driven by static <code>repo.json</code> descriptors across Git, Fossil, and Jujutsu.
            Seeded with <code>vcss</code>, Matt Wilkie's repositories with more than 1 star, and multi-VCS demo authorities.
          </p>
        </div>
        <div class="hero-stats" aria-label="Directory statistics">
          <div class="stat-item">
            <span class="stat-value" id="stat-projects">0</span>
            <span class="stat-label">Projects</span>
          </div>
          <div class="stat-item">
            <span class="stat-value" id="stat-vcs">0</span>
            <span class="stat-label">VCSs</span>
          </div>
          <div class="stat-item">
            <span class="stat-value" id="stat-releases">0</span>
            <span class="stat-label">Releases</span>
          </div>
          <div class="stat-item">
            <span class="stat-value" id="stat-mirrors">0</span>
            <span class="stat-label">Mirrors</span>
          </div>
        </div>
      </div>

      <div class="explore-grid">
        <aside class="sidebar" aria-label="Filter repositories">
          <div class="filter-card">
            <h2 class="filter-title">Version Control</h2>
            <div class="facet-list" id="vcs-facets"></div>
          </div>

          <div class="filter-card">
            <h2 class="filter-title">Popular Topics</h2>
            <div class="topic-cloud" id="topic-facets"></div>
          </div>

          <div class="filter-card">
            <h2 class="filter-title">Mirrors &amp; Identity</h2>
            <div class="facet-list" id="trait-facets"></div>
          </div>

          <div class="filter-card">
            <h2 class="filter-title">License</h2>
            <div class="facet-list" id="license-facets"></div>
          </div>
        </aside>

        <div>
          <div class="results-toolbar">
            <div class="results-summary" id="results-summary">Loading repositories...</div>
            <div class="toolbar-controls">
              <label for="sort-select" style="font-size:12px;color:var(--fg-muted);">Sort:</label>
              <select id="sort-select" class="select-control">
                <option value="recent">Recently active</option>
                <option value="stars">Most stars</option>
                <option value="name">Name (A-Z)</option>
                <option value="mirrors">Most mirrors</option>
                <option value="vcs">Version control</option>
              </select>
              <div class="segmented" role="group" aria-label="Layout mode">
                <button type="button" class="active" data-view-mode="list">List</button>
                <button type="button" data-view-mode="grid">Cards</button>
              </div>
            </div>
          </div>

          <div class="active-filters" id="active-filters"></div>
          <div class="repo-list" id="repo-list"></div>
        </div>
      </div>
    </section>

    <!-- RELEASES VIEW -->
    <section id="view-releases" class="view-panel">
      <div class="releases-header">
        <div>
          <h2>Latest Releases Across Syndicated Repositories</h2>
          <p class="repo-desc">
            Chronological release stream generated from each repository's <code>latest_release</code> block.
          </p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <a class="btn btn-primary" href="feed.xml">Subscribe via Atom 1.0</a>
          <a class="btn" href="directory.md">Markdown Directory</a>
        </div>
      </div>
      <div class="releases-list" id="releases-list"></div>
    </section>

    <!-- PROTOCOL & FEEDS VIEW -->
    <section id="view-protocol" class="view-panel">
      <div class="hero-strip" style="margin-bottom:18px;">
        <div class="hero-copy">
          <h1>Under the Hood: RFC-0001 &amp; RFC-0002 Protocol Artifacts</h1>
          <p>
            Every project card in the Explore tab is rendered directly from static, schema-validated
            <code>repo.json</code> descriptors published alongside this site.
          </p>
        </div>
        <div>
          <a class="btn" href="https://github.com/maphew/vcss" target="_blank" rel="noopener">Source on GitHub &nearr;</a>
        </div>
      </div>

      <div class="protocol-grid">
        <div class="panel-card">
          <h3>Published Endpoints</h3>
          <ul class="endpoint-list">
            <li><span>Primary descriptor</span><a href=".well-known/repo.json"><code>/.well-known/repo.json</code></a></li>
            <li><span>Aggregated JSON catalog</span><a href="catalog.json"><code>catalog.json</code></a></li>
            <li><span>Aggregated Atom 1.0 feed</span><a href="feed.xml"><code>feed.xml</code></a></li>
            <li><span>Markdown directory</span><a href="directory.md"><code>directory.md</code></a></li>
            <li><span>ATProto dry-run payload</span><a href="atproto-dry-run.json"><code>atproto-dry-run.json</code></a></li>
            <li><span>JSON Schema (Draft 2020-12)</span><a href="schema/repo-scm-agnostic.schema.json"><code>repo-scm-agnostic.schema.json</code></a></li>
            <li><span>ATProto Lexicon (repo)</span><a href="lexicons/io/github/maphew/vcss/repo.json"><code>io.github.maphew.vcss.repo</code></a></li>
            <li><span>ATProto Lexicon (release)</span><a href="lexicons/io/github/maphew/vcss/release.json"><code>io.github.maphew.vcss.release</code></a></li>
          </ul>
        </div>

        <div class="panel-card">
          <h3>Try It From Your Terminal</h3>
          <p class="repo-desc" style="margin-bottom:10px;">
            Fetch and strictly validate live same-origin HTTPS descriptors using <code>reposync.py</code>:
          </p>
          <pre class="code-block"><code>uv run python src/reposync.py feed --strict --format markdown \\
  {html.escape(cli_sample_urls)}

uv run python src/reposync.py feed --strict --format atom \\
  {html.escape(cli_sample_urls)}</code></pre>
        </div>
      </div>

      <div class="panel-card">
        <h3>Live Endpoint Inspector</h3>
        <p class="repo-desc" style="margin-bottom:10px;">
          Click any endpoint to fetch and inspect the raw payload served from GitHub Pages.
        </p>
        <div class="inspector-pills">
          {inspector_buttons_html}
        </div>
        <pre class="code-block"><code id="inspector-output">Select an endpoint above to inspect it.</code></pre>
      </div>
    </section>

    <footer class="site-footer">
      <span>
        Seeded with <code>vcss</code> (live from <code>/.well-known/repo.json</code>),
        <code>maphew</code> public GitHub repos with &gt;1 star, and Fossil/Jujutsu demo descriptors.
      </span>
      <span>Built {html.escape(now_iso)} &middot; <a href="https://github.com/maphew/vcss">github.com/maphew/vcss</a></span>
    </footer>
  </main>

  <!-- PROJECT DETAIL MODAL -->
  <div id="repo-modal" class="modal-backdrop" role="dialog" aria-modal="true" aria-hidden="true" aria-labelledby="modal-repo-title">
    <div class="modal-dialog">
      <div class="modal-header">
        <div>
          <h2 id="modal-repo-title" style="margin:0 0 4px;font-size:20px;"></h2>
          <div id="modal-repo-sub" style="font-size:13px;color:var(--fg-muted);display:flex;align-items:center;gap:6px;flex-wrap:wrap;"></div>
        </div>
        <button type="button" class="btn btn-sm" id="close-repo-modal" aria-label="Close project details">Close</button>
      </div>
      <div class="modal-body" id="modal-repo-body"></div>
    </div>
  </div>

  <!-- ADD REPO.JSON MODAL -->
  <div id="add-modal" class="modal-backdrop" role="dialog" aria-modal="true" aria-hidden="true" aria-labelledby="add-modal-title">
    <div class="modal-dialog" style="max-width:600px;">
      <div class="modal-header">
        <div>
          <h2 id="add-modal-title" style="margin:0 0 2px;font-size:18px;">Add a repo.json to Your Directory</h2>
          <div style="font-size:12.5px;color:var(--fg-muted);">
            Test any live HTTPS <code>repo.json</code> URL or paste a draft descriptor to preview it locally.
          </div>
        </div>
        <button type="button" class="btn btn-sm" id="close-add-modal">Close</button>
      </div>
      <div class="modal-body">
        <div class="form-tabs">
          <button type="button" class="btn btn-sm btn-accent" data-add-mode="url">Fetch HTTPS URL</button>
          <button type="button" class="btn btn-sm" data-add-mode="json">Paste JSON</button>
        </div>

        <form id="add-form-url">
          <label class="field-label" for="add-url-input">Descriptor URL (HTTPS)</label>
          <input
            id="add-url-input"
            class="text-input"
            type="url"
            placeholder="https://example.org/.well-known/repo.json"
            required
          >
          <p class="repo-desc" style="font-size:12px;margin:8px 0 12px;">
            Stored locally in your browser (<code>localStorage</code>). Remote hosts must allow browser CORS for direct fetches.
          </p>
          <button type="submit" class="btn btn-primary">Fetch &amp; Add to Directory</button>
        </form>

        <form id="add-form-json" style="display:none;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
            <label class="field-label" for="add-json-input" style="margin:0;">Raw repo.json Document</label>
            <button type="button" class="btn btn-sm" id="fill-sample-json">Load Sample</button>
          </div>
          <textarea id="add-json-input" class="text-area" placeholder='{{"version": "1.0", "name": "my-project", ...}}' required></textarea>
          <div style="margin-top:12px;">
            <button type="submit" class="btn btn-primary">Validate &amp; Preview in Directory</button>
          </div>
        </form>

        <div id="add-status" class="form-status" role="status"></div>
      </div>
    </div>
  </div>

  <div id="toast" class="toast" role="status" aria-live="polite"></div>

  <script id="initial-catalog" type="application/json">{embedded_catalog_json}</script>
  <script src="assets/app.js"></script>
</body>
</html>
"""
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "base_url": base,
        "descriptors": [e["source_url"] for e in feed_entries],
        "strict_descriptors": strict_descriptors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the vcss GitHub Pages discovery demo site.")
    parser.add_argument(
        "-o",
        "--output",
        default=str(ROOT_DIR / "_site"),
        help="Output directory (default: _site).",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"Base HTTPS URL where the site will be hosted (default: {DEFAULT_BASE_URL}).",
    )
    args = parser.parse_args(argv)
    summary = build_site(Path(args.output), base_url=args.base_url)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
