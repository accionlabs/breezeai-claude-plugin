# Update mode (used by /breeze:update-graph)

A flow agent runs in update mode when its inputs carry:

```
MODE:              update
EXISTING_SUBTREE:  <path>   # {"payload":{"personas":[...]}} from graph_index.py subtree — every node has its "id";
                            # persona / outcome ancestors carry "_context": true
WRITE:             no       # stop after Phase 7 (payload on disk); the update-graph skill dry-runs and writes it
```

Generate exactly as in a normal run (all phases, same rules, same validators), reading the code at the new
commit. Then, before Phase 6, turn the result into an EDIT of `EXISTING_SUBTREE` instead of a fresh tree:

1. **Match** each generated scenario / step / action to the existing node that describes the same thing (same
   behaviour, even if renamed or reworded). Matching is by meaning, not by exact name.
2. **Matched node** → keep its `id`. Put in it only the fields that changed (new name, corrected description,
   new apis[]); a node whose fields are all still right keeps only `id` + its name and `"_context": true`.
3. **New node** (behaviour that no existing node describes) → no `id`; it is created under its parent.
4. **Gone node** (an existing node whose behaviour no longer exists in the code at the new commit) → remove it from
   the tree and add `{"label": "<Step|Action|Scenario|Api>", "id": "<id>", "reason": "<what in the diff removed it>"}`
   to a root-level `"deletes"` list. Deleting a scenario or step deletes its children; list only the top one.
5. **Moved scenario** (now belongs to another outcome) → keep its `id`, place it under the new outcome as a
   `"_context": true` anchor (plus any changed fields), and add
   `{"op": "move", "label": "Scenario", "ref": "<id>", "links": [{"label": "Outcome", "refs": ["<new outcome id>"]}], "unlink": [{"label": "Outcome", "refs": ["<old outcome id>"]}]}`
   to a root-level `"extraOps"` list. (An `update` op never changes a node's parent; only `move` does.)
6. **Never** recreate a matched node without its `id` (it would lose its citations, design links and history) and
   never delete a node whose code you did not find removed: when unsure, keep it and say so in the summary.
7. Citations on changed and new nodes point at the files you read at the new commit. sync-nodes adds citations on
   update and never removes them: don't repeat one the node already has (`citationRefs` in the index's
   `nodes.json`, resolved in `citations.json`).
8. **Keep it small.** Include only the branches that change; untouched siblings may be left out. Anchors are the
   ancestors on the path to a change and need only `id`, the name field and `"_context": true` (no `apis`).
9. **New behaviour inside an existing step** → one new sibling action per new check / write / call (one operation
   per action), rather than widening an existing action's description.

Phase 6 validators run on the edited payload as usual: `validate.py` detects an update payload (ids,
`_context`, `deletes`) and checks only the changed and new nodes. Phase 7
writes it to `OUTPUT_PATH`. With `WRITE: no`, skip Phase 8 and return:

```
PLANNED · updated: <N> · created: <N> · deleted: <N> · moved: <N> · path: <OUTPUT_PATH>
```
