# skillsync

Check and sync `SKILL.md` agent skills across agent harnesses. Standard library only.

## Why

Agent harnesses read skills from different project folders:

| Harness | Project folders it reads |
|---|---|
| Claude Code | `.claude/skills/` |
| Codex | `.agents/skills/` |
| Cursor | `.agents/skills/`, `.cursor/skills/`, `.claude/skills/`, `.codex/skills/` |
| Copilot | `.github/skills/`, `.claude/skills/`, `.agents/skills/` |
| Gemini CLI | `.gemini/skills/`, `.agents/skills/` |

A skill that lives only in `.claude/skills/` is invisible to Codex and Gemini. A skill that lives only in `.agents/skills/` is invisible to Claude Code. `skillsync` shows you which harnesses can see each skill and fixes the gap.

## Quickstart

Requires Python 3. No packages to install.

```
git clone https://github.com/jnjolstad/agent-skill-portability.git
cd agent-skill-portability
python3 skillsync.py --help
```

Check a project that contains skills:

```
python3 skillsync.py check /path/to/project
```

Example output, from a project with one skill in each folder:

```
skill: api-helper
  .agents/skills/api-helper: ok
  visible to: codex, cursor, copilot, gemini
  not visible to: claude-code
skill: pdf-tools
  .claude/skills/pdf-tools: ok
  visible to: claude-code, cursor, copilot
  not visible to: codex, gemini

errors: 0
```

Preview the fix. This is a dry run and changes nothing:

```
python3 skillsync.py sync /path/to/project
```

Apply it:

```
python3 skillsync.py sync --apply /path/to/project
```

After that, `check` shows both skills visible to every harness.

## Commands

`check [ROOT] [--json]` validates every skill and shows which harnesses can see it. It exits 1 if any errors are found.

`sync [ROOT] [--apply] [--json]` makes `.agents/skills/` the main copy and links `.claude/skills/<name>` to it. It is a dry run unless you pass `--apply`. If any conflict is found, `--apply` changes nothing.

## What `check` validates

- `SKILL.md` exists, is UTF-8, and starts with a `---` frontmatter block.
- `name` is present, at most 64 characters, uses lowercase letters, digits and single hyphens, and matches the directory name.
- `description` is present and at most 1024 characters.
- Warning: `name` contains `claude` or `anthropic`, which claude.ai uploads reject.
- Error: `SKILL.md` is a directory, which usually means a nested-path mistake.
- Error: two copies of one skill in different folders have different contents.

## How `sync` handles conflicts

- A skill that exists only in `.claude/skills/` is copied to `.agents/skills/`, then linked back.
- Identical copies are linked. The duplicate directory is removed only after its contents are confirmed identical.
- Different copies are reported as conflicts and left untouched.
- Skills that fail validation are not linked.

## Pre-commit hook

Blocks a commit when a staged change to a `SKILL.md` leaves the project with a validation error. Commits that touch no `SKILL.md` skip the check.

Add to your project's `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/jnjolstad/agent-skill-portability
    rev: v0.1.0   # pin a tag or commit; branch names are not updated after install
    hooks:
      - id: skillsync-check
```

Then run `pre-commit install` once. Tested locally with pre-commit 4.7.0: a commit with a mismatched skill name was blocked, the fixed commit passed, and an unrelated commit was skipped. The `v0.1.0` tag doesn't exist yet; it will exist only after a release.

## Tests

```
python3 -m unittest test_skillsync.py
```

61 tests cover the frontmatter parser, each validation rule, discovery and visibility, the sync planner, applying changes, re-running sync, and CLI exit codes. Passes on Python 3.10, 3.12 and 3.14.

## Limits

- The folder list above comes from the agents' documentation as of 2026-11-29. I haven't verified it against running agents. If `check` says a harness can't see a skill, confirm that in the harness before you rely on it.
- Codex also reads parent folders up to the repo root. `check` looks only at the folder you give it.
- The frontmatter parser handles flat `key: value` fields and continuation lines. Nested YAML is not supported.

## License

MIT. See [LICENSE](LICENSE).
