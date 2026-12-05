#!/usr/bin/env python3
"""Generate an SCM-agnostic repo.json descriptor from a local repository."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def run_cmd(args: list[str], cwd: Path) -> str | None:
    """Run a command in cwd and return stripped stdout, or None on failure."""
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    out = proc.stdout.strip()
    return out or None


def detect_vcs(repo_dir: Path) -> str:
    """Heuristically detect the VCS used at repo_dir."""
    if (repo_dir / ".fslckout").exists() or (repo_dir / "_FOSSIL_").exists():
        return "fossil"
    if (repo_dir / ".jj").exists():
        return "jj"
    if (repo_dir / ".git").exists():
        return "git"
    if (repo_dir / ".hg").exists():
        return "mercurial"
    raise ValueError(f"Could not detect VCS in {repo_dir}; pass --vcs explicitly.")


def infer_protocol(url: str) -> str:
    """Infer a lowercase transport protocol label from a clone URL or SCP path."""
    parsed = urlparse(url)
    if parsed.scheme:
        return parsed.scheme.lower()
    if "@" in url and ":" in url:
        return "ssh"
    return "https"


def normalize_name(raw: str) -> str:
    """Normalize a project identifier to match ^[a-z0-9_-]+$ (max 64 chars)."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", raw.lower()).strip("-_")
    return (slug or "repository")[:64]


def collect_vcs_hints(repo_dir: Path, vcs: str) -> tuple[list[dict[str, str]], dict[str, str] | None]:
    """Best-effort extraction of clone URLs and latest tag/revision for known VCSs."""
    clone_urls: list[dict[str, str]] = []
    latest_release: dict[str, str] | None = None

    if vcs == "git":
        remote_url = run_cmd(["git", "remote", "get-url", "origin"], repo_dir)
        if remote_url:
            clone_urls.append({"protocol": infer_protocol(remote_url), "url": remote_url})
        tag = run_cmd(["git", "describe", "--tags", "--abbrev=0"], repo_dir)
        if tag:
            rev = run_cmd(["git", "rev-list", "-n", "1", tag], repo_dir)
            iso_date = run_cmd(["git", "log", "-1", "--format=%cI", tag], repo_dir)
            if rev and iso_date:
                latest_release = {
                    "tag": tag[:64],
                    "artifact": re.sub(r"[^a-zA-Z0-9._:-]", "", rev)[:128],
                    "date": iso_date,
                }

    elif vcs == "fossil":
        remote_url = run_cmd(["fossil", "remote-url"], repo_dir)
        if remote_url and remote_url.lower() != "off":
            clone_urls.append({"protocol": infer_protocol(remote_url), "url": remote_url})
        tag_line = run_cmd(["fossil", "tag", "list"], repo_dir)
        if tag_line:
            tags = [t.strip() for t in tag_line.splitlines() if t.strip()]
            if tags:
                latest_tag = tags[-1][:64]
                latest_release = {
                    "tag": latest_tag,
                    "date": "1970-01-01T00:00:00Z",
                }

    elif vcs == "mercurial":
        default_url = run_cmd(["hg", "paths", "default"], repo_dir)
        if default_url:
            clone_urls.append({"protocol": infer_protocol(default_url), "url": default_url})

    return clone_urls, latest_release


