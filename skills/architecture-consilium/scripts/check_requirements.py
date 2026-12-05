#!/usr/bin/env python3
"""Compare the requirements table of a specification with the frozen
requirements it started from. Reads two Markdown files and changes nothing.
Standard library only.

Exit 0: every frozen requirement stands in the specification under its own ID,
        with its words and its level, or its row cites the user's decision.
Exit 1: a requirement is missing, reworded or no longer a must, and its row
        cites no such decision.
Exit 2: nothing was compared: a file or its requirements table is not usable.
"""
import os
import re
import sys

USAGE = """usage: check_requirements.py FROZEN SPEC
  FROZEN  the requirements as the user approved them: the frozen package in
          force, or RESEARCH.md where no package was frozen
  SPEC    the specification
example:  python3 check_requirements.py package-v2.md SPEC.md"""
SHAPE = """It reads the tables under a heading that contains "Requirements" whose
first column is "ID" and which have a "Statement" or "Requirement" column:
  ## Requirements
  | ID | Statement | Must or preference | ... |
  | --- | --- | --- | --- |
  | R1 | The requirement, in its own words | Must | ... |
This is about the shape of the document, not its content. Give the table that
shape and run the same command again."""
ID = re.compile(r"([A-Z][A-Z_-]{0,7})?\d+(\.\d+)*[A-Z]?")
DECISION = re.compile(r"(?i)\b(?:user|owner)\W{0,2}s?\s+decision\s+(?:of|on|from|dated)\s+"
                      r"(20\d\d-\d\d-\d\d)")
RULE = re.compile(r":?-+:?")


def words(cell):
    """A header or level cell as lower-case words."""
    return " ".join(re.findall(r"[a-z]+", cell.lower()))


def literal(cell):
    """A statement as compared: markup, quotes and spacing go, the rest stays."""
    cell = re.sub(r"<br\s*/?>", " ", cell).replace("\\|", "|")
    cell = re.sub(r"[`*\"'\u2018\u2019\u201c\u201d\u00ab\u00bb]", "", cell)
    cell = re.sub(r"[\u2010-\u2015\u2212]", "-", cell)
    return re.sub(r"\s+", " ", cell).strip(" .")


def tables(text):
    """(heading, header cells, [(line number, cells)]) per table outside code."""
    heading, fenced, block, found = "", False, [], []
    for number, line in enumerate(text.splitlines() + [""], 1):
        line = line.strip()
        if line.startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and line.startswith("|"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip("|"))]
            block.append((number, cells))
            continue
        if len(block) > 1:
            ruled = all(RULE.fullmatch(c) for c in block[1][1])
            found.append((heading, block[0][1], block[2 if ruled else 1:]))
        block = []
        if not fenced and line.startswith("#"):
            heading = line.lstrip("#").strip()
    return found


def requirements(text):
    """{ID: [{text, must, line, row}, ...]} from the requirements tables."""
    found = {}
    for heading, header, body in tables(text):
        names = [words(c) for c in header]
        said = next((i for i, n in enumerate(names)
                     if i and ("statement" in n or "requirement" in n)), None)
        if said is None or names[0] != "id" or "requirement" not in heading.lower():
            continue
        level = next((i for i, n in enumerate(names) if "must" in n or "priority" in n), None)
        for number, cells in body:
            key = re.sub(r"[^A-Z0-9_.-]", "", cells[0].upper()).strip(".")
            if not ID.fullmatch(key) or len(cells) <= said or not literal(cells[said]):
                continue
            must = level is not None and level < len(cells) and words(cells[level])[:4] == "must"
            found.setdefault(key, []).append(
                {"text": cells[said], "line": number, "row": " | ".join(cells), "must": must})
    return found


def compare(frozen, spec, spec_name):
    """(lines to print, differences nobody decided, rows that cite a decision)."""
    out, open_, cited = [], 0, 0
    for key, (want, *_) in frozen.items():
        if key not in spec:
            open_ += 1
            out += ["MISSING %s: no row with this ID in %s" % (key, spec_name),
                    "  frozen: " + want["text"]]
        differs = False
        for have in spec.get(key, []):
            reworded = literal(want["text"]) != literal(have["text"])
            weakened = want["must"] and not have["must"]
            if not (reworded or weakened):
                continue
            decision = DECISION.search(have["row"])
            cited += bool(decision)
            differs = differs or not decision
            what = " and ".join(["the words differ"] * reworded
                                + ["a must is no longer marked as a must"] * weakened)
            out.append("%s %s (%s:%d): %s%s" % (
                "CHANGED" if decision else "REWORDED" if reworded else "WEAKENED", key,
                spec_name, have["line"], what,
                "; the row cites the user's decision of %s" % decision.group(1)
                if decision else ""))
            if reworded:
                out += ["  frozen: " + want["text"], "  spec:   " + have["text"]]
        open_ += differs
    return out, open_, cited


def main(argv):
    if len(argv) != 2 or argv[0] in ("-h", "--help"):
        print(USAGE, file=sys.stderr)
        return 2
    loaded = []
    for path in argv:
        try:
            with open(path, encoding="utf-8") as handle:
                found = requirements(handle.read())
        except (OSError, UnicodeDecodeError) as error:
            print("Nothing was compared: cannot read %s (%s).\n%s" % (path, error, USAGE),
                  file=sys.stderr)
            return 2
        if not found:
            print("Nothing was compared: no requirement rows found in %s.\n%s" % (path, SHAPE),
                  file=sys.stderr)
            return 2
        loaded.append(found)
    frozen, spec = loaded
    twice = ["%s (lines %s)" % (key, ", ".join(str(r["line"]) for r in rows))
             for key, rows in frozen.items() if len(rows) > 1]
    if twice:
        print("Nothing was compared: %s gives one ID to several requirements: %s.\nGive each "
              "its own ID there and run the same command again." % (argv[0], "; ".join(twice)),
              file=sys.stderr)
        return 2
    spec_name = os.path.basename(argv[1])
    out, open_, cited = compare(frozen, spec, spec_name)
    print("".join(line + "\n" for line in out), end="")
    if open_:
        print("%d of %d frozen requirements differ in %s, and their rows cite no decision of "
              "the user.\nNext: restore each one from the frozen text: its words and its "
              "level, in one row under its own ID.\nIf it should change, that is the user's "
              "decision: ask, then write \"changed by the user's decision of YYYY-MM-DD\" in "
              "its row.\nThen run the same command again." % (open_, len(frozen), spec_name))
        return 1
    print("All %d frozen requirements stand in %s with their words and level%s.\nThis compares "
          "the two tables only: whether the design meets a requirement is yours to judge."
          % (len(frozen), spec_name,
             ", except %d marked CHANGED: check each cited decision against the record and "
             "name it in the report" % cited if cited else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
