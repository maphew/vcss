#!/usr/bin/env python3
"""Unified CLI for generating, validating, and syndicating SCM-agnostic repo.json descriptors."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator, FormatChecker

MAX_BYTES = 1_048_576  # 1 MiB cap per RFC-0001 Section 4
ATPROTO_REPO_COLLECTION = "io.github.maphew.vcss.repo"
ATPROTO_RELEASE_COLLECTION = "io.github.maphew.vcss.release"
DEFAULT_ATPROTO_PDS = "https://bsky.social"

SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://specs.example.org/reposync/v1/repo.schema.json",
    "title": "RepoJsonDocument",
    "type": "object",
    "required": ["version", "name", "vcs", "authority_url", "clone_urls"],
    "properties": {
        "version": {"type": "string", "const": "1.0"},
        "name": {"type": "string", "pattern": "^[a-z0-9_-]+$", "maxLength": 64},
        "vcs": {"type": "string", "pattern": "^[a-z][a-z0-9+._-]{0,31}$"},
        "authority_url": {"type": "string", "format": "uri", "pattern": "^https://"},
        "clone_urls": {
            "type": "array",
            "minItems": 1,
            "items": {"$ref": "#/$defs/cloneUrl"},
        },
        "display_name": {"type": "string", "maxLength": 128},
        "description": {"type": "string", "maxLength": 512},
        "tags": {
            "type": "array",
            "uniqueItems": True,
            "items": {"type": "string", "maxLength": 32},
        },
        "license": {"type": "string"},
        "maintainer": {"$ref": "#/$defs/maintainer"},
        "mirrors": {
            "type": "array",
            "maxItems": 16,
            "items": {"$ref": "#/$defs/mirror"},
        },
        "latest_release": {"$ref": "#/$defs/release"},
        "also_known_as": {
            "type": "array",
            "uniqueItems": True,
            "maxItems": 16,
            "items": {
                "type": "string",
                "format": "uri",
                "pattern": "^[a-zA-Z][a-zA-Z0-9+.-]*:",
            },
        },
    },
    "$defs": {
        "cloneUrl": {
            "type": "object",
            "required": ["protocol", "url"],
            "properties": {
                "protocol": {"type": "string", "pattern": "^[a-z][a-z0-9+.-]{0,31}$"},
                "url": {
                    "type": "string",
                    "format": "uri",
                    "pattern": "^[a-zA-Z][a-zA-Z0-9+.-]*://|^[a-zA-Z0-9._-]+@[a-zA-Z0-9._-]+:",
                },
            },
        },
        "maintainer": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "maxLength": 128},
                "email": {"type": "string", "format": "email"},
                "did": {"type": "string", "pattern": "^did:[a-z0-9]+:[a-zA-Z0-9._:%-]+$"},
            },
        },
        "mirror": {
            "type": "object",
            "required": ["url", "type"],
            "properties": {
                "url": {
                    "type": "string",
                    "format": "uri",
                    "pattern": "^[a-zA-Z][a-zA-Z0-9+.-]*://|^[a-zA-Z0-9._-]+@[a-zA-Z0-9._-]+:",
                },
                "type": {"type": "string", "enum": ["exact", "export"]},
                "sync_status_url": {"type": "string", "format": "uri", "pattern": "^https://"},
            },
        },
        "release": {
            "type": "object",
            "required": ["tag", "date"],
            "properties": {
                "tag": {"type": "string", "maxLength": 64},
                "artifact": {"type": "string", "pattern": "^[a-zA-Z0-9._:-]{1,128}$"},
                "date": {"type": "string", "format": "date-time"},
            },
        },
    },
}


def write_output(content: str, output_path: str | None) -> None:
    """Write text to an output file or stdout."""
    if output_path:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    else:
        sys.stdout.write(content)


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
    """Best-effort extraction of clone URLs and release info for known VCSs."""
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
    elif vcs == "mercurial":
        default_url = run_cmd(["hg", "paths", "default"], repo_dir)
        if default_url:
            clone_urls.append({"protocol": infer_protocol(default_url), "url": default_url})

    return clone_urls, latest_release


def build_descriptor(args: argparse.Namespace) -> dict[str, Any]:
    """Build a repo.json dictionary from CLI arguments and repository metadata."""
    repo_dir = Path(args.repo_dir).resolve()
    if not repo_dir.exists() or not repo_dir.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo_dir}")

    vcs = (args.vcs or detect_vcs(repo_dir)).strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9+._-]{0,31}", vcs):
        raise ValueError(f"Invalid VCS identifier: {vcs!r}")

    name = normalize_name(args.name or repo_dir.name)
    hinted_clones, hinted_release = collect_vcs_hints(repo_dir, vcs)

    explicit_clones = [{"protocol": infer_protocol(u), "url": u} for u in (args.clone_url or [])]
    clone_urls = explicit_clones or hinted_clones
    if not clone_urls:
        raise ValueError("No clone URLs found automatically; provide at least one --clone-url.")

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

    tags: list[str] = []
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

    mirrors: list[dict[str, str]] = []
    for spec in args.mirror or []:
        if ":" not in spec:
            raise ValueError(f"Mirror {spec!r} must use 'type:url' format.")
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
        doc["latest_release"] = hinted_release

    also_known_as: list[str] = []
    for uri in getattr(args, "also_known_as", None) or []:
        cleaned = uri.strip()
        if cleaned and cleaned not in also_known_as:
            also_known_as.append(cleaned)
    if also_known_as:
        doc["also_known_as"] = also_known_as[:16]

    return doc


def validate_doc(
    validator: Draft202012Validator,
    doc: Any,
    source_label: str,
    check_authority_host: bool = False,
) -> list[str]:
    """Validate a parsed object against SCHEMA and return formatted error strings."""
    if not isinstance(doc, dict):
        return [f"{source_label} [<root>]: document root must be a JSON object"]

    errors = [
        f"{source_label} [{'/'.join(str(p) for p in err.path) or '<root>'}]: {err.message}"
        for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
    ]

    if check_authority_host:
        src_host = (urlparse(source_label).hostname or "").lower()
        auth_host = (urlparse(str(doc.get("authority_url", ""))).hostname or "").lower()
        if src_host and auth_host and src_host != auth_host:
            errors.append(
                f"{source_label} [authority_url]: host {auth_host!r} differs from feed host {src_host!r}"
            )

    return errors


def fetch_json(url: str, timeout: float = 5.0) -> dict[str, Any]:
    """Fetch a JSON object over HTTPS up to MAX_BYTES."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Only https:// URLs are supported, got: {url}")

    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "reposync-cli/1.0",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_BYTES + 1)
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Failed fetching {url}: {exc}") from exc

    if len(raw) > MAX_BYTES:
        raise ValueError(f"Response exceeds {MAX_BYTES} byte limit: {url}")

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON from {url}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Root JSON value must be an object: {url}")
    return data


