# Analysis skills — report mode and write mode

Shared contract for the per-layer analysis skills: `analyze-functional`, `analyze-design` and
`analyze-architecture`. `generate-spec` runs all three in report mode and merges their reports.

## Modes

| Mode | Default? | What it does | Writes |
|---|---|---|---|
| **report** | **Yes** | Analyses a requirement against one layer of the graph and returns a layer report. | **Nothing** — no graph writes, no Jira writes. |
| **write** | Only when asked | Report mode, then saves the planned nodes for that layer into the graph (and, where the skill supports it, posts to Jira). | Graph nodes; Jira only after a separate confirmation. |

**Write mode is explicit.** Enter it only when the invocation carries `--write`, or the user asks in so many
words to save, create or commit the result in the graph ("add this to the functional graph", "create the design
nodes"). A request to *analyse*, *check*, *review* or *refine* is report mode. When unsure, stay in report mode
and offer write mode at the end in one line.

**Why report is the default:** on a live system the graph describes what is built. Saving a requirement before it
ships makes planned work look like existing behaviour to every other skill and agent; KG Sync updates the graph
after the merge instead. Write mode is for greenfield and design-first work, where the graph *is* the spec.

## Layer report format

Every analysis skill ends report mode with this block, so `generate-spec` can merge them and a person can
read any one alone. Name the graph node behind every line; write "None" rather than dropping a section.

```
## <Layer> analysis — <requirement in one sentence>
Coverage:     <existing | partial | new> — <one line why>
Personas:     <Persona> (<existing | new | impacted>) …            (functional only)
Reuse:        - <node type> "<name>" — <what it already does for this requirement>
New work:     - <node type> "<name>" (<new | changed>) — <what>
Conflicts:    - <requirement says X> vs <node "<name>" says Y>
Gaps:         - <missing detail, missing anchor, missing infrastructure>
Dependencies: - <other node, service, team or contract this relies on>
Questions:    - <question for the product owner or architect>
```

## Rules for both modes

- Read-only tools only in report mode: searches, `Get_*` listings, `Search_Documents`, Jira *reads*.
- Never ask the clarification loop's questions *and* write in the same turn: finish the questions, show the
  report, then (write mode) ask for the go-ahead to write.
- When the layer is empty for the project (no design graph, no architecture graph), say so — "nothing found" is
  not "nothing affected".
- A *Coverage: new* or an empty *Reuse* needs evidence of absence: name the places searched, and confirm with an exact
  text listing, not only semantic search (see `../generate-spec/references/graph-search-playbook.md` §3).
