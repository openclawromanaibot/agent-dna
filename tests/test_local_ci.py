"""Unit tests for pure functions in .github/scripts/local_ci.py."""
import importlib.util
import os
import unittest

spec = importlib.util.spec_from_file_location(
    "local_ci",
    os.path.join(os.path.dirname(__file__), "..", ".github", "scripts", "local_ci.py"),
)
local_ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(local_ci)


class TestNewItems(unittest.TestCase):
    """Regression detection logic."""

    def test_empty(self):
        self.assertEqual(local_ci.new_items([], []), [])

    def test_no_new(self):
        self.assertEqual(local_ci.new_items(["a", "b"], ["a", "b"]), [])

    def test_all_new(self):
        self.assertEqual(local_ci.new_items([], ["a", "b"]), ["a", "b"])

    def test_some_new(self):
        self.assertEqual(local_ci.new_items(["a"], ["a", "b", "c"]), ["b", "c"])

    def test_fixed_in_head_not_returned(self):
        # a was in base but not head — that's a fix, not a regression
        self.assertEqual(local_ci.new_items(["a", "b"], ["b"]), [])

    def test_whitespace_normalised(self):
        self.assertEqual(local_ci.new_items(["  a  "], ["a"]), [])

    def test_order_preserved(self):
        result = local_ci.new_items(["x"], ["b", "c", "a", "b"])
        self.assertEqual(result, ["b", "c", "a", "b"])


if __name__ == "__main__":
    unittest.main()