def build_descriptor(args: argparse.Namespace) -> dict[str, Any]:
    repo_dir = Path(args.repo_dir).resolve()
    if not repo_dir.exists() or not repo_dir.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo_dir}")

    vcs = (args.vcs or detect_vcs(repo_dir)).strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9+._-]{0,31}", vcs):
        raise ValueError(f"Invalid VCS identifier: {vcs!r}")

    name = normalize_name(args.name or repo_dir.name)
    hinted_clones, hinted_release = collect_vcs_hints(repo_dir, vcs)

    explicit_clones = [
        {"protocol": infer_protocol(u), "url": u} for u in (args.clone_url or [])
    ]
    clone_urls = explicit_clones or hinted_clones
    if not clone_urls:
        raise ValueError(
            "No clone URLs found automatically; provide at least one --clone-url."
        )

    doc: dict[str, Any] = {
        "version": "1.0",
        "name": name,
        "vcs": vcs,
        "authority_url": args.authority_url,
        "clone_urls": clone_urls,
    }

    if args.display_name:
        doc["display_name"] = args.display_name[:128]
    if args.description:
        doc["description"] = args.description[:512]
    if args.license:
        doc["license"] = args.license

    tags = []
    for raw_tag in args.tag or []:
        for part in raw_tag.split(","):
            cleaned = part.strip()[:32]
            if cleaned and cleaned not in tags:
                tags.append(cleaned)
    if tags:
        doc["tags"] = tags

    if args.maintainer_name:
        maintainer: dict[str, str] = {"name": args.maintainer_name[:128]}
        if args.maintainer_email:
            maintainer["email"] = args.maintainer_email
        if args.maintainer_did:
            maintainer["did"] = args.maintainer_did
        doc["maintainer"] = maintainer

    mirrors = []
    for spec in args.mirror or []:
        if ":" not in spec:
            raise ValueError(
                f"Mirror {spec!r} must use 'type:url' format (e.g. 'export:https://...')."
            )
        m_type, m_url = spec.split(":", 1)
        m_type = m_type.strip()
        m_url = m_url.strip()
        if m_type not in ("exact", "export"):
            raise ValueError(f"Mirror type must be 'exact' or 'export', got {m_type!r}.")
        mirrors.append({"type": m_type, "url": m_url})
    if mirrors:
        doc["mirrors"] = mirrors[:16]

    if args.release_tag and args.release_date:
        rel: dict[str, str] = {
            "tag": args.release_tag[:64],
            "date": args.release_date,
        }
        if args.release_artifact:
            rel["artifact"] = args.release_artifact[:128]
        doc["latest_release"] = rel
    elif hinted_release and not args.release_tag:
        if hinted_release["date"] != "1970-01-01T00:00:00Z":
            doc["latest_release"] = hinted_release

    also_known_as = []
    for uri in args.also_known_as or []:
        cleaned = uri.strip()
        if cleaned and cleaned not in also_known_as:
            also_known_as.append(cleaned)
    if also_known_as:
        doc["also_known_as"] = also_known_as[:16]

    return doc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate an SCM-agnostic repo.json file from a local repository."
    )
    parser.add_argument(
        "repo_dir",
        nargs="?",
        default=".",
        help="Path to the local repository working directory (default: current directory).",
    )
    parser.add_argument(
        "--authority-url",
        required=True,
        help="Canonical HTTPS URL where tickets/writes occur.",
    )
    parser.add_argument("--vcs", help="Override VCS identifier (e.g. fossil, git, jj).")
    parser.add_argument("--name", help="Override lowercase repository slug.")
    parser.add_argument("--display-name", help="Human-readable project title.")
    parser.add_argument("--description", help="Short project description.")
    parser.add_argument("--license", help="SPDX license identifier.")
    parser.add_argument(
        "--clone-url",
        action="append",
        help="Clone endpoint URL (repeatable; overrides auto-detected remote).",
    )
    parser.add_argument(
        "--mirror",
        action="append",
        help="Mirror in 'exact:<url>' or 'export:<url>' format (repeatable).",
    )
    parser.add_argument(
        "--tag",
        action="append",
        help="Category tag or comma-separated tags (repeatable).",
    )
    parser.add_argument("--maintainer-name", help="Maintainer display name.")
    parser.add_argument("--maintainer-email", help="Maintainer email address.")
    parser.add_argument("--maintainer-did", help="Maintainer DID (e.g. did:plc:...).")
    parser.add_argument("--release-tag", help="Latest release tag.")
    parser.add_argument("--release-artifact", help="Release revision/artifact hash.")
    parser.add_argument(
        "--release-date", help="Release timestamp in ISO 8601 / RFC 3339 format."
    )
    parser.add_argument(
        "--also-known-as",
        action="append",
        help="Related identity or profile URI (repeatable, e.g. at://did:plc:... or https://mastodon.social/@user).",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Output file path; writes to stdout if omitted.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        doc = build_descriptor(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    payload = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
