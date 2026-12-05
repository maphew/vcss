import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import gen_repo_json as gen


class TestVcsDetectionAndNormalization(unittest.TestCase):
    def test_detect_fossil_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".fslckout").write_text("", encoding="utf-8")
            self.assertEqual(gen.detect_vcs(repo), "fossil")

    def test_detect_fossil_windows_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "_FOSSIL_").write_text("", encoding="utf-8")
            self.assertEqual(gen.detect_vcs(repo), "fossil")

    def test_detect_jj_before_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".jj").mkdir()
            (repo / ".git").mkdir()
            self.assertEqual(gen.detect_vcs(repo), "jj")

    def test_detect_git_and_mercurial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            git_repo = Path(tmp) / "g"
            hg_repo = Path(tmp) / "h"
            (git_repo / ".git").mkdir(parents=True)
            (hg_repo / ".hg").mkdir(parents=True)
            self.assertEqual(gen.detect_vcs(git_repo), "git")
            self.assertEqual(gen.detect_vcs(hg_repo), "mercurial")

    def test_detect_vcs_raises_when_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                gen.detect_vcs(Path(tmp))

    def test_normalize_name_and_infer_protocol(self) -> None:
        self.assertEqual(gen.normalize_name("My Cool_Repo!!"), "my-cool_repo")
        self.assertEqual(gen.normalize_name("a" * 80), "a" * 64)
        self.assertEqual(gen.normalize_name("@@@"), "repository")

        self.assertEqual(gen.infer_protocol("https://example.org/repo"), "https")
        self.assertEqual(gen.infer_protocol("fossil://example.org/repo"), "fossil")
        self.assertEqual(gen.infer_protocol("git@example.org:org/repo.git"), "ssh")


class TestBuildDescriptorAndCliOverrides(unittest.TestCase):
    def test_cli_overrides_and_mirrors_and_tags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "Upstream_Project"
            repo.mkdir()

            args = gen.parse_args(
                [
                    str(repo),
                    "--vcs",
                    "pijul",
                    "--name",
                    "custom-slug",
                    "--display-name",
                    "Custom Project",
                    "--description",
                    "SCM-agnostic test project.",
                    "--license",
                    "MIT",
                    "--authority-url",
                    "https://code.example.org/custom",
                    "--clone-url",
                    "https://code.example.org/custom",
                    "--mirror",
                    "export:https://mirror.example.org/custom.git",
                    "--tag",
                    "pijul, cli",
                    "--tag",
                    "cli",
                    "--maintainer-name",
                    "Pat Maintainer",
                    "--maintainer-email",
                    "pat@example.org",
                    "--maintainer-did",
                    "did:plc:abc123xyz",
                    "--release-tag",
                    "v0.2.0",
                    "--release-artifact",
                    "deadbeef1234567890",
                    "--release-date",
                    "2026-12-04T12:00:00Z",
                ]
            )

            with patch.object(gen, "run_cmd", return_value=None):
                doc = gen.build_descriptor(args)

            self.assertEqual(doc["version"], "1.0")
            self.assertEqual(doc["name"], "custom-slug")
            self.assertEqual(doc["vcs"], "pijul")
            self.assertEqual(doc["tags"], ["pijul", "cli"])
            self.assertEqual(
                doc["mirrors"],
                [{"type": "export", "url": "https://mirror.example.org/custom.git"}],
            )
            self.assertEqual(
                doc["maintainer"],
                {
                    "name": "Pat Maintainer",
                    "email": "pat@example.org",
                    "did": "did:plc:abc123xyz",
                },
            )
            self.assertEqual(
                doc["latest_release"],
                {
                    "tag": "v0.2.0",
                    "artifact": "deadbeef1234567890",
                    "date": "2026-12-04T12:00:00Z",
                },
            )


class TestErrorHandlingAndOutput(unittest.TestCase):
    def test_missing_directory_returns_exit_code_2(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = gen.main(
                [
                    "/nonexistent/path/to/repo",
                    "--vcs",
                    "git",
                    "--clone-url",
                    "https://example.org/r.git",
                    "--authority-url",
                    "https://example.org/r",
                ]
            )
        self.assertEqual(code, 2)

    def test_writes_valid_json_to_file_and_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "nested" / "repo.json"
            stdout_buf = io.StringIO()

            with redirect_stdout(stdout_buf):
                code = gen.main(
                    [
                        tmp,
                        "--vcs",
                        "fossil",
                        "--name",
                        "demo-repo",
                        "--authority-url",
                        "https://example.org/demo",
                        "--clone-url",
                        "https://example.org/demo",
                        "-o",
                        str(out_file),
                    ]
                )

            self.assertEqual(code, 0)
            self.assertEqual(stdout_buf.getvalue(), "")
            self.assertTrue(out_file.exists())

            parsed = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(parsed["name"], "demo-repo")
            self.assertEqual(parsed["vcs"], "fossil")


if __name__ == "__main__":
    unittest.main()
