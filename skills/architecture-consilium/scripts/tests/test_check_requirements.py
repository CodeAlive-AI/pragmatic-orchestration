import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "check_requirements.py"))
ASSETS = os.path.join(os.path.dirname(os.path.dirname(SCRIPT)), "assets")

FROZEN = """# Research

## 4. Requirements

| ID | Statement, in the user's words | What it is for | Must or preference | Set by |
| --- | --- | --- | --- | --- |
| R1 | Ship on macOS first, then Windows and Linux. | All three | Must | User |
| R2 | No manual code review. | Agents work alone | Must | User |
| R3 | Prefer a single repository. | Simplicity | Preference | User |

Scenarios the design is judged on:

| ID | Event | Bound |
| --- | --- | --- |
| S1 | crash mid-save | no loss |
"""
HEAD = """# Specification

```text
| R9 | a row inside a code block is not a requirement | Must |
```

## 2. Requirements and invariants

| ID | Requirement or invariant, as frozen | Must or preference | Acceptance criterion | Met in |
| --- | --- | --- | --- | --- |
"""
R1 = "| R1 | Ship on macOS first, then Windows and Linux. | Must | Three builds | Section 6 |"
R2 = "| R2 | No manual code review. | Must | The gate passes | Section 8 |"
R3 = "| R3 | Prefer a single repository. | Preference | One repository | Section 3 |"
TAIL = """
## 9. Assumptions

| ID | Assumption or unknown | If false |
| --- | --- | --- |
| A1 | The disk is local | Locks fail |
"""


