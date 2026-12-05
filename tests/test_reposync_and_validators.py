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
sys.path.insert(0, str(ROOT_DIR / "scripts"))

import build_demo_site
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

    def test_also_known_as_generation_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "aka-repo"
            repo_dir.mkdir()
            out_file = Path(tmp) / "repo.json"

            code = reposync.main(
                [
                    "generate",
                    str(repo_dir),
                    "--vcs",
                    "fossil",
                    "--authority-url",
                    "https://code.example.org/aka-repo",
                    "--clone-url",
                    "https://code.example.org/aka-repo",
                    "--also-known-as",
                    "at://did:plc:abc123/io.github.maphew.vcss.repo/aka-repo",
                    "--also-known-as",
                    "https://mastodon.social/@example",
                    "--also-known-as",
                    "https://mastodon.social/@example",
                    "-o",
                    str(out_file),
                ]
            )
            self.assertEqual(code, 0)
            doc = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(
                doc["also_known_as"],
                [
                    "at://did:plc:abc123/io.github.maphew.vcss.repo/aka-repo",
                    "https://mastodon.social/@example",
                ],
            )
            self.assertEqual(val_mod.main([str(out_file)]), 0)

            bad = dict(doc, also_known_as=["not-a-uri"])
            bad_file = Path(tmp) / "bad.json"
            bad_file.write_text(json.dumps(bad), encoding="utf-8")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(val_mod.main([str(bad_file)]), 1)


class TestAtprotoLexiconsAndPublish(unittest.TestCase):
    def test_lexicon_files_are_valid_lexicon_v1(self) -> None:
        expected = {
            "repo.json": "io.github.maphew.vcss.repo",
            "release.json": "io.github.maphew.vcss.release",
        }
        for filename, nsid in expected.items():
            path = ROOT_DIR / "lexicons" / "io" / "github" / "maphew" / "vcss" / filename
            lex = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(lex["lexicon"], 1)
            self.assertEqual(lex["id"], nsid)
            self.assertEqual(lex["defs"]["main"]["type"], "record")

    def test_publish_atproto_dry_run_and_host_check(self) -> None:
        doc = _sample_doc()
        doc["maintainer"]["did"] = "did:plc:demo12345"
        doc["also_known_as"] = ["https://mastodon.social/@pat"]
        with tempfile.TemporaryDirectory() as tmp:
            repo_json = Path(tmp) / "repo.json"
            repo_json.write_text(json.dumps(doc), encoding="utf-8")

            out = io.StringIO()
            with redirect_stdout(out):
                code = reposync.main(
                    [
                        "publish",
                        "atproto",
                        str(repo_json),
                        "--feed-url",
                        "https://code.example.org/demo-repo/.well-known/repo.json",
                        "--post-bsky",
                        "--dry-run",
                    ]
                )
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["dry_run"])
            ops = payload["operations"]
            self.assertEqual(len(ops), 3)
            self.assertEqual(ops[0]["payload"]["collection"], "io.github.maphew.vcss.repo")
            self.assertEqual(ops[0]["payload"]["repo"], "did:plc:demo12345")
            self.assertEqual(
                ops[0]["payload"]["record"]["feedUrl"],
                "https://code.example.org/demo-repo/.well-known/repo.json",
            )
            self.assertEqual(ops[1]["payload"]["collection"], "io.github.maphew.vcss.release")
            self.assertEqual(ops[2]["payload"]["collection"], "app.bsky.feed.post")

            # Mismatched feed-url host must be rejected
            err = io.StringIO()
            with redirect_stderr(err):
                bad_code = reposync.main(
                    [
                        "publish",
                        "atproto",
                        str(repo_json),
                        "--feed-url",
                        "https://other.example.org/repo.json",
                        "--dry-run",
                    ]
                )
            self.assertEqual(bad_code, 1)
            self.assertIn("differs from feed host", err.getvalue())

    def test_publish_atproto_live_flow_mocked(self) -> None:
        doc = _sample_doc()
        with tempfile.TemporaryDirectory() as tmp:
            repo_json = Path(tmp) / "repo.json"
            repo_json.write_text(json.dumps(doc), encoding="utf-8")

            calls: list[tuple[str, str]] = []

            def fake_xrpc(pds: str, endpoint: str, payload: dict, **kwargs: object) -> dict:
                calls.append((pds, endpoint))
                if endpoint == "com.atproto.server.createSession":
                    return {"did": "did:plc:session999", "accessJwt": "tok_test"}
                return {"uri": f"at://did:plc:session999/{payload['collection']}/k"}

            out = io.StringIO()
            with (
                patch.dict("os.environ", {"ATPROTO_APP_PASSWORD": "test-app-password"}),
                patch.object(reposync, "_xrpc_post", side_effect=fake_xrpc),
                redirect_stdout(out),
            ):
                code = reposync.main(
                    [
                        "publish",
                        "atproto",
                        str(repo_json),
                        "--handle",
                        "pat.bsky.social",
                        "--no-release",
                    ]
                )

            self.assertEqual(code, 0)
            self.assertEqual(
                calls,
                [
                    ("https://bsky.social", "com.atproto.server.createSession"),
                    ("https://bsky.social", "com.atproto.repo.putRecord"),
                ],
            )
            res = json.loads(out.getvalue())
            self.assertEqual(res["did"], "did:plc:session999")
            self.assertEqual(len(res["results"]), 1)


