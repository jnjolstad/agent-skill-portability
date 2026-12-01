#!/usr/bin/env python3
"""skillsync: check and sync SKILL.md skills across agent harnesses.

Standard library only.

Canonical store: <root>/.agents/skills/<name>/SKILL.md
Claude Code reads <root>/.claude/skills/, so `sync` makes each skill
there a symlink into the canonical store.

Harness folder paths are taken from the docs reviewed on 2026-11-29 and
are not verified against running agents. Re-check them before relying on
`check` output.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
NAME_MAX = 64
DESC_MAX = 1024
CANONICAL = ".agents/skills"
CLAUDE_DIR = ".claude/skills"

# Project-level skill folders each harness reads.
AGENT_PATHS = {
    "claude-code": [".claude/skills"],
    "codex": [".agents/skills"],
    "cursor": [".agents/skills", ".cursor/skills", ".claude/skills", ".codex/skills"],
    "copilot": [".github/skills", ".claude/skills", ".agents/skills"],
    "gemini": [".gemini/skills", ".agents/skills"],
}

BLOCK_SCALARS = {">", "|", ">-", "|-"}


def parse_frontmatter(text: str) -> tuple[dict | None, str | None]:
    """Parse the leading YAML-style block into a flat dict of strings.

    Supports `key: value`, quoted values, and indented continuation lines
    (joined with spaces). Nested mappings and lists are not supported and
    are reported as errors, not silently dropped.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, "frontmatter must start with a '---' line"
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return None, "frontmatter has no closing '---' line"

    data: dict[str, str] = {}
    last: str | None = None
    for n, line in enumerate(lines[1:end], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] in " \t":
            if last is None:
                return None, f"line {n}: indented line before any key"
            data[last] = (data[last] + " " + line.strip()).strip()
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(.*)$", line)
        if not m:
            return None, f"line {n}: expected 'key: value'"
        key, val = m.group(1), m.group(2).strip()
        if val in BLOCK_SCALARS:
            val = ""
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        data[key] = val
        last = key
    return data, None


def check_skill_dir(skill_dir: Path) -> dict:
    """Validate one skill directory. Returns name, path, issues, ok."""
    issues: list[dict] = []

    def err(msg: str) -> None:
        issues.append({"level": "error", "message": msg})

    def warn(msg: str) -> None:
        issues.append({"level": "warning", "message": msg})

    dir_name = skill_dir.name
    if (skill_dir / "SKILL.md").is_dir():
        err("'SKILL.md' is a directory; the file is nested one level too deep")

    md = skill_dir / "SKILL.md"
    if not md.is_file():
        err("SKILL.md missing")
    else:
        try:
            text = md.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = None
            err("SKILL.md is not valid UTF-8")
        if text is not None:
            fm, problem = parse_frontmatter(text)
            if fm is None:
                err(f"frontmatter: {problem}")
            else:
                _check_fields(fm, dir_name, err, warn)

    return {
        "name": dir_name,
        "path": str(skill_dir),
        "issues": issues,
        "ok": not any(i["level"] == "error" for i in issues),
    }


def _check_fields(fm: dict, dir_name: str, err, warn) -> None:
    name = fm.get("name", "")
    if not name:
        err("frontmatter 'name' missing or empty")
    else:
        if len(name) > NAME_MAX:
            err(f"name is {len(name)} characters; max is {NAME_MAX}")
        if not NAME_RE.match(name):
            err(f"name '{name}' must be lowercase letters, digits and single hyphens")
        if name != dir_name:
            err(f"name '{name}' does not match directory '{dir_name}'")
        if "claude" in name or "anthropic" in name:
            warn("name contains 'claude' or 'anthropic'; claude.ai uploads reject these")

    desc = fm.get("description", "")
    if not desc:
        err("frontmatter 'description' missing or empty")
    elif len(desc) > DESC_MAX:
        err(f"description is {len(desc)} characters; max is {DESC_MAX}")


def discover(root: Path) -> dict[str, dict[str, Path]]:
    """Map skill name -> {relative harness folder: skill directory}."""
    found: dict[str, dict[str, Path]] = {}
    folders = sorted({p for paths in AGENT_PATHS.values() for p in paths})
    for rel in folders:
        base = root / rel
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.name.startswith(".") or not child.is_dir():
                continue
            found.setdefault(child.name, {})[rel] = child
    return found


