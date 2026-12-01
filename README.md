# skillsync

Check and sync `SKILL.md` agent skills across harnesses. Standard library only, Python 3.10+.

## Why

Harnesses read skills from different project folders. Claude Code reads `.claude/skills/`. Codex, Cursor, Copilot and Gemini read `.agents/skills/`. A skill in only one of them is invisible to the others.

## Commands

```
python3 skillsync.py check [ROOT] [--json]
python3 skillsync.py sync  [ROOT] [--apply] [--json]
```

`check` validates every skill and shows which harnesses can see it. It exits 1 on errors.

`sync` makes `.agents/skills/` the canonical store and links `.claude/skills/<name>` to it. It is a dry run unless `--apply` is given. It never overwrites differing content. If any conflict exists, `--apply` changes nothing.

## What `check` validates

- `SKILL.md` exists, is UTF-8, and has a `---` frontmatter block.
- `name` is present, at most 64 characters, lowercase letters, digits and single hyphens, and equal to the directory name.
- `description` is present and at most 1024 characters.
- Warning: `name` contains `claude` or `anthropic`, which claude.ai uploads reject.
- Error: `SKILL.md` is a directory (a nested-path mistake).
- Error: copies of the same skill in different folders have different contents.

## Tests

```
python3 -m unittest test_skillsync.py
```

61 tests cover the frontmatter parser, every validation rule, discovery and visibility, the sync planner (copy, link, conflicts, broken links), apply, idempotency, and the CLI exit codes. A mutation check broke six key behaviors one at a time, and the suite caught each one.

## Limits

- Harness folder paths come from docs I read on 2026-11-29. They are not verified against running agents. Re-check them before relying on the `visible to` output.
- Codex also reads from the working folder up to the repo root. `check` looks only at the root you give it.
- The frontmatter parser handles flat `key: value` fields and continuation lines. Nested YAML is not supported. Such fields come out as text, not as structure.
- `sync` moves no skill that fails validation. It does not delete anything except a real `.claude/skills/<name>` directory whose content is identical to the canonical copy.
- Output says "applied" even when there was nothing to do.
