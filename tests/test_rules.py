"""One small lab per validator rule (tests/rules/*.yml).

Each file starts with one or more header lines

    # expect: error: <text the message must contain>
    # expect: warning: <text the message must contain>
    # expect: valid

Every expected message must be reported, and every error reported must be
one of the expected ones: a rule that stops firing, or a new error that
appears on a lab, makes the test fail.
"""

import re
import unittest
from pathlib import Path

from skf.generator.parser import read_lab

from . import TESTS

RULES = TESTS / "rules"
EXPECT = re.compile(r"^#\s*expect:\s*(?:(error|warning):\s*(.+?)|(valid))\s*$")


def expectations(path: Path) -> list[tuple[str, str]]:
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = EXPECT.match(line)
        if match:
            found.append(("valid", "") if match.group(3) else (match.group(1), match.group(2)))
    return found


class RuleTest(unittest.TestCase):
    def test_rule_files_exist(self):
        self.assertTrue(list(RULES.glob("*.yml")), f"no rule files in {RULES}")

    def test_each_rule(self):
        for path in sorted(RULES.glob("*.yml")):
            with self.subTest(rule=path.stem):
                expected = expectations(path)
                self.assertTrue(expected, f"{path.name} has no '# expect:' header")
                _, report = read_lab(path)
                issues = [(issue.severity, issue.message) for issue in report.issues]
                shown = "\n".join(report.format_issue(issue) for issue in report.issues)

                if expected == [("valid", "")]:
                    self.assertTrue(report.valid, f"{path.name} should be valid:\n{shown}")
                    continue

                for severity, text in expected:
                    self.assertTrue(
                        any(s == severity and text in m for s, m in issues),
                        f"{path.name}: expected {severity} containing {text!r}, got:\n{shown}",
                    )
                for severity, message in issues:
                    if severity == "error":
                        self.assertTrue(
                            any(s == "error" and text in message for s, text in expected),
                            f"{path.name}: unexpected error {message!r}",
                        )


if __name__ == "__main__":
    unittest.main()
