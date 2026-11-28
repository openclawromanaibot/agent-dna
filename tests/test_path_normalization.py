"""Regression tests for cross-platform repository path handling."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "gate", ROOT / ".github" / "scripts" / "gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class TestNormalizeRepoPath(unittest.TestCase):
    def test_windows_separators_normalize_to_posix(self):
        self.assertEqual(
            gate.normalizeRepoPath(r"common\\instructions\\x.md"),
            "common/instructions/x.md",
        )
        self.assertEqual(
            gate.normalizeRepoPath(r"common/mixed\\x.md"),
            "common/mixed/x.md",
        )

    def test_allowed_paths_are_platform_independent(self):
        for path in (
            r"common\\instructions\\x.md",
            r"hermes\\L0-local.md",
            r"tests\\test_path_normalization.py",
        ):
            with self.subTest(path=path):
                self.assertIsNone(gate.checkPath(path), path)

    def test_windows_traversal_and_absolute_paths_are_rejected(self):
        for path in (
            r"..\\L0-core.md",
            r"common\\..\\L0-core.md",
            r"common/..\\L0-core.md",
            r"common\\\\instructions\\x.md",
            r"C:\\repo\\L0-core.md",
            r"\\\\server\\share\\L0-core.md",
            r"\\\\?\\C:\\repo\\L0-core.md",
        ):
            with self.subTest(path=path):
                self.assertIsNotNone(gate.checkPath(path), path)

    def test_fixture_path_classification_is_platform_independent(self):
        self.assertEqual(
            gate.scanLine(r"tests\\fixture.py", "192.168.1.5"),
            [],
        )
        self.assertIn(
            "ipv4 address",
            gate.scanLine(r"common\\instructions\\x.md", "192.168.1.5"),
        )

    def test_fixture_exemption_does_not_bypass_secret_scanning(self):
        token = "gh" + "p_" + "A" * 36
        self.assertIn(
            "github token",
            gate.scanLine(r"tests\\fixture.py", token),
        )


if __name__ == "__main__":
    unittest.main()