class CheckRequirements(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def path(self, name, text):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_script(self, *rows, frozen=FROZEN, spec=None):
        spec = HEAD + "\n".join(rows) + "\n" + TAIL if spec is None else spec
        return subprocess.run(
            [sys.executable, SCRIPT, self.path("RESEARCH.md", frozen), self.path("SPEC.md", spec)],
            capture_output=True, text=True)

    def test_same_words_pass(self):
        result = self.run_script(R1, R2, R3, "| INV1 | One writer per file. | Must | x | S3 |")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All 3 frozen requirements", result.stdout)
        self.assertIn("two tables only", result.stdout)

    def test_markup_quotes_and_spacing_are_not_a_rewording(self):
        result = self.run_script(
            "| **R1** | \u201cShip on `macOS` first,  then Windows and Linux\u201d | **Must** | x | S6 |",
            "| `R2` | *No manual code review* | Must | x | S8 |", R3)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_operators_case_and_punctuation_are_compared(self):
        frozen = FROZEN.replace("No manual code review.", "Reject with -R if n >= 10; else keep.")
        for said in ("Reject with -R if n > 10; else keep.", "Reject with -r if n >= 10; else keep.",
                     "Reject with -R if n >= 10, else keep."):
            result = self.run_script(R1, "| R2 | %s | Must | x | S8 |" % said, R3, frozen=frozen)
            self.assertEqual(result.returncode, 1, said)
            self.assertIn("REWORDED R2", result.stdout)
        same = "| R2 | Reject with -R if n >= 10; else keep. | Must | x | S8 |"
        self.assertEqual(self.run_script(R1, same, R3, frozen=frozen).returncode, 0)

    def test_missing_requirement(self):
        result = self.run_script(R1, R2)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING R3", result.stdout)
        self.assertIn("frozen: Prefer a single repository.", result.stdout)
        self.assertIn("1 of 3 frozen requirements differ", result.stdout)
        self.assertIn("Next:", result.stdout)

    def test_weakened_wording_shows_both_texts(self):
        weak = "| R1 | Ship on macOS first, then Windows, then Linux (optional). | Must | x | S6 |"
        result = self.run_script(weak, R2, R3)
        self.assertEqual(result.returncode, 1)
        self.assertIn("REWORDED R1 (SPEC.md:11)", result.stdout)
        self.assertIn("frozen: Ship on macOS first, then Windows and Linux.", result.stdout)
        self.assertIn("spec:   Ship on macOS first, then Windows, then Linux (optional).",
                      result.stdout)

    def test_change_with_the_users_dated_decision_passes(self):
        changed = ("| R1 | Ship on macOS first, then Windows. | Must | x | changed by the "
                   "user's decision of 2026-12-05: Linux moves to the next release |")
        result = self.run_script(changed, R2, R3)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("CHANGED R1", result.stdout)
        self.assertIn("cites the user's decision of 2026-12-05", result.stdout)
        self.assertIn("except 1 marked CHANGED: check each cited decision", result.stdout)

    def test_a_date_or_a_decision_of_someone_else_does_not_count(self):
        for met in ("Section 6, 2026-12-05", "the design decision record of 2026-12-05",
                    "changed by the user's decision", "user decision pending as of 2026-12-05"):
            row = "| R1 | Ship on macOS first, then Windows. | Must | x | %s |" % met
            self.assertEqual(self.run_script(row, R2, R3).returncode, 1, met)

    def test_every_row_that_carries_an_id_is_compared(self):
        weak = "| R1 | Ship on macOS only. | Must | x | S6 |"
        for rows in ((R1, weak, R2, R3), (weak, R1, R2, R3)):
            result = self.run_script(*rows)
            self.assertEqual(result.returncode, 1, rows)
            self.assertIn("REWORDED R1", result.stdout)
            self.assertIn("1 of 3 frozen requirements differ", result.stdout)

    def test_requirements_in_two_tables_are_read_together(self):
        second = ("\n## 3. Quality requirements\n\n| ID | Requirement | Must or preference |\n"
                  "| --- | --- | --- |\n" + "| R3 | Prefer a single repository. | Preference |")
        result = self.run_script(R1, R2 + "\n" + second)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_must_that_is_no_longer_a_must(self):
        for level in ("Preference", "Optional", "Should", ""):
            result = self.run_script(R1, "| R2 | No manual code review. | %s | x | S8 |" % level, R3)
            self.assertEqual(result.returncode, 1, level)
            self.assertIn("WEAKENED R2", result.stdout)
        head = HEAD.replace(" | Must or preference", "").replace("| --- | --- | --- | --- | --- |",
                                                                 "| --- | --- | --- | --- |")
        rows = ["| R1 | Ship on macOS first, then Windows and Linux. | x | S6 |",
                "| R2 | No manual code review. | x | S8 |", "| R3 | Prefer a single repository. | x | S3 |"]
        result = self.run_script(spec=head + "\n".join(rows) + "\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("2 of 3 frozen requirements differ", result.stdout)

    def test_a_requirement_split_or_renumbered_counts_as_missing(self):
        result = self.run_script(
            "| R1a | Ship on macOS first. | Must | x | S6 |",
            "| R1b | Then Windows and Linux. | Must | x | S6 |", R2, R3)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING R1", result.stdout)

    def test_where_a_requirement_is_met_is_not_read(self):
        """The limit of the script: a row with its words and level passes."""
        row = "| R3 | Prefer a single repository. | Preference | none | dropped, approval pending |"
        self.assertEqual(self.run_script(R1, R2, row).returncode, 0)

    def test_ids_with_a_dot_are_not_merged(self):
        frozen = FROZEN.replace("| R2 |", "| R2.1 |")
        result = self.run_script(R1, "| R21 | No manual code review. | Must | x | S8 |", R3,
                                 frozen=frozen)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING R2.1", result.stdout)
        same = "| R2.1 | No manual code review. | Must | x | S8 |"
        self.assertEqual(self.run_script(R1, same, R3, frozen=frozen).returncode, 0)

    def test_one_id_for_two_frozen_requirements_stops_the_comparison(self):
        result = self.run_script(R1, R2, R3, frozen=FROZEN.replace("| R2 |", "| R1 |"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("gives one ID to several requirements: R1 (lines 7, 8)", result.stderr)

    def test_a_frozen_table_without_its_rule_line_keeps_its_first_row(self):
        frozen = FROZEN.replace("| --- | --- | --- | --- | --- |\n", "")
        result = self.run_script(R2, R3, frozen=frozen)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING R1", result.stdout)

    def test_a_table_outside_the_requirements_section_does_not_count(self):
        elsewhere = ("\n## Archived example\n\n| ID | Requirement | Must or preference |\n"
                     "| --- | --- | --- |\n| R3 | Prefer a single repository. | Preference |")
        result = self.run_script(R1, R2 + "\n" + elsewhere)
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING R3", result.stdout)

    def test_no_table_in_the_specification_is_a_shape_error(self):
        result = self.run_script(spec="# Specification\n\n## 2. Requirements\n\nProse only.\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Nothing was compared", result.stderr)
        self.assertIn("SPEC.md", result.stderr)
        self.assertIn("shape of the document", result.stderr)

    def test_empty_frozen_table_is_a_shape_error(self):
        with open(os.path.join(ASSETS, "research-template.md"), encoding="utf-8") as handle:
            result = self.run_script(R1, frozen=handle.read())
        self.assertEqual(result.returncode, 2)
        self.assertIn("RESEARCH.md", result.stderr)

    def test_usage_and_unreadable_file(self):
        result = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("example:", result.stderr)
        result = subprocess.run([sys.executable, SCRIPT, os.path.join(self.tmp, "absent.md"),
                                 os.path.join(self.tmp, "absent2.md")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("cannot read", result.stderr)

    def test_the_shipped_templates_have_the_shape_the_script_reads(self):
        row = "| R1 | Keep every save atomic. | so no file is lost | Must | User |"
        texts = []
        for name, filled in (("research-template.md", row),
                             ("spec-template.md", "| R1 | Keep every save atomic. | Must | x | S4 |")):
            with open(os.path.join(ASSETS, name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("| R1 | | | | |", text, name)
            texts.append(text.replace("| R1 | | | | |", filled))
        result = self.run_script(frozen=texts[0], spec=texts[1])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All 1 frozen requirements", result.stdout)
        for weak in ("| Keep every save atomic. | Preference |", "| Keep every save. | Must |"):
            spec = texts[1].replace("| Keep every save atomic. | Must |", weak)
            self.assertEqual(self.run_script(frozen=texts[0], spec=spec).returncode, 1, weak)


if __name__ == "__main__":
    unittest.main()
