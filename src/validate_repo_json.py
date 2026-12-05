#!/usr/bin/env python3
"""Validate a repo.json file against the RFC-0001 Draft 2020-12 schema."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA = {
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


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Usage: validate_repo_json.py <path/to/repo.json>", file=sys.stderr)
        return 2

    target = Path(args[0])
    if not target.exists():
        print(f"Error: file not found: {target}", file=sys.stderr)
        return 2

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error reading JSON: {exc}", file=sys.stderr)
        return 1

    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
    if errors:
        for err in errors:
            path = ".".join(str(p) for p in err.path) or "<root>"
            print(f"Schema error at {path}: {err.message}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
