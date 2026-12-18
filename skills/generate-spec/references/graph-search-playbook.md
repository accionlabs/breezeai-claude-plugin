# Graph search playbook

How to find out reliably whether something already exists in a Breeze project. The graph structure is the same for
every project type (SPA + services, Web Forms monolith, metadata-driven apps, mobile, greenfield); what differs is
which layers are populated and how well they are linked. These rules make "exists" and "not found" claims
trustworthy on all of them.

## 1. Know the project first (once per run)

| Check | Tool | Why it matters |
|---|---|---|
| Project context | `Call_Get_Project_Details_` → `metadata.projectContext` | Terminology and conventions. It wins over defaults. |
| Repositories | `Call_List_Repositories_` → name, status (`fileGraphStatus`), last sync / commit | A repo that is not `active`, or synced long ago, makes code "not found" meaningless for its area. |
| Personas | `Get_all_personas` (page past the first 10) | Human vs `System` / `External System` personas; which halves exist. |
| Design | `Get_Design_Nodes_By_Label(label="UserJourney", limit=1)` → `total` | No design graph → design reuse is *unknown*, not *none*. |
| Architecture | `Get_Architecture_Nodes_By_Label` per layer, `limit=1` → `total` | Empty layers; `DataLake` rows carry `schemaSummary` / `schemaTools`. |

Classify the project from this: **greenfield** (functional/design only, no code), **brownfield** (code onboarded;
functional graph derived from code), or **mixed**. Report the classification and any empty or stale layer at the top
of the report.

## 2. Search in the graph's words

- Turn each requirement intent into 2–4 search phrases. Use the requirement's words **and** the graph's vocabulary
  (persona, outcome and entity names from projectContext and from the first hits). Add code-style identifiers
  (`refund`, `RefundService`, `REFUND_LIMIT`). If the project's content or the requirement is in another language,
  search both languages.
- Semantic search (`Functional_Graph_Search`, `Design_Graph_Search`, `Architecture_Graph_Search`,
  `Code_Graph_Search`) returns the nearest top-K. It is good for *finding candidates* and weak at proving absence.

## 3. Confirm absence with an exact text search

Before writing "not found" for any capability, run an exact (case-insensitive substring) listing on the key terms:

| Layer | Exact listing |
|---|---|
| Functional | `Get_Functional_Nodes_By_Label` with `label` = `Scenario` / `Step` / `Action` and a `$containsi` filter on the name and on `description` (paged) |
| Design | `Get_Design_Nodes_By_Label` with a name filter (`Page`, `Component`, `Flow`); a Page also by URL with `filters={"routes": "/orders/:id"}` (exact pattern, `$contains` for a prefix) |
| Code | `Get_Code_Nodes_By_Label` on `Function` / `Class` names, `File` paths, and `Statement` text, **scoped by `codeOntologyId`** (statement text is not embedded, so semantic code search does not find logic, messages or comments; parsers from Aug 2026 also store comments as statements) |
| Data | `Get_DataLake_Schema_Nodes` per touched DataLake (the `schemaTools` hint gives the call) |

A "not found" claim lists the places searched ("searched: functional Scenario/Action names + descriptions, code
Function names and Statement text in repo X"). An empty search is evidence only for the places listed.

## 4. Follow the structure, not just the hits

- **Two halves of a user feature.** A human persona's Scenario covers the interaction. The matching `System` persona
  Scenario covers the processing. They join on the API contract (`HAS_API` url + method under the Actions). Check
  both: one half alone is *partly exists*.
- **Functional → design** is the only linked edge pair (`MAPS_TO` / `IMPLEMENTED_BY`). **Functional → code** goes
  through API urls (route ↔ `HAS_API` url), code citations on functional nodes (repo/path), and names.
- **Code call graph.** `CALLS` edges do not cross repositories and miss calls inside closures and through
  constructors (`new X()`). Across services, follow API urls, queue/topic names and shared table names instead.
- **Platforms.** Outcomes are unique per persona *and platform* (customer portal vs admin app). Match the platform
  the requirement targets.
- **Persona aliases.** The same role can appear under two names across apps ("Billing Clerk" / "Accounts Agent"):
  compare their actions before calling a persona new.
- **Noise.** Large codebases are dominated by data-model accessors. Prefer entry points (routes, handlers, jobs) and
  services when judging whether behaviour exists.

## 5. Presence verdicts

Give every capability in the requirement one verdict, with evidence:

| Verdict | Meaning | Evidence to cite |
|---|---|---|
| **Exists** | Functional node(s) and code that implements them (and design for UI work) | Scenario/Action names, route or function, page |
| **Partly exists** | Some actions, one half (UI without processing or the reverse), another persona or platform only | What is there, and what is missing |
| **In code, not documented** | Code implements it; the functional graph has nothing | Code path / function; note the graph gap |
| **Documented, not built** | Functional node exists; no implementing code found | Node name; places searched in code |
| **Not found** | No node and no code after the exact searches | The places searched |
| **Can't tell** | The layer that would hold it is empty, unsynced, or the repo is not onboarded | Which layer / repo |

"Documented, not built" and "In code, not documented" are both worth raising with the PO: the first may be a
leftover or planned work, the second is a gap in the graph.
