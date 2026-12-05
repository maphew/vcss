#!/usr/bin/env python3
"""Build the static GitHub Pages test/demo site for vcss."""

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
        "vcss (RFC-0001 Demo)",
        "--description",
        "Lightweight, SCM-agnostic repo.json repository syndication format and CLI.",
        "--authority-url",
        base,
        "--clone-url",
        "https://github.com/maphew/vcss.git",
        "--mirror",
        "exact:https://github.com/maphew/vcss.git",
        "--tag",
        "rfc-0001,syndication,git,fossil,atproto",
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

    # 2. Sample multi-VCS descriptors hosted on the same origin so --strict feed works live
    sample_specs: list[tuple[str, dict[str, Any]]] = [
        (
            "demo/fossil-demo/repo.json",
            {
                "version": "1.0",
                "name": "fossil-demo",
                "display_name": "Fossil Authority Demo",
                "description": "Example sovereign Fossil repository exporting a read-only Git mirror.",
                "vcs": "fossil",
                "authority_url": f"{base}/demo/fossil-demo",
                "clone_urls": [
                    {"protocol": "https", "url": f"{base}/demo/fossil-demo"},
                    {"protocol": "fossil", "url": "fossil://code.example.org/fossil-demo"},
                ],
                "tags": ["fossil", "sqlite", "self-hosted"],
                "license": "MIT",
                "maintainer": {
                    "name": "Demo Maintainer",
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
                "description": "Example SCM-agnostic Jujutsu repository descriptor.",
                "vcs": "jj",
                "authority_url": f"{base}/demo/jj-demo",
                "clone_urls": [
                    {"protocol": "https", "url": f"{base}/demo/jj-demo.git"},
                ],
                "tags": ["jj", "vcs", "demo"],
                "license": "Apache-2.0",
                "latest_release": {
                    "tag": "v0.1.0",
                    "date": "2026-12-04T18:00:00Z",
                },
            },
        ),
    ]

    all_json_paths = [self_json_path]
    feed_entries: list[dict[str, Any]] = [
        {
            "source_url": f"{base}/.well-known/repo.json",
            "doc": json.loads(self_json_path.read_text(encoding="utf-8")),
        }
    ]

    for rel_path, doc in sample_specs:
        dest = out_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        all_json_paths.append(dest)
        feed_entries.append({"source_url": f"{base}/{rel_path}", "doc": doc})

    # 3. Validate every generated descriptor with reposync validate
    if reposync.main(["validate", "--quiet", *[str(p) for p in all_json_paths]]) != 0:
        raise RuntimeError("One or more generated repo.json files failed schema validation")

    # 4. Generate directory.md, catalog.json, and feed.xml using reposync helpers
    directory_md = reposync.render_markdown_directory(feed_entries)
    (out_dir / "directory.md").write_text(directory_md, encoding="utf-8")

    atom_xml = reposync.render_atom_feed(feed_entries, title_text="vcss Live Demo Feed")
    (out_dir / "feed.xml").write_text(atom_xml, encoding="utf-8")

    catalog = [
        {
            "name": e["doc"]["name"],
            "display_name": e["doc"].get("display_name", e["doc"]["name"]),
            "vcs": e["doc"]["vcs"],
            "authority_url": e["doc"]["authority_url"],
            "clone_urls": e["doc"]["clone_urls"],
            "mirrors": e["doc"].get("mirrors", []),
            "latest_release": e["doc"].get("latest_release"),
            "tags": e["doc"].get("tags", []),
            "also_known_as": e["doc"].get("also_known_as", []),
            "feed_url": e["source_url"],
        }
        for e in feed_entries
    ]
    (out_dir / "catalog.json").write_text(
        json.dumps({"repositories": catalog}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # 5. Generate ATProto dry-run payload from .well-known/repo.json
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

    # 6. Copy schemas and ATProto Lexicons for public inspection
    shutil.copytree(ROOT_DIR / "schema", out_dir / "schema")
    shutil.copytree(ROOT_DIR / "lexicons", out_dir / "lexicons")

    # 7. Render index.html
    rows_html = []
    for item in feed_entries:
        doc = item["doc"]
        rel_href = item["source_url"].removeprefix(base + "/")
        title = html.escape(doc.get("display_name") or doc["name"])
        name = html.escape(doc["name"])
        vcs = html.escape(doc["vcs"])
        rel_tag = html.escape(doc.get("latest_release", {}).get("tag", "-"))
        tags = html.escape(", ".join(doc.get("tags", [])) or "-")
        rows_html.append(
            f"<tr>"
            f"<td><strong>{title}</strong> <code>{name}</code></td>"
            f"<td><code>{vcs}</code></td>"
            f"<td><code>{rel_tag}</code></td>"
            f"<td>{tags}</td>"
            f'<td><a href="{html.escape(rel_href)}">{html.escape(rel_href)}</a></td>'
            f"</tr>"
        )

    feed_urls_cli = " \\\n  ".join(e["source_url"] for e in feed_entries)
    index_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>vcss - Live repo.json &amp; ATProto Syndication Demo</title>
  <link rel="repository" type="application/json" href=".well-known/repo.json">
  <link rel="alternate" type="application/atom+xml" href="feed.xml" title="vcss Live Demo Feed">
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #ffffff;
      --fg: #18181b;
      --muted: #52525b;
      --card: #f4f4f5;
      --border: #d4d4d8;
      --accent: #2563eb;
      --code-bg: #e4e4e7;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #09090b;
        --fg: #f4f4f5;
        --muted: #a1a1aa;
        --card: #18181b;
        --border: #27272a;
        --accent: #60a5fa;
        --code-bg: #27272a;
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      line-height: 1.55;
      background: var(--bg);
      color: var(--fg);
      max-width: 960px;
      margin: 0 auto;
      padding: 2rem 1.25rem 4rem;
    }}
    h1, h2, h3 {{ line-height: 1.25; }}
    a {{ color: var(--accent); }}
    p.lead {{ font-size: 1.1rem; color: var(--muted); }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
      margin: 1rem 0;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin: 0.75rem 0;
      font-size: 0.95rem;
    }}
    th, td {{
      text-align: left;
      padding: 0.55rem 0.65rem;
      border-bottom: 1px solid var(--border);
    }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      background: var(--code-bg);
      padding: 0.1rem 0.35rem;
      border-radius: 4px;
      font-size: 0.88em;
    }}
    pre {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 0.9rem 1rem;
      overflow-x: auto;
      font-size: 0.86rem;
    }}
    pre code {{ background: none; padding: 0; }}
    .pills {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin: 0.75rem 0; }}
    .btn {{
      cursor: pointer;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--fg);
      border-radius: 6px;
      padding: 0.35rem 0.7rem;
      font-size: 0.88rem;
    }}
    .btn:hover {{ border-color: var(--accent); }}
    .meta {{ color: var(--muted); font-size: 0.85rem; }}
  </style>