def tree_files(d: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for p in sorted(d.rglob("*")):
        if p.is_file():
            out[p.relative_to(d).as_posix()] = p.read_bytes()
    return out


def same_tree(a: Path, b: Path) -> bool:
    return tree_files(a) == tree_files(b)


def visibility(dirs: dict[str, Path]) -> tuple[list[str], list[str]]:
    seen, missing = [], []
    for agent, paths in AGENT_PATHS.items():
        (seen if any(p in dirs for p in paths) else missing).append(agent)
    return seen, missing


def build_report(root: Path) -> dict:
    found = discover(root)
    skills = []
    error_count = 0
    for name in sorted(found):
        dirs = found[name]
        locations = []
        for rel in sorted(dirs):
            result = check_skill_dir(dirs[rel])
            result["location"] = rel
            error_count += sum(1 for i in result["issues"] if i["level"] == "error")
            locations.append(result)
        copies_differ = len(dirs) > 1 and not all(
            same_tree(next(iter(dirs.values())), d) for d in dirs.values()
        )
        seen, missing = visibility(dirs)
        skills.append({
            "name": name,
            "locations": locations,
            "copies_differ": copies_differ,
            "visible_to": seen,
            "not_visible_to": missing,
        })
        if copies_differ:
            error_count += 1
    return {"root": str(root), "skills": skills, "error_count": error_count}


def print_report_text(report: dict) -> None:
    if not report["skills"]:
        print("No skills found under", report["root"])
        return
    for s in report["skills"]:
        print(f"skill: {s['name']}")
        for loc in s["locations"]:
            status = "ok" if loc["ok"] else "FAILED"
            print(f"  {loc['location']}/{s['name']}: {status}")
            for issue in loc["issues"]:
                print(f"    {issue['level']}: {issue['message']}")
        if s["copies_differ"]:
            print("  error: copies in different folders have different contents")
        if s["visible_to"]:
            print("  visible to: " + ", ".join(s["visible_to"]))
        if s["not_visible_to"]:
            print("  not visible to: " + ", ".join(s["not_visible_to"]))
    print(f"\nerrors: {report['error_count']}")


def plan_sync(root: Path) -> tuple[list[dict], list[dict]]:
    """Return (actions, conflicts) that would make .claude/skills link to .agents/skills."""
    canon = root / CANONICAL
    claude = root / CLAUDE_DIR
    actions: list[dict] = []
    conflicts: list[dict] = []

    names: set[str] = set()
    if canon.is_dir():
        names |= {c.name for c in canon.iterdir() if not c.name.startswith(".")}
    if claude.is_dir():
        names |= {c.name for c in claude.iterdir() if not c.name.startswith(".")}

    def conflict(name: str, reason: str) -> None:
        conflicts.append({"skill": name, "reason": reason})

    for name in sorted(names):
        canon_dir = canon / name
        link = claude / name

        if canon_dir.exists() and not canon_dir.is_dir():
            conflict(name, f"{CANONICAL}/{name} exists but is not a directory")
            continue

        if link.is_symlink():
            if canon_dir.is_dir() and link.resolve() == canon_dir.resolve():
                continue
            conflict(name, f"{CLAUDE_DIR}/{name} is a symlink to something other than {CANONICAL}/{name}")
            continue

        if link.is_dir():
            if not canon_dir.exists():
                actions.append({"op": "copy", "skill": name, "src": str(link), "dst": str(canon_dir)})
                actions.append({"op": "link", "skill": name, "path": str(link),
                                "target": os.path.relpath(canon_dir, claude), "remove_real_dir": True})
            elif same_tree(link, canon_dir):
                actions.append({"op": "link", "skill": name, "path": str(link),
                                "target": os.path.relpath(canon_dir, claude), "remove_real_dir": True})
            else:
                conflict(name, f"{CLAUDE_DIR}/{name} and {CANONICAL}/{name} have different contents")
            continue

        if link.exists():
            conflict(name, f"{CLAUDE_DIR}/{name} exists but is not a directory")
            continue

        # Only in the canonical store: link it.
        actions.append({"op": "link", "skill": name, "path": str(link),
                        "target": os.path.relpath(canon_dir, claude), "remove_real_dir": False})

    return actions, conflicts


def apply_plan(root: Path, actions: list[dict]) -> None:
    (root / CANONICAL).mkdir(parents=True, exist_ok=True)
    (root / CLAUDE_DIR).mkdir(parents=True, exist_ok=True)
    for a in actions:
        if a["op"] == "copy":
            shutil.copytree(a["src"], a["dst"])
        elif a["op"] == "link":
            path = Path(a["path"])
            if a["remove_real_dir"] and path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            os.symlink(a["target"], path)


def cmd_check(root: Path, as_json: bool) -> int:
    report = build_report(root)
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print_report_text(report)
    return 1 if report["error_count"] else 0


def cmd_sync(root: Path, apply: bool, as_json: bool) -> int:
    actions, conflicts = plan_sync(root)
    # Do not link skills that fail validation.
    report = build_report(root)
    invalid = {s["name"] for s in report["skills"] if any(not loc["ok"] for loc in s["locations"])}
    for name in sorted(invalid):
        if not any(c["skill"] == name for c in conflicts):
            conflicts.append({"skill": name, "reason": "skill has validation errors; fix with `check` first"})
    actions = [a for a in actions if a["skill"] not in invalid]

    if apply and not conflicts:
        apply_plan(root, actions)
        status = "applied"
    elif apply:
        status = "refused: conflicts"
    else:
        status = "dry run"

    result = {"root": str(root), "status": status, "actions": actions, "conflicts": conflicts}
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        print(f"sync ({status}) in {root}")
        for a in actions:
            if a["op"] == "copy":
                print(f"  copy {a['src']} -> {a['dst']}")
            else:
                print(f"  link {a['path']} -> {a['target']}")
        for c in conflicts:
            print(f"  CONFLICT {c['skill']}: {c['reason']}")
        if not actions and not conflicts:
            print("  nothing to do")
        if not apply and actions and not conflicts:
            print("re-run with --apply to make these changes")
    if conflicts:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skillsync", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="validate skills and show which harnesses see them")
    c.add_argument("root", nargs="?", default=".")
    c.add_argument("--json", action="store_true")

    s = sub.add_parser("sync", help="make .claude/skills link to the canonical .agents/skills")
    s.add_argument("root", nargs="?", default=".")
    s.add_argument("--apply", action="store_true", help="make changes (default is a dry run)")
    s.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    if args.cmd == "check":
        return cmd_check(root, args.json)
    return cmd_sync(root, args.apply, args.json)


if __name__ == "__main__":
    sys.exit(main())
