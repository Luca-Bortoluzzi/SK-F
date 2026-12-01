"""The example labs in configs/, and the feature labs in tests/labs/, generate
exactly the reference files in tests/golden/.

Compared files are those written by the translator: lab.conf, <node>.startup,
roles.conf, switches.conf and <node>/etc/frr/*. Files copied from a node's ``files`` folder
are the sources in configs/ and are not duplicated here.

After an intended change to the generated output, refresh the references with

    SKF_UPDATE_GOLDEN=1 python3 -m unittest tests.test_examples

and review the diff of tests/golden/ before committing it.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skf.generator.gen_lab import write_lab
from skf.generator.loader import default_dictionary
from skf.generator.parser import read_lab

from . import ROOT, TESTS

CONFIGS = ROOT / "configs"
GOLDEN = TESTS / "golden"
EXAMPLES = ("Test1", "multi-area", "multi_AS", "dos_lab", "mitigation", "client-router-server")
# Labs written to cover translator features, each verified in Katharà.
FEATURE_LABS = TESTS / "labs"


def lab_files() -> dict[str, Path]:
    labs = {name: CONFIGS / f"{name}.yml" for name in EXAMPLES}
    labs.update({path.stem: path for path in sorted(FEATURE_LABS.glob("*.yml"))})
    return labs


def generated_files(lab_dir: Path) -> dict[str, str]:
    """The translator's own files, by path relative to the lab folder."""
    files: dict[str, str] = {}
    for path in sorted(lab_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(lab_dir)
        own = (
            relative.name in ("lab.conf", "roles.conf", "switches.conf") and len(relative.parts) == 1
            or relative.suffix == ".startup" and len(relative.parts) == 1
            or relative.parts[1:3] == ("etc", "frr")
        )
        if own:
            files[relative.as_posix()] = path.read_text(encoding="utf-8")
    return files


class ExampleTest(unittest.TestCase):
    def test_examples(self):
        update = os.environ.get("SKF_UPDATE_GOLDEN") == "1"
        dictionary = default_dictionary()
        for name, source in lab_files().items():
            with self.subTest(example=name), tempfile.TemporaryDirectory() as tmp:
                lab, report = read_lab(source, dictionary)
                shown = "\n".join(report.format_issue(issue) for issue in report.issues)
                self.assertIsNotNone(lab, f"{name}.yml is not valid:\n{shown}")
                self.assertEqual(report.warnings, [], f"{name}.yml has warnings:\n{shown}")

                lab_dir = write_lab(lab, Path(tmp), False, list(lab.capture), dictionary)
                actual = generated_files(lab_dir)
                golden_dir = GOLDEN / name

                if update:
                    shutil.rmtree(golden_dir, ignore_errors=True)
                    for relative, text in actual.items():
                        target = golden_dir / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(text, encoding="utf-8")
                    continue

                expected = {
                    path.relative_to(golden_dir).as_posix(): path.read_text(encoding="utf-8")
                    for path in sorted(golden_dir.rglob("*"))
                    if path.is_file()
                }
                self.assertEqual(sorted(actual), sorted(expected), f"{name}: different set of generated files")
                for relative, text in expected.items():
                    self.assertEqual(actual[relative], text, f"{name}: {relative} differs from tests/golden/{name}")


if __name__ == "__main__":
    unittest.main()
