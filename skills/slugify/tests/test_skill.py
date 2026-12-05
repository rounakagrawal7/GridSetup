import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from slugify import run


class SlugifyTest(unittest.TestCase):
    def test_words_are_joined_with_single_hyphens(self):
        self.assertEqual(run("Hello   World"), "hello-world")

    def test_punctuation_is_removed_and_collapsed(self):
        self.assertEqual(run("  Hello, World! -- Again.  "), "hello-world-again")

    def test_empty_input_returns_empty_string(self):
        self.assertEqual(run(""), "")

    def test_punctuation_only_input_returns_empty_string(self):
        self.assertEqual(run("!!! ... ---"), "")

    def test_accents_are_folded_to_ascii(self):
        self.assertEqual(run("Café & Crème"), "cafe-creme")

    def test_non_string_input_is_rejected(self):
        with self.assertRaises(TypeError):
            run(None)


if __name__ == "__main__":
    unittest.main()
