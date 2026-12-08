---
name: update-functional-from-diff
description: >
  Deprecated alias of /breeze:update-graph (kept for one release). Updates the functional graph from a git diff
  between two commits. Use /breeze:update-graph --from <base>..<head> --ontologies functional instead.
argument-hint: "<prev-commit-id> <current-commit-id>"
---

This skill is replaced by **`/breeze:update-graph`**, which updates any of the functional, design, architecture
and schema graphs from merged PRs or a commit range through sync-nodes (ids kept, deletes and moves in one
transaction, no duplicates).

Run it with the user's arguments mapped as:

```
/breeze:update-graph --from <prev-commit-id>..<current-commit-id> --ontologies functional [--repo <path>] [--project …]
```

- `--functional-only` → `--ontologies functional`; `--design-only` → `--ontologies design`.
- `--ui-only` / `--backend-only` / `--scope <path>` → pass `--repo` for the matching checkout (or monorepo
  app path); update-graph only touches entry points whose files changed.

Tell the user once that this command is deprecated and will be removed in the next release, then follow
`skills/update-graph/SKILL.md`.
