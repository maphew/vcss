from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

import feed_repo_json as feed_mod
import reposync
import validate_repo_json as val_mod


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self, limit: int = -1) -> bytes:
        if limit < 0:
            return self._payload
        return self._payload[:limit]

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _sample_doc(
    name: str = "demo-repo",
    vcs: str = "fossil",
    host: str = "code.example.org",
    with_release: bool = True,
) -> dict:
    doc = {
        "version": "1.0",
        "name": name,
        "display_name": "Demo Repo",
        "description": "A sample syndicated repository.",
        "vcs": vcs,
        "authority_url": f"https://{host}/{name}",
        "clone_urls": [
            {"protocol": "https", "url": f"https://{host}/{name}"},
        ],
        "tags": [vcs, "syndication"],
        "maintainer": {"name": "Pat Maintainer", "email": "pat@example.org"},
    }
    if with_release:
        doc["latest_release"] = {
            "tag": "v1.0.0",
            "artifact": "0123456789abcdef0123456789abcdef",
            "date": "2026-12-04T12:00:00Z",
        }
    return doc


class TestSchemas(unittest.TestCase):
    def test_bundled_schemas_are_valid_draft_2020_12(self) -> None:
        for schema_name in ("repo-v1.schema.json", "repo-scm-agnostic.schema.json"):
            schema_path = ROOT_DIR / "schema" / schema_name
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)


class TestValidateRepoJson(unittest.TestCase):
    def test_valid_file_and_unknown_fields_tolerated(self) -> None:
        doc = _sample_doc(vcs="custom-vcs")
        doc["x_future_extension"] = {"enabled": True}
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "repo.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            self.assertEqual(val_mod.main([str(p)]), 0)

    def test_invalid_schema_returns_1(self) -> None:
        bad = _sample_doc()
        bad["authority_url"] = "http://insecure.example.org/demo"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "repo.json"
            p.write_text(json.dumps(bad), encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                code = val_mod.main([str(p)])
            self.assertEqual(code, 1)
            self.assertIn("authority_url", err.getvalue())

    def test_missing_file_returns_2(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            code = val_mod.main(["/nonexistent/repo.json"])
        self.assertEqual(code, 2)


class TestFeedRepoJson(unittest.TestCase):
    def test_renders_markdown_json_and_atom(self) -> None:
        payload = json.dumps(_sample_doc()).encode("utf-8")
        url = "https://code.example.org/demo-repo/.well-known/repo.json"

        for fmt in ("markdown", "json", "atom"):
            out = io.StringIO()
            with patch.object(feed_mod, "urlopen", return_value=_FakeResponse(payload)):
                with redirect_stdout(out):
                    code = feed_mod.main(["--format", fmt, "--strict", url])
            self.assertEqual(code, 0)
            text = out.getvalue()
            if fmt == "markdown":
                self.assertIn("# Repository Directory", text)
                self.assertIn("**Demo Repo** (`demo-repo`)", text)
            elif fmt == "json":
                parsed = json.loads(text)
                self.assertEqual(len(parsed["repositories"]), 1)
                self.assertEqual(parsed["repositories"][0]["name"], "demo-repo")
            else:
                root = ET.fromstring(text)
                self.assertTrue(root.tag.endswith("feed"))
                self.assertIn("demo-repo v1.0.0 (fossil)", text)

    def test_rejects_non_https_and_host_mismatch_and_oversized(self) -> None:
        with self.assertRaises(ValueError):
            feed_mod.fetch_json("http://code.example.org/.well-known/repo.json")

        oversized = b" " * (feed_mod.MAX_BYTES + 10)
        with patch.object(feed_mod, "urlopen", return_value=_FakeResponse(oversized)):
            with self.assertRaises(ValueError):
                feed_mod.fetch_json("https://code.example.org/.well-known/repo.json")

        mismatched = json.dumps(_sample_doc(host="other.example.org")).encode("utf-8")
        out = io.StringIO()
        err = io.StringIO()
        with patch.object(feed_mod, "urlopen", return_value=_FakeResponse(mismatched)):
            with redirect_stdout(out), redirect_stderr(err):
                code = feed_mod.main(
                    ["--strict", "https://code.example.org/demo/.well-known/repo.json"]
                )
        self.assertEqual(code, 1)
        self.assertIn("differs from feed host", err.getvalue())


class TestReposyncCli(unittest.TestCase):
    def test_generate_and_validate_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "my-project"
            repo_dir.mkdir()
            out_file = Path(tmp) / "repo.json"

            code = reposync.main(
                [
                    "generate",
                    str(repo_dir),
                    "--vcs",
                    "jj",
                    "--authority-url",
                    "https://code.example.org/my-project",
                    "--clone-url",
                    "https://code.example.org/my-project.git",
                    "--tag",
                    "jj,demo",
                    "-o",
                    str(out_file),
                ]
            )
            self.assertEqual(code, 0)
            self.assertTrue(out_file.exists())

            stdout_buf = io.StringIO()
            with redirect_stdout(stdout_buf):
                val_code = reposync.main(["validate", str(out_file)])
            self.assertEqual(val_code, 0)
            self.assertIn("Valid:", stdout_buf.getvalue())

    def test_feed_subcommand_atom_with_custom_title(self) -> None:
        payload = json.dumps(_sample_doc(with_release=False)).encode("utf-8")
        url = "https://code.example.org/demo-repo/.well-known/repo.json"
        out = io.StringIO()
        with patch.object(reposync, "urlopen", return_value=_FakeResponse(payload)):
            with redirect_stdout(out):
                code = reposync.main(
                    ["feed", "--format", "atom", "--title", "My Feed", "--strict", url]
                )
        self.assertEqual(code, 0)
        root = ET.fromstring(out.getvalue())
        self.assertTrue(root.tag.endswith("feed"))
        self.assertIn("My Feed", out.getvalue())


if __name__ == "__main__":
    unittest.main()
