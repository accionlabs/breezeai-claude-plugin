# Readiness checklist for documents

What makes a document turn into an accurate graph. These are hints, not rules: documents that miss some
of them still build, just with less detail. `scripts/docs_plan.py check` gives a hint for the items marked
**(checked)**; the rest are for the user when improving a document.

## Content

| Item | Why | Good | Bad |
|---|---|---|---|
| One feature per document **(checked: size)** | Long documents lose values; under ~20k characters works well | A story or a spec section | A 40-page BRD in one file (split it by section) |
| Numbered acceptance criteria **(checked)** | Each criterion becomes a scenario or step | `1. Shares must total 100%; otherwise show "Shares must add up to 100%"` | "The nominee screen should work well" |
| Explicit values **(checked)** | Limits and times are kept only when written as numbers | `3 attempts`, `15 minutes`, `age ≥ 18`, `₹5,00,000` | "a few attempts", "soon", "adult" |
| Who does it | Each actor becomes a persona | "The POSP agent submits…", "The system sends…" | "It is submitted" |
| Concrete names **(checked)** | A pattern becomes a node named after it | `notification_dlq`, `report_daily_sales` | `dlq:<consumer>`, `rpt_*`, `TBD` |
| Tables with their columns **(checked)** | A table without columns is created empty | `` `policy_nominee(id, name, relationship, dob, share_percent)` `` or a column/type table | "store nominees in a table" |
| Services, queues, stores named | Each becomes an architecture node in the right layer | "Quote service publishes `quote.created` to SQS" | "the backend handles it" |
| Screens named (for design) | Each becomes a page / flow; without them design is still built from the scenarios, with more general pages | "Nominee step of the proposal form, with Add nominee button" | "a UI for nominees" |

## The set of documents

| Item | Why |
|---|---|
| No summary documents **(checked)** | Epics, READMEs, appendices and indexes repeat the stories and create duplicates; keep them as context only |
| No near-duplicates **(checked)** | Two versions of one document create two of every node |
| Foundation first (order) | Shared terms, roles and data model built first are reused by every later document |
| Cross-references by id | "See INS-705" lets later documents attach to the right nodes |

## Formats

Markdown and plain text work best (they are checked). PDF, Word, PowerPoint, Excel and images are
uploaded and read as they are, but not checked: convert them to Markdown first when you can.