def render_markdown_directory(entries: list[dict[str, Any]]) -> str:
    """Render a Markdown summary directory table."""
    lines = [
        "# Repository Directory",
        "",
        "| Project | VCS | Latest Release | Authority | Tags |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in entries:
        doc = item["doc"]
        title = doc.get("display_name") or doc["name"]
        vcs = doc["vcs"]
        rel = doc.get("latest_release", {}).get("tag", "-")
        auth = doc["authority_url"]
        tags = ", ".join(doc.get("tags", [])) or "-"
        lines.append(f"| **{title}** (`{doc['name']}`) | `{vcs}` | `{rel}` | {auth} | {tags} |")
    return "\n".join(lines) + "\n"


def render_atom_feed(
    entries: list[dict[str, Any]], title_text: str = "Syndicated Repositories"
) -> str:
    """Render an Atom 1.0 XML feed from validated repo.json descriptors."""
    atom_ns = "http://www.w3.org/2005/Atom"
    ET.register_namespace("", atom_ns)
    feed = ET.Element(f"{{{atom_ns}}}feed")

    ET.SubElement(feed, f"{{{atom_ns}}}title").text = title_text
    ET.SubElement(feed, f"{{{atom_ns}}}updated").text = datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    for item in entries:
        doc = item["doc"]
        rel = doc.get("latest_release")
        entry = ET.SubElement(feed, f"{{{atom_ns}}}entry")

        if rel:
            entry_title = f"{doc['name']} {rel['tag']} ({doc['vcs']})"
            entry_updated = rel["date"]
            entry_id = f"{doc['authority_url']}#{rel['tag']}"
        else:
            entry_title = f"{doc['name']} ({doc['vcs']})"
            entry_updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            entry_id = doc["authority_url"]

        ET.SubElement(entry, f"{{{atom_ns}}}title").text = entry_title
        ET.SubElement(entry, f"{{{atom_ns}}}id").text = entry_id
        ET.SubElement(entry, f"{{{atom_ns}}}updated").text = entry_updated

        link = ET.SubElement(entry, f"{{{atom_ns}}}link")
        link.set("href", doc["authority_url"])
        link.set("rel", "alternate")

        summary = doc.get("description") or f"{doc['vcs']} repository at {doc['authority_url']}"
        ET.SubElement(entry, f"{{{atom_ns}}}summary").text = summary

        maintainer_name = doc.get("maintainer", {}).get("name")
        if maintainer_name:
            author = ET.SubElement(entry, f"{{{atom_ns}}}author")
            ET.SubElement(author, f"{{{atom_ns}}}name").text = maintainer_name

    ET.indent(feed, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, encoding="unicode") + "\n"


def cmd_generate(args: argparse.Namespace) -> int:
    try:
        doc = build_descriptor(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    write_output(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", args.output)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    failures = 0

    for file_arg in args.files:
        path = Path(file_arg)
        if not path.exists():
            print(f"Error: file not found: {path}", file=sys.stderr)
            failures += 1
            continue

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Error reading {path}: {exc}", file=sys.stderr)
            failures += 1
            continue

        errs = validate_doc(validator, data, str(path), check_authority_host=False)
        if errs:
            failures += 1
            for err in errs:
                print(f"Invalid: {err}", file=sys.stderr)
        elif not args.quiet:
            print(f"Valid: {path}")

    return 1 if failures else 0


def cmd_feed(args: argparse.Namespace) -> int:
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    valid_entries: list[dict[str, Any]] = []
    problems: list[str] = []

    for url in args.urls:
        try:
            doc = fetch_json(url, timeout=args.timeout)
        except (ValueError, RuntimeError) as exc:
            problems.append(str(exc))
            continue

        errs = validate_doc(validator, doc, url, check_authority_host=True)
        if errs:
            problems.extend(errs)
            continue

        valid_entries.append({"source_url": url, "doc": doc})

    for p in problems:
        print(f"Warning: {p}", file=sys.stderr)

    if args.format == "markdown":
        rendered = render_markdown_directory(valid_entries)
    elif args.format == "json":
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
                "feed_url": e["source_url"],
            }
            for e in valid_entries
        ]
        rendered = json.dumps({"repositories": catalog}, indent=2, ensure_ascii=False) + "\n"
    else:
        rendered = render_atom_feed(valid_entries, title_text=args.title)

    write_output(rendered, args.output)

    if args.strict and (problems or not valid_entries):
        return 1
    return 0


def _sanitize_rkey(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._:~-]", "-", raw).strip("-")
    return (cleaned or "record")[:512]


def build_atproto_operations(
    doc: dict[str, Any],
    repo_did: str,
    feed_url: str | None = None,
    include_release: bool = True,
    post_bsky: bool = False,
    now_iso: str | None = None,
) -> list[dict[str, Any]]:
    """Build ATProto XRPC putRecord/createRecord payloads from a validated repo.json."""
    timestamp = now_iso or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    repo_record: dict[str, Any] = {
        "$type": ATPROTO_REPO_COLLECTION,
        "specVersion": doc["version"],
        "name": doc["name"],
        "vcs": doc["vcs"],
        "authorityUrl": doc["authority_url"],
        "cloneUrls": doc["clone_urls"],
        "updatedAt": timestamp,
    }
    if feed_url:
        repo_record["feedUrl"] = feed_url
    if doc.get("display_name"):
        repo_record["displayName"] = doc["display_name"]
    if doc.get("description"):
        repo_record["description"] = doc["description"]
    if doc.get("license"):
        repo_record["license"] = doc["license"]
    if doc.get("tags"):
        repo_record["tags"] = doc["tags"]
    if doc.get("mirrors"):
        repo_record["mirrors"] = [
            {
                "url": m["url"],
                "type": m["type"],
                **({"syncStatusUrl": m["sync_status_url"]} if m.get("sync_status_url") else {}),
            }
            for m in doc["mirrors"]
        ]
    if doc.get("latest_release"):
        repo_record["latestRelease"] = doc["latest_release"]
    if doc.get("also_known_as"):
        repo_record["alsoKnownAs"] = doc["also_known_as"]

    repo_rkey = _sanitize_rkey(doc["name"])
    ops: list[dict[str, Any]] = [
        {
            "endpoint": "com.atproto.repo.putRecord",
            "payload": {
                "repo": repo_did,
                "collection": ATPROTO_REPO_COLLECTION,
                "rkey": repo_rkey,
                "record": repo_record,
            },
        }
    ]

    rel = doc.get("latest_release")
    if include_release and rel:
        rel_record: dict[str, Any] = {
            "$type": ATPROTO_RELEASE_COLLECTION,
            "repoUri": f"at://{repo_did}/{ATPROTO_REPO_COLLECTION}/{repo_rkey}",
            "name": doc["name"],
            "vcs": doc["vcs"],
            "tag": rel["tag"],
            "date": rel["date"],
            "authorityUrl": doc["authority_url"],
            "createdAt": timestamp,
        }
        if rel.get("artifact"):
            rel_record["artifact"] = rel["artifact"]
        ops.append(
            {
                "endpoint": "com.atproto.repo.putRecord",
                "payload": {
                    "repo": repo_did,
                    "collection": ATPROTO_RELEASE_COLLECTION,
                    "rkey": _sanitize_rkey(f"{doc['name']}-{rel['tag']}"),
                    "record": rel_record,
                },
            }
        )

    if post_bsky:
        title = doc.get("display_name") or doc["name"]
        if rel:
            text = f"{title} {rel['tag']} ({doc['vcs']}) released: {doc['authority_url']}"
        else:
            text = f"{title} ({doc['vcs']}): {doc['authority_url']}"
        ops.append(
            {
                "endpoint": "com.atproto.repo.createRecord",
                "payload": {
                    "repo": repo_did,
                    "collection": "app.bsky.feed.post",
                    "record": {
                        "$type": "app.bsky.feed.post",
                        "text": text[:300],
                        "createdAt": timestamp,
                    },
                },
            }
        )

    return ops


def _xrpc_post(
    pds: str,
    endpoint: str,
    payload: dict[str, Any],
    bearer_token: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    base = pds.rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https":
        raise ValueError(f"PDS URL must use https://, got: {pds}")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "reposync-cli/1.0",
    }
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    req = Request(
        f"{base}/xrpc/{endpoint}",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"XRPC {endpoint} failed ({exc.code}): {body}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"XRPC {endpoint} network error: {exc}") from exc


def cmd_publish_atproto(args: argparse.Namespace) -> int:
    path = Path(args.file)
    if not path.exists():
        print(f"Error: file not found: {path}", file=sys.stderr)
        return 2

    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error reading {path}: {exc}", file=sys.stderr)
        return 1

    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    errs = validate_doc(validator, doc, str(path), check_authority_host=False)
    if errs:
        for err in errs:
            print(f"Invalid: {err}", file=sys.stderr)
        return 1

    if args.feed_url:
        feed_errs = validate_doc(validator, doc, args.feed_url, check_authority_host=True)
        if feed_errs:
            for err in feed_errs:
                print(f"Invalid: {err}", file=sys.stderr)
            return 1

    repo_did = args.did or doc.get("maintainer", {}).get("did")
    if args.dry_run:
        target_did = repo_did or "did:plc:example"
        ops = build_atproto_operations(
            doc,
            repo_did=target_did,
            feed_url=args.feed_url,
            include_release=not args.no_release,
            post_bsky=args.post_bsky,
        )
        write_output(
            json.dumps(
                {"dry_run": True, "pds": args.pds, "operations": ops},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            args.output,
        )
        return 0

    identifier = args.handle or repo_did
    if not identifier:
        print(
            "Error: provide --handle or --did (or set maintainer.did in repo.json).",
            file=sys.stderr,
        )
        return 2

    password = os.environ.get(args.password_env)
    if not password:
        print(
            f"Error: environment variable {args.password_env} is not set.",
            file=sys.stderr,
        )
        return 2

    try:
        session = _xrpc_post(
            args.pds,
            "com.atproto.server.createSession",
            {"identifier": identifier, "password": password},
            timeout=args.timeout,
        )
        session_did = repo_did or session["did"]
        token = session["accessJwt"]
        ops = build_atproto_operations(
            doc,
            repo_did=session_did,
            feed_url=args.feed_url,
            include_release=not args.no_release,
            post_bsky=args.post_bsky,
        )
        results = [
            {
                "endpoint": op["endpoint"],
                "response": _xrpc_post(
                    args.pds,
                    op["endpoint"],
                    op["payload"],
                    bearer_token=token,
                    timeout=args.timeout,
                ),
            }
            for op in ops
        ]
    except (ValueError, RuntimeError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    write_output(
        json.dumps({"pds": args.pds, "did": session_did, "results": results}, indent=2) + "\n",
        args.output,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reposync",
        description="Generate, validate, and syndicate SCM-agnostic repo.json descriptors.",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    gen_p = subparsers.add_parser("generate", help="Generate repo.json from a local repository.")
    gen_p.add_argument("repo_dir", nargs="?", default=".", help="Repository directory (default: .)")
    gen_p.add_argument("--authority-url", required=True, help="Canonical HTTPS authority URL.")
    gen_p.add_argument("--vcs", help="VCS identifier (e.g. fossil, git, jj, mercurial, pijul).")
    gen_p.add_argument("--name", help="Project slug identifier.")
    gen_p.add_argument("--display-name", help="Human-readable project title.")
    gen_p.add_argument("--description", help="Short project description.")
    gen_p.add_argument("--license", help="SPDX license identifier.")
    gen_p.add_argument("--clone-url", action="append", help="Clone endpoint URL (repeatable).")
    gen_p.add_argument("--mirror", action="append", help="Mirror in 'exact:<url>' or 'export:<url>'.")
    gen_p.add_argument("--tag", action="append", help="Category tag or comma-separated tags.")
    gen_p.add_argument("--maintainer-name", help="Maintainer name.")
    gen_p.add_argument("--maintainer-email", help="Maintainer email.")
    gen_p.add_argument("--maintainer-did", help="Maintainer DID.")
    gen_p.add_argument("--release-tag", help="Latest release tag.")
    gen_p.add_argument("--release-artifact", help="Release artifact/revision identifier.")
    gen_p.add_argument("--release-date", help="Release timestamp (ISO 8601 / RFC 3339).")
    gen_p.add_argument(
        "--also-known-as",
        action="append",
        help="Related identity URI (repeatable, e.g. at://did:plc:... or https://mastodon.social/@user).",
    )
    gen_p.add_argument("-o", "--output", help="Output file path (default: stdout).")
    gen_p.set_defaults(func=cmd_generate)

    val_p = subparsers.add_parser("validate", help="Validate one or more repo.json files.")
    val_p.add_argument("files", nargs="+", help="Paths to repo.json files.")
    val_p.add_argument("-q", "--quiet", action="store_true", help="Suppress per-file 'Valid:' lines.")
    val_p.set_defaults(func=cmd_validate)

    feed_p = subparsers.add_parser(
        "feed", help="Fetch and validate remote repo.json URLs into a directory or Atom feed."
    )
    feed_p.add_argument("urls", nargs="+", help="One or more HTTPS repo.json URLs.")
    feed_p.add_argument(
        "--format",
        choices=["markdown", "json", "atom"],
        default="markdown",
        help="Output format (default: markdown).",
    )
    feed_p.add_argument("--title", default="Syndicated Repositories", help="Atom feed title.")
    feed_p.add_argument("--timeout", type=float, default=5.0, help="HTTP timeout in seconds.")
    feed_p.add_argument("-o", "--output", help="Output file path (default: stdout).")
    feed_p.add_argument("--strict", action="store_true", help="Fail if any URL fails or is invalid.")
    feed_p.set_defaults(func=cmd_feed)

    pub_p = subparsers.add_parser(
        "publish", help="Project a validated repo.json descriptor to external networks."
    )
    pub_sub = pub_p.add_subparsers(dest="target", required=True)
    atp_p = pub_sub.add_parser(
        "atproto", help="Publish repo.json as ATProto Lexicon records (RFC-0002)."
    )
    atp_p.add_argument("file", help="Path to a local repo.json file.")
    atp_p.add_argument(
        "--feed-url",
        help="Canonical HTTPS URL where this repo.json is hosted (for bidirectional DID verification).",
    )
    atp_p.add_argument(
        "--pds",
        default=DEFAULT_ATPROTO_PDS,
        help=f"ATProto PDS base URL (default: {DEFAULT_ATPROTO_PDS}).",
    )
    atp_p.add_argument("--did", help="Target ATProto DID (defaults to maintainer.did or session DID).")
    atp_p.add_argument("--handle", help="ATProto handle or identifier for createSession.")
    atp_p.add_argument(
        "--password-env",
        default="ATPROTO_APP_PASSWORD",
        help="Environment variable holding the ATProto app password (default: ATPROTO_APP_PASSWORD).",
    )
    atp_p.add_argument(
        "--no-release",
        action="store_true",
        help="Skip publishing the separate io.github.maphew.vcss.release record.",
    )
    atp_p.add_argument(
        "--post-bsky",
        action="store_true",
        help="Also emit an app.bsky.feed.post announcement.",
    )
    atp_p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print XRPC payloads as JSON without contacting any PDS.",
    )
    atp_p.add_argument("--timeout", type=float, default=10.0, help="HTTP timeout in seconds.")
    atp_p.add_argument("-o", "--output", help="Output file path (default: stdout).")
    atp_p.set_defaults(func=cmd_publish_atproto)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
