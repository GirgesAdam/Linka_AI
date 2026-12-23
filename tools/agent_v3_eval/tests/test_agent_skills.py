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
AMENDMENT = re.compile(r"\bBL-A\d+\b")
REPOSITORY_PATH = re.compile(r"`((?:\.agents|\.github|backend|docs|tools)/[\w./-]+)`")


def names(folder: Path) -> set[str]:
    return {path.parent.name for path in folder.glob("*/SKILL.md")}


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

    def test_every_repository_path_in_a_skill_exists(self):
        for name in sorted(names(SKILLS)):
            text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
            for path in REPOSITORY_PATH.findall(text):
                with self.subTest(skill=name, path=path):
                    self.assertTrue((ROOT / path).exists())

    def test_every_rule_a_skill_cites_exists(self):
        documents = "\n".join((ROOT / path).read_text(encoding="utf-8") for path in RULE_DOCUMENTS)
        for name in sorted(names(SKILLS)):
            text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
            for rule in RULE_ID.findall(text):
                with self.subTest(skill=name, rule=rule):
                    self.assertTrue(re.search(rf"\b{rule}\b", documents))

    def test_the_rule_map_names_every_owner_amendment(self):
        documents = "\n".join((ROOT / path).read_text(encoding="utf-8") for path in RULE_DOCUMENTS)
        rule_map = (SKILLS / "linka-agent-rules" / "SKILL.md").read_text(encoding="utf-8")
        missing = set(AMENDMENT.findall(documents)) - set(AMENDMENT.findall(rule_map))
        self.assertFalse(missing, "Add the new decision to the map in linka-agent-rules")


if __name__ == "__main__":
    unittest.main()
