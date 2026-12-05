#!/usr/bin/env python3
"""Fetch, validate, and aggregate repo.json feeds into a directory or Atom feed."""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator, FormatChecker

MAX_BYTES = 1_048_576  # 1 MiB cap per RFC-0001 Section 4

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


def fetch_json(url: str, timeout: float = 5.0) -> dict[str, Any]:
    """Fetch a JSON document over HTTPS within MAX_BYTES."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Only https:// URLs are allowed, got: {url}")

    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "repo-json-aggregator/1.0",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_BYTES + 1)
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Failed fetching {url}: {exc}") from exc

    if len(raw) > MAX_BYTES:
        raise ValueError(f"Document exceeds {MAX_BYTES} byte limit: {url}")

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON from {url}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Root value must be a JSON object from {url}")
    return data


def validate_doc(
    validator: Draft202012Validator, doc: dict[str, Any], source_url: str
) -> list[str]:
    """Return formatted validation error messages for a repo.json object."""
    errors = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in err.path) or "<root>"
        errors.append(f"{source_url} [{path}]: {err.message}")

    src_host = (urlparse(source_url).hostname or "").lower()
    auth_host = (urlparse(str(doc.get("authority_url", ""))).hostname or "").lower()
    if src_host and auth_host and src_host != auth_host:
        errors.append(
            f"{source_url} [authority_url]: host {auth_host!r} differs from feed host {src_host!r}"
        )
    return errors


def render_markdown_directory(entries: list[dict[str, Any]]) -> str:
    """Render a compact Markdown summary directory."""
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
    entries: list[dict[str, Any]], feed_title: str = "Syndicated Repositories"
) -> str:
    """Render an Atom 1.0 XML feed from validated repo.json entries."""
    atom_ns = "http://www.w3.org/2005/Atom"
    ET.register_namespace("", atom_ns)
    feed = ET.Element(f"{{{atom_ns}}}feed")

    title_el = ET.SubElement(feed, f"{{{atom_ns}}}title")
    title_el.text = feed_title

    updated_el = ET.SubElement(feed, f"{{{atom_ns}}}updated")
    updated_el.text = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for item in entries:
        doc = item["doc"]
        rel = doc.get("latest_release")
        entry = ET.SubElement(feed, f"{{{atom_ns}}}entry")

        e_title = ET.SubElement(entry, f"{{{atom_ns}}}title")
        if rel:
            e_title.text = f"{doc['name']} {rel['tag']} ({doc['vcs']})"
            updated_val = rel["date"]
            entry_id = f"{doc['authority_url']}#{rel['tag']}"
        else:
            e_title.text = f"{doc['name']} ({doc['vcs']})"
            updated_val = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            entry_id = doc["authority_url"]

        ET.SubElement(entry, f"{{{atom_ns}}}id").text = entry_id
        ET.SubElement(entry, f"{{{atom_ns}}}updated").text = updated_val

        link = ET.SubElement(entry, f"{{{atom_ns}}}link")
        link.set("href", doc["authority_url"])
        link.set("rel", "alternate")

        summary_text = doc.get("description") or f"{doc['vcs']} repository at {doc['authority_url']}"
        ET.SubElement(entry, f"{{{atom_ns}}}summary").text = summary_text

        maintainer_name = doc.get("maintainer", {}).get("name")
        if maintainer_name:
            author = ET.SubElement(entry, f"{{{atom_ns}}}author")
            ET.SubElement(author, f"{{{atom_ns}}}name").text = maintainer_name

    ET.indent(feed, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(feed, encoding="unicode") + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch and validate repo.json descriptors and emit a directory or Atom feed."
    )
    parser.add_argument("urls", nargs="+", help="One or more HTTPS repo.json URLs.")
    parser.add_argument(
        "--format",
        choices=["markdown", "json", "atom"],
        default="markdown",
        help="Output format (default: markdown).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Per-request timeout in seconds (default: 5.0).",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Write output to file instead of stdout.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any URL fails fetching or schema validation.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())

    valid_entries: list[dict[str, Any]] = []
    problems: list[str] = []

    for url in args.urls:
        try:
            doc = fetch_json(url, timeout=args.timeout)
        except (ValueError, RuntimeError) as exc:
            problems.append(str(exc))
            continue

        errs = validate_doc(validator, doc, url)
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
        rendered = render_atom_feed(valid_entries)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    if args.strict and (problems or not valid_entries):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
