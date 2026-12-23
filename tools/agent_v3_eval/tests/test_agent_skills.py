"""Keep the repository skills usable from both Codex and Claude Code.

Codex reads .agents/skills and Claude Code reads .claude/skills. The text lives
once, in .agents/skills. .claude/skills holds a pointer with the same name and
description. A symlink would need no pointer, but Git on Windows often checks it
out as a plain text file. Product rules stay in their own documents, and a skill
only cites them.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILLS = ROOT / ".agents" / "skills"
POINTERS = ROOT / ".claude" / "skills"
RULE_DOCUMENTS = (
    "docs/agent-v3/source/Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md",
    "docs/agent-v3/BL_AMENDMENTS.md",
    "docs/agent-v3/OWNER_SCOPE_AMENDMENT_2026-12-14.md",
)
RULE_ID = re.compile(
    r"\b(?:AP|AV|BK|BL|CH|CORE|DR|EX|HF|IN|KN|LT|MOD|MS|OD|PK|PU|RD|RS|SEM|ST|UX|VO|WA)-A?\d+[a-z]?\b"
)
LINKED_FILE = re.compile(r"\]\((?!https?://|#)([^)\s]+)\)")
NEIGHBOR = re.compile(r"`(\.\./[\w-]+\.txt|[a-z][a-z-]*\.md)`")
AMENDMENT = re.compile(r"\bBL-A\d+\b")
REPOSITORY_PATH = re.compile(r"`((?:\.agents|\.github|backend|docs|tools)/[\w./-]+)`")


def names(folder: Path) -> set[str]:
    return {path.parent.name for path in folder.glob("*/SKILL.md")}


def documents() -> list[Path]:
    """Every skill and the files beside it."""
    return sorted(SKILLS.glob("*/*.md"))


def header(path: Path) -> str:
    """The name and description block at the top of a skill."""
    return path.read_text(encoding="utf-8").split("---\n")[1]


class AgentSkillsTests(unittest.TestCase):
    def test_every_skill_has_one_matching_pointer(self):
        self.assertTrue(names(SKILLS))
        self.assertEqual(names(SKILLS), names(POINTERS))
        for name in sorted(names(SKILLS)):
            with self.subTest(skill=name):
                skill, pointer = SKILLS / name / "SKILL.md", POINTERS / name / "SKILL.md"
                self.assertTrue(header(skill).startswith(f"name: {name}\ndescription: "))
                self.assertEqual(header(skill), header(pointer))
                (target,) = re.findall(r"\]\((.+?)\)", pointer.read_text(encoding="utf-8"))
                self.assertEqual((pointer.parent / target).resolve(), skill)

    def test_agents_md_names_every_skill(self):
        guide = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual([], [name for name in sorted(names(SKILLS)) if name not in guide])

    def test_every_repository_path_in_a_skill_exists(self):
        for document in documents():
            for path in REPOSITORY_PATH.findall(document.read_text(encoding="utf-8")):
                with self.subTest(document=document, path=path):
                    self.assertTrue((ROOT / path).exists())

    def test_every_rule_a_skill_cites_exists(self):
        rules = "\n".join((ROOT / path).read_text(encoding="utf-8") for path in RULE_DOCUMENTS)
        for document in documents():
            for rule in RULE_ID.findall(document.read_text(encoding="utf-8")):
                with self.subTest(document=document, rule=rule):
                    self.assertTrue(re.search(rf"\b{rule}\b", rules))

    def test_a_skill_never_points_to_a_file_that_is_missing(self):
        for document in documents():
            text = document.read_text(encoding="utf-8")
            self.assertNotIn("superpowers:", text, "Name a skill that this repository has")
            for file in LINKED_FILE.findall(text) + NEIGHBOR.findall(text):
                with self.subTest(document=document, file=file):
                    self.assertTrue((document.parent / file).exists())

    def test_skills_hold_text_and_nothing_that_runs(self):
        for folder in (SKILLS, POINTERS):
            files = [path for path in folder.rglob("*") if path.is_file()]
            self.assertEqual([], [path for path in files if path.suffix not in (".md", ".txt", ".yaml")])

    def test_the_rule_map_names_every_owner_amendment(self):
        rules = "\n".join((ROOT / path).read_text(encoding="utf-8") for path in RULE_DOCUMENTS)
        rule_map = (SKILLS / "linka-agent-rules" / "SKILL.md").read_text(encoding="utf-8")
        missing = set(AMENDMENT.findall(rules)) - set(AMENDMENT.findall(rule_map))
        self.assertFalse(missing, "Add the new decision to the map in linka-agent-rules")


if __name__ == "__main__":
    unittest.main()
