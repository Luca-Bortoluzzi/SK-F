"""Generator entry points used by the UI: validation from text and safe lab writing."""

import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from . import ROOT
from skf.generator.gen_lab import write_lab
from skf.generator.loader import default_dictionary
from skf.generator.parser import read_lab, read_lab_text

CONFIGS = ROOT / "configs"


class ReadLabTextTest(unittest.TestCase):
    def test_same_result_as_read_lab(self):
        source = CONFIGS / "dos_lab.yml"
        from_file, _ = read_lab(source)
        from_text, report = read_lab_text(source.read_text(encoding="utf-8"), source)
        self.assertTrue(report.valid)
        self.assertEqual(from_text.nodes.keys(), from_file.nodes.keys())
        self.assertEqual(from_text.nodes["server"].files, from_file.nodes["server"].files)

    def test_files_are_resolved_against_the_source_folder(self):
        text = (CONFIGS / "client-router-server.yml").read_text(encoding="utf-8")
        _, report = read_lab_text(text, Path(tempfile.gettempdir()) / "elsewhere" / "lab.yml")
        self.assertFalse(report.valid)
        self.assertTrue(any("folder 'server'" in issue.message for issue in report.errors))

    def test_errors_carry_paths_and_positions(self):
        _, report = read_lab_text("lab: {name: t}\nnodes:\n  h: {interfaces: [{network: a, ip: 10.0.0.300/24}]}\n",
                                  Path("ui.yml"))
        issue = report.errors[0]
        self.assertEqual(issue.path, ("nodes", "h", "interfaces", 0, "ip"))
        self.assertEqual(issue.position.line, 3)


class WriteLabTest(unittest.TestCase):
    def setUp(self):
        self.dictionary = default_dictionary()
        self.lab, _ = read_lab(CONFIGS / "Test1.yml", self.dictionary)

    def test_generated_lab_has_the_usual_permissions(self):
        # The lab is the staging folder renamed: it must not keep a private 0700 mode.
        with tempfile.TemporaryDirectory() as tmp:
            umask = os.umask(0)
            os.umask(umask)
            lab_dir = write_lab(self.lab, Path(tmp), False, [], self.dictionary)
            self.assertEqual(stat.S_IMODE(lab_dir.stat().st_mode), 0o777 & ~umask)

    def test_concurrent_generations_do_not_mix(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors = []

            def generate():
                try:
                    write_lab(self.lab, Path(tmp), True, [], self.dictionary)
                except Exception as exc:  # pragma: no cover - reported below
                    errors.append(exc)

            threads = [threading.Thread(target=generate) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            leftovers = [path.name for path in Path(tmp).iterdir() if path.name.endswith((".new", ".old"))]
            self.assertEqual(leftovers, [])
            self.assertTrue((Path(tmp) / "test" / "lab.conf").is_file())

    def test_failed_swap_keeps_the_previous_lab(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab_dir = write_lab(self.lab, Path(tmp), False, [], self.dictionary)
            (lab_dir / "marker").write_text("previous")
            real_rename = Path.rename

            def failing_rename(self, target):
                if str(self).endswith(".new"):
                    raise OSError("disk full")
                return real_rename(self, target)

            with mock.patch.object(Path, "rename", failing_rename), self.assertRaises(OSError):
                write_lab(self.lab, Path(tmp), True, [], self.dictionary)
            self.assertEqual((lab_dir / "marker").read_text(), "previous")
            leftovers = [path.name for path in Path(tmp).iterdir() if path.name.endswith((".new", ".old"))]
            self.assertEqual(leftovers, [])

    def test_existing_lab_needs_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_lab(self.lab, Path(tmp), False, [], self.dictionary)
            with self.assertRaises(FileExistsError):
                write_lab(self.lab, Path(tmp), False, [], self.dictionary)


if __name__ == "__main__":
    unittest.main()