</head>
<body>
  <h1>vcss - Live <code>repo.json</code> Syndication Demo</h1>
  <p class="lead">
    Static, pull-based repository discovery (RFC-0001) with ATProto Lexicon projection (RFC-0002).
    No server daemon: every descriptor below is served as plain HTTPS JSON and validated in CI.
  </p>

  <div class="card">
    <strong>Published Endpoints</strong>
    <ul>
      <li>Primary descriptor: <a href=".well-known/repo.json"><code>/.well-known/repo.json</code></a></li>
      <li>Aggregated Atom 1.0 feed: <a href="feed.xml"><code>feed.xml</code></a></li>
      <li>Aggregated JSON catalog: <a href="catalog.json"><code>catalog.json</code></a></li>
      <li>Markdown directory: <a href="directory.md"><code>directory.md</code></a></li>
      <li>ATProto dry-run payload: <a href="atproto-dry-run.json"><code>atproto-dry-run.json</code></a></li>
      <li>JSON Schema: <a href="schema/repo-scm-agnostic.schema.json"><code>schema/repo-scm-agnostic.schema.json</code></a></li>
      <li>ATProto Lexicons:
        <a href="lexicons/io/github/maphew/vcss/repo.json"><code>io.github.maphew.vcss.repo</code></a>,
        <a href="lexicons/io/github/maphew/vcss/release.json"><code>io.github.maphew.vcss.release</code></a>
      </li>
      <li>Source repository: <a href="https://github.com/maphew/vcss">github.com/maphew/vcss</a></li>
    </ul>
  </div>

  <h2>Syndicated Demo Repositories</h2>
  <table>
    <thead>
      <tr>
        <th>Project</th>
        <th>VCS</th>
        <th>Latest Release</th>
        <th>Tags</th>
        <th>Descriptor</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>

  <h2>Try It From Your Terminal</h2>
  <p>Fetch and strictly validate all three live HTTPS descriptors using <code>reposync.py</code>:</p>
  <pre><code>uv run python src/reposync.py feed --strict --format markdown \\
  {html.escape(feed_urls_cli)}

uv run python src/reposync.py feed --strict --format atom \\
  {html.escape(feed_urls_cli)}</code></pre>

  <h2>Live Inspector</h2>
  <p class="meta">Click any endpoint below to fetch it live from GitHub Pages.</p>
  <div class="pills">
    <button class="btn" data-url=".well-known/repo.json">.well-known/repo.json</button>
    <button class="btn" data-url="demo/fossil-demo/repo.json">demo/fossil-demo/repo.json</button>
    <button class="btn" data-url="demo/jj-demo/repo.json">demo/jj-demo/repo.json</button>
    <button class="btn" data-url="atproto-dry-run.json">atproto-dry-run.json</button>
    <button class="btn" data-url="feed.xml">feed.xml</button>
  </div>
  <pre><code id="inspector">Loading .well-known/repo.json...</code></pre>

  <p class="meta">Built {html.escape(now_iso)} by <code>scripts/build_demo_site.py</code>.</p>

  <script>
    const out = document.getElementById("inspector");
    async function inspect(url) {{
      out.textContent = "Fetching " + url + "...";
      try {{
        const res = await fetch(url);
        const text = await res.text();
        out.textContent = text;
      }} catch (err) {{
        out.textContent = "Error fetching " + url + ": " + err;
      }}
    }}
    document.querySelectorAll("button[data-url]").forEach((btn) => {{
      btn.addEventListener("click", () => inspect(btn.dataset.url));
    }});
    inspect(".well-known/repo.json");
  </script>
</body>
</html>
"""
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "base_url": base,
        "descriptors": [e["source_url"] for e in feed_entries],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the vcss GitHub Pages test/demo site.")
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
