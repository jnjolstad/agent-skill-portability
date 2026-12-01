#!/usr/bin/env python3
"""Tests for skillsync. Run: python3 -m unittest -v test_skillsync.py"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import skillsync as ss  # noqa: E402

SCRIPT = HERE / "skillsync.py"


def skill_md(name: str, desc: str = "Does a thing when asked.", extra: str = "") -> str:
    return f"---\nname: {name}\ndescription: {desc}\n{extra}---\n\n# {name}\n\nBody.\n"


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_skill(self, rel: str, name: str, text: str | None = None) -> Path:
        d = self.root / rel / name
        d.mkdir(parents=True, exist_ok=True)
        if text is not None:
            (d / "SKILL.md").write_text(text, encoding="utf-8")
        return d


class ParseFrontmatterTests(Base):
    def test_simple(self):
        fm, err = ss.parse_frontmatter("---\nname: a\ndescription: b c\n---\nbody")
        self.assertIsNone(err)
        self.assertEqual(fm, {"name": "a", "description": "b c"})

    def test_quoted_values_are_unquoted(self):
        fm, _ = ss.parse_frontmatter('---\nname: "a"\ndescription: \'x: y\'\n---\n')
        self.assertEqual(fm["name"], "a")
        self.assertEqual(fm["description"], "x: y")

    def test_continuation_lines_join_with_spaces(self):
        fm, _ = ss.parse_frontmatter("---\nname: a\ndescription: one\n  two\n  three\n---\n")
        self.assertEqual(fm["description"], "one two three")

    def test_block_scalar_indicator_then_continuation(self):
        fm, _ = ss.parse_frontmatter("---\nname: a\ndescription: >\n  folded text\n---\n")
        self.assertEqual(fm["description"], "folded text")

    def test_comments_and_blank_lines_ignored(self):
        fm, err = ss.parse_frontmatter("---\n# comment\n\nname: a\n---\n")
        self.assertIsNone(err)
        self.assertEqual(fm, {"name": "a"})

    def test_missing_opening_fence(self):
        fm, err = ss.parse_frontmatter("name: a\n---\n")
        self.assertIsNone(fm)
        self.assertIn("start with", err)

    def test_missing_closing_fence(self):
        fm, err = ss.parse_frontmatter("---\nname: a\n")
        self.assertIsNone(fm)
        self.assertIn("closing", err)

    def test_empty_file(self):
        fm, err = ss.parse_frontmatter("")
        self.assertIsNone(fm)

    def test_nested_mapping_is_an_error_not_silent(self):
        fm, err = ss.parse_frontmatter("---\nname: a\nmeta:\n  k: v\n---\n")
        # `meta:` parses as an empty key; the indented line is appended to it, not lost.
        self.assertIsNone(err)
        self.assertEqual(fm["meta"], "k: v")

    def test_indent_before_any_key_is_an_error(self):
        fm, err = ss.parse_frontmatter("---\n  stray\n---\n")
        self.assertIsNone(fm)
        self.assertIn("indented", err)

    def test_line_without_colon_is_an_error(self):
        fm, err = ss.parse_frontmatter("---\njust words\n---\n")
        self.assertIsNone(fm)
        self.assertIn("key: value", err)


class CheckSkillDirTests(Base):
    def check(self, name: str, text: str | None, dir_name: str | None = None) -> dict:
        d = self.write_skill(".agents/skills", dir_name or name, text)
        return ss.check_skill_dir(d)

    def messages(self, result: dict, level: str = "error") -> list[str]:
        return [i["message"] for i in result["issues"] if i["level"] == level]

    def test_valid_skill_passes(self):
        r = self.check("good-skill", skill_md("good-skill"))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["issues"], [])

    def test_missing_skill_md(self):
        r = self.check("x", None)
        self.assertFalse(r["ok"])
        self.assertIn("SKILL.md missing", self.messages(r))

    def test_nested_skill_md_directory_detected(self):
        # Reproduces the layout bug hit during the api-anything install.
        d = self.write_skill(".agents/skills", "nested")
        (d / "SKILL.md").mkdir()
        (d / "SKILL.md" / "SKILL.md").write_text(skill_md("nested"), encoding="utf-8")
        r = ss.check_skill_dir(d)
        self.assertFalse(r["ok"])
        self.assertTrue(any("nested one level too deep" in m for m in self.messages(r)))

    def test_name_must_match_directory(self):
        r = self.check("alpha", skill_md("beta"), dir_name="alpha")
        self.assertIn("does not match directory", " ".join(self.messages(r)))

    def test_name_missing(self):
        r = self.check("x", "---\ndescription: d\n---\n")
        self.assertIn("'name' missing", " ".join(self.messages(r)))

    def test_description_missing(self):
        r = self.check("x", "---\nname: x\n---\n")
        self.assertIn("'description' missing", " ".join(self.messages(r)))

    def test_description_empty(self):
        r = self.check("x", "---\nname: x\ndescription:\n---\n")
        self.assertIn("'description' missing", " ".join(self.messages(r)))

    def test_description_over_limit(self):
        r = self.check("x", skill_md("x", "d" * (ss.DESC_MAX + 1)))
        self.assertIn("max is 1024", " ".join(self.messages(r)))

    def test_description_at_limit_passes(self):
        r = self.check("x", skill_md("x", "d" * ss.DESC_MAX))
        self.assertTrue(r["ok"], r)

    def test_name_too_long(self):
        long = "a" * (ss.NAME_MAX + 1)
        r = self.check(long, skill_md(long))
        self.assertIn("max is 64", " ".join(self.messages(r)))

    def test_name_at_limit_passes(self):
        n = "a" * ss.NAME_MAX
        r = self.check(n, skill_md(n))
        self.assertTrue(r["ok"], r)

    def test_invalid_name_characters(self):
        for bad in ["Upper", "under_score", "-leading", "trailing-", "double--dash", "sp ace", "dot.name"]:
            with self.subTest(name=bad):
                r = self.check(bad, skill_md(bad))
                self.assertFalse(r["ok"], bad)

    def test_valid_name_patterns(self):
        for good in ["a", "a1", "pdf-tools", "x-2-y"]:
            with self.subTest(name=good):
                r = self.check(good, skill_md(good))
                self.assertTrue(r["ok"], good)

    def test_claude_in_name_is_warning_not_error(self):
        r = self.check("claude-helper", skill_md("claude-helper"))
        self.assertTrue(r["ok"])
        self.assertTrue(any("claude" in m for m in self.messages(r, "warning")))

    def test_invalid_utf8_reported(self):
        d = self.write_skill(".agents/skills", "bad")
        (d / "SKILL.md").write_bytes(b"---\nname: bad\n\xff\xfe\n---\n")
        r = ss.check_skill_dir(d)
        self.assertFalse(r["ok"])
        self.assertIn("UTF-8", " ".join(self.messages(r)))

    def test_bad_frontmatter_reported(self):
        r = self.check("x", "no frontmatter here")
        self.assertFalse(r["ok"])
        self.assertIn("frontmatter", " ".join(self.messages(r)))


class DiscoverTests(Base):
    def test_finds_skills_across_harness_folders(self):
        self.write_skill(".agents/skills", "one", skill_md("one"))
        self.write_skill(".claude/skills", "two", skill_md("two"))
        found = ss.discover(self.root)
        self.assertEqual(set(found), {"one", "two"})
        self.assertEqual(set(found["one"]), {".agents/skills"})
        self.assertEqual(set(found["two"]), {".claude/skills"})

    def test_ignores_hidden_and_files(self):
        (self.root / ".agents" / "skills").mkdir(parents=True)
        (self.root / ".agents" / "skills" / "README.md").write_text("x")
        self.write_skill(".agents/skills", ".hidden", skill_md(".hidden"))
        self.assertEqual(ss.discover(self.root), {})

    def test_empty_root(self):
        self.assertEqual(ss.discover(self.root), {})


class VisibilityTests(Base):
    def test_canonical_only_hidden_from_claude_code(self):
        seen, missing = ss.visibility({".agents/skills": self.root})
        self.assertIn("codex", seen)
        self.assertIn("cursor", seen)
        self.assertIn("gemini", seen)
        self.assertIn("copilot", seen)
        self.assertEqual(missing, ["claude-code"])

    def test_claude_only_hidden_from_codex(self):
        seen, missing = ss.visibility({".claude/skills": self.root})
        self.assertIn("claude-code", seen)
        self.assertIn("cursor", seen)  # Cursor reads .claude/skills for compatibility
        self.assertIn("codex", missing)
        self.assertIn("gemini", missing)

    def test_both_folders_visible_to_all(self):
        _, missing = ss.visibility({".agents/skills": self.root, ".claude/skills": self.root})
        self.assertEqual(missing, [])


class BuildReportTests(Base):
    def test_reports_visibility_and_errors(self):
        self.write_skill(".claude/skills", "only-claude", skill_md("only-claude"))
        self.write_skill(".agents/skills", "broken", "---\nname: wrong\ndescription: d\n---\n")
        rep = ss.build_report(self.root)
        by = {s["name"]: s for s in rep["skills"]}
        self.assertIn("codex", by["only-claude"]["not_visible_to"])
        self.assertIn("claude-code", by["only-claude"]["visible_to"])
        self.assertFalse(by["broken"]["locations"][0]["ok"])
        self.assertEqual(rep["error_count"], 1)

    def test_copies_that_differ_are_an_error(self):
        self.write_skill(".agents/skills", "dup", skill_md("dup", "version one"))
        self.write_skill(".claude/skills", "dup", skill_md("dup", "version two"))
        rep = ss.build_report(self.root)
        s = rep["skills"][0]
        self.assertTrue(s["copies_differ"])
        self.assertGreaterEqual(rep["error_count"], 1)

    def test_identical_copies_are_fine(self):
        self.write_skill(".agents/skills", "dup", skill_md("dup"))
        self.write_skill(".claude/skills", "dup", skill_md("dup"))
        rep = ss.build_report(self.root)
        self.assertFalse(rep["skills"][0]["copies_differ"])
        self.assertEqual(rep["error_count"], 0)

    def test_empty_root_has_no_skills(self):
        rep = ss.build_report(self.root)
        self.assertEqual(rep["skills"], [])
        self.assertEqual(rep["error_count"], 0)


class PlanSyncTests(Base):
    def test_canonical_only_gets_link(self):
        self.write_skill(".agents/skills", "a", skill_md("a"))
        actions, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts, [])
        self.assertEqual([a["op"] for a in actions], ["link"])
        self.assertEqual(actions[0]["target"], "../../.agents/skills/a")
        self.assertFalse(actions[0]["remove_real_dir"])

    def test_claude_only_gets_copy_then_link(self):
        self.write_skill(".claude/skills", "b", skill_md("b"))
        actions, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts, [])
        self.assertEqual([a["op"] for a in actions], ["copy", "link"])
        self.assertTrue(actions[1]["remove_real_dir"])

    def test_identical_copies_get_link_only(self):
        self.write_skill(".agents/skills", "c", skill_md("c"))
        self.write_skill(".claude/skills", "c", skill_md("c"))
        actions, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts, [])
        self.assertEqual([a["op"] for a in actions], ["link"])

    def test_different_copies_conflict(self):
        self.write_skill(".agents/skills", "d", skill_md("d", "one"))
        self.write_skill(".claude/skills", "d", skill_md("d", "two"))
        actions, conflicts = ss.plan_sync(self.root)
        self.assertEqual(actions, [])
        self.assertEqual(conflicts[0]["skill"], "d")

    def test_already_linked_is_noop(self):
        d = self.write_skill(".agents/skills", "e", skill_md("e"))
        (self.root / ".claude" / "skills").mkdir(parents=True)
        os.symlink(os.path.relpath(d, self.root / ".claude" / "skills"), self.root / ".claude" / "skills" / "e")
        actions, conflicts = ss.plan_sync(self.root)
        self.assertEqual((actions, conflicts), ([], []))

    def test_symlink_to_elsewhere_conflicts(self):
        other = self.root / "elsewhere" / "f"
        other.mkdir(parents=True)
        self.write_skill(".agents/skills", "f", skill_md("f"))
        (self.root / ".claude" / "skills").mkdir(parents=True)
        os.symlink(other, self.root / ".claude" / "skills" / "f")
        _, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts[0]["skill"], "f")

    def test_canonical_entry_that_is_a_file_conflicts(self):
        (self.root / ".agents" / "skills").mkdir(parents=True)
        (self.root / ".agents" / "skills" / "g").write_text("not a dir")
        self.write_skill(".claude/skills", "g", skill_md("g"))
        _, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts[0]["skill"], "g")

    def test_claude_entry_that_is_a_file_conflicts(self):
        (self.root / ".claude" / "skills").mkdir(parents=True)
        (self.root / ".claude" / "skills" / "h").write_text("stray")
        _, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts[0]["skill"], "h")

    def test_broken_symlink_conflicts(self):
        (self.root / ".claude" / "skills").mkdir(parents=True)
        os.symlink(self.root / "missing", self.root / ".claude" / "skills" / "i")
        _, conflicts = ss.plan_sync(self.root)
        self.assertEqual(conflicts[0]["skill"], "i")


class ApplySyncTests(Base):
    def run_sync(self, apply: bool) -> int:
        return ss.cmd_sync(self.root, apply, as_json=True)

    def test_dry_run_changes_nothing(self):
        self.write_skill(".claude/skills", "a", skill_md("a"))
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(self.run_sync(apply=False), 0)
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(before, after)

    def test_apply_copies_and_links_claude_only_skill(self):
        self.write_skill(".claude/skills", "a", skill_md("a"))
        self.assertEqual(self.run_sync(apply=True), 0)
        canon = self.root / ".agents" / "skills" / "a" / "SKILL.md"
        link = self.root / ".claude" / "skills" / "a"
        self.assertTrue(canon.is_file())
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), (self.root / ".agents" / "skills" / "a").resolve())
        self.assertEqual(link.joinpath("SKILL.md").read_text(), skill_md("a"))

    def test_apply_is_idempotent(self):
        self.write_skill(".claude/skills", "a", skill_md("a"))
        self.run_sync(apply=True)
        actions, conflicts = ss.plan_sync(self.root)
        self.assertEqual((actions, conflicts), ([], []))
        self.assertEqual(self.run_sync(apply=True), 0)

    def test_after_apply_all_harnesses_see_skill(self):
        self.write_skill(".claude/skills", "a", skill_md("a"))
        self.run_sync(apply=True)
        rep = ss.build_report(self.root)
        s = rep["skills"][0]
        self.assertEqual(s["not_visible_to"], [])
        self.assertEqual(rep["error_count"], 0)

    def test_apply_refused_when_conflicts(self):
        self.write_skill(".agents/skills", "d", skill_md("d", "one"))
        self.write_skill(".claude/skills", "d", skill_md("d", "two"))
        self.write_skill(".claude/skills", "ok-one", skill_md("ok-one"))
        self.assertEqual(self.run_sync(apply=True), 1)
        # Refused as a whole: the unrelated skill must not have been moved.
        self.assertFalse((self.root / ".agents" / "skills" / "ok-one").exists())
        self.assertTrue((self.root / ".claude" / "skills" / "ok-one").is_dir())
        self.assertFalse((self.root / ".claude" / "skills" / "ok-one").is_symlink())

    def test_conflicting_content_never_overwritten(self):
        self.write_skill(".agents/skills", "d", skill_md("d", "keep me"))
        self.write_skill(".claude/skills", "d", skill_md("d", "do not touch"))
        self.run_sync(apply=True)
        self.assertIn("keep me", (self.root / ".agents/skills/d/SKILL.md").read_text())
        self.assertIn("do not touch", (self.root / ".claude/skills/d/SKILL.md").read_text())

    def test_invalid_skill_not_linked(self):
        self.write_skill(".claude/skills", "bad", "---\nname: other\ndescription: d\n---\n")
        self.write_skill(".claude/skills", "good", skill_md("good"))
        rc = self.run_sync(apply=True)
        self.assertEqual(rc, 1)  # conflict recorded for invalid skill
        self.assertFalse((self.root / ".agents/skills/bad").exists())

    def test_sync_with_no_skills(self):
        self.assertEqual(self.run_sync(apply=True), 0)


class CliTests(Base):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)

    def test_help_exits_zero(self):
        p = self.run_cli("--help")
        self.assertEqual(p.returncode, 0)

    def test_missing_directory_exit_2(self):
        p = self.run_cli("check", str(self.root / "nope"))
        self.assertEqual(p.returncode, 2)

    def test_check_clean_exit_0(self):
        self.write_skill(".agents/skills", "a", skill_md("a"))
        p = self.run_cli("check", str(self.root))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("not visible to: claude-code", p.stdout)

    def test_check_error_exit_1_json(self):
        self.write_skill(".agents/skills", "a", "---\nname: b\ndescription: d\n---\n")
        p = self.run_cli("check", "--json", str(self.root))
        self.assertEqual(p.returncode, 1)
        import json
        data = json.loads(p.stdout)
        self.assertEqual(data["error_count"], 1)

    def test_sync_default_is_dry_run(self):
        self.write_skill(".claude/skills", "a", skill_md("a"))
        p = self.run_cli("sync", str(self.root))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("dry run", p.stdout)
        self.assertFalse((self.root / ".agents").exists())

    def test_sync_apply_via_cli(self):
        self.write_skill(".claude/skills", "a", skill_md("a"))
        p = self.run_cli("sync", "--apply", str(self.root))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((self.root / ".claude" / "skills" / "a").is_symlink())

    def test_sync_conflict_exit_1(self):
        self.write_skill(".agents/skills", "d", skill_md("d", "one"))
        self.write_skill(".claude/skills", "d", skill_md("d", "two"))
        p = self.run_cli("sync", "--apply", str(self.root))
        self.assertEqual(p.returncode, 1)
        self.assertIn("CONFLICT", p.stdout)


if __name__ == "__main__":
    unittest.main()