class TestDemoSiteBuild(unittest.TestCase):
    def test_build_demo_site_produces_valid_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "site"
            base_url = "https://maphew.github.io/vcss"
            summary = build_demo_site.build_site(out_dir, base_url=base_url)
            self.assertEqual(len(summary["descriptors"]), 17)
            self.assertEqual(len(summary["strict_descriptors"]), 3)
            self.assertTrue((out_dir / ".nojekyll").exists())
            self.assertTrue((out_dir / ".well-known" / "repo.json").exists())
            self.assertTrue((out_dir / "seeds" / "mhwcode" / "repo.json").exists())
            self.assertTrue((out_dir / "seeds" / "mdo" / "repo.json").exists())
            self.assertTrue((out_dir / "seeds" / "uvs" / "repo.json").exists())
            self.assertTrue((out_dir / "demo" / "fossil-demo" / "repo.json").exists())
            self.assertTrue((out_dir / "demo" / "fossil-demo" / "index.html").exists())
            self.assertTrue((out_dir / "demo" / "jj-demo" / "repo.json").exists())
            self.assertTrue((out_dir / "demo" / "jj-demo" / "index.html").exists())
            self.assertTrue((out_dir / "index.html").exists())
            self.assertTrue((out_dir / "assets" / "style.css").exists())
            self.assertTrue((out_dir / "assets" / "app.js").exists())
            self.assertTrue((out_dir / "atproto-dry-run.json").exists())

            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('id="initial-catalog"', index_html)
            self.assertIn('data-theme-value="light"', index_html)
            self.assertIn('data-theme-value="dark"', index_html)
            self.assertIn('data-theme-value="system"', index_html)
            self.assertIn("assets/style.css", index_html)
            self.assertIn("assets/app.js", index_html)

            feed_root = ET.fromstring((out_dir / "feed.xml").read_text(encoding="utf-8"))
            self.assertTrue(feed_root.tag.endswith("feed"))

            catalog = json.loads((out_dir / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(len(catalog["repositories"]), 17)
            names = {r["name"] for r in catalog["repositories"]}
            self.assertTrue({"vcss", "mhwcode", "uvs", "mdo", "beady", "fossil-demo", "jj-demo"}.issubset(names))
            vcs_kinds = {r["vcs"] for r in catalog["repositories"]}
            self.assertTrue({"git", "fossil", "jj"}.issubset(vcs_kinds))
            for entry in catalog["repositories"]:
                self.assertIn("description", entry)
                self.assertIn("license", entry)
                self.assertIn("maintainer", entry)

            # Verify every same-origin descriptor passes strict host-matching validation
            validator = Draft202012Validator(feed_mod.SCHEMA)
            for desc_url in summary["strict_descriptors"]:
                rel = desc_url.removeprefix(base_url + "/")
                doc = json.loads((out_dir / rel).read_text(encoding="utf-8"))
                self.assertEqual(feed_mod.validate_doc(validator, doc, desc_url), [])

            # Verify every descriptor (including seeded GitHub repos) conforms to the JSON schema
            for desc_url in summary["descriptors"]:
                rel = desc_url.removeprefix(base_url + "/")
                doc = json.loads((out_dir / rel).read_text(encoding="utf-8"))
                self.assertEqual(list(validator.iter_errors(doc)), [])


if __name__ == "__main__":
    unittest.main()
