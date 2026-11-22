"""The dictionary file is consistent, and the loader rejects broken dictionaries."""

import tempfile
import unittest
from pathlib import Path

from src_gen_lab.issues import DictionaryError
from src_gen_lab.loader import DICTIONARY_PATH, load_dictionary


class DictionaryTest(unittest.TestCase):
    def load_variant(self, old: str, new: str):
        text = DICTIONARY_PATH.read_text(encoding="utf-8")
        self.assertIn(old, text)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dictionary.yml"
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            return load_dictionary(path)

    def test_shipped_dictionary_loads(self):
        dictionary = load_dictionary()
        self.assertIn("node", dictionary.sections)
        self.assertIn("nodes", dictionary.identifier_keys)

    def test_repeated_key_is_rejected(self):
        with self.assertRaisesRegex(DictionaryError, "key 'cidr' is repeated"):
            self.load_variant("  cidr:\n", "  cidr:\n    kind: string\n  cidr:\n")

    def test_unknown_attribute_is_rejected(self):
        with self.assertRaisesRegex(DictionaryError, "unknown attributes: one_or_list"):
            self.load_variant("        type: node_type\n", "        type: node_type\n        one_or_list: true\n")

    def test_unknown_type_reference_is_rejected(self):
        with self.assertRaisesRegex(DictionaryError, "unknown type 'nope'"):
            self.load_variant("        type: node_type\n", "        type: nope\n")


if __name__ == "__main__":
    unittest.main()
