# Architecture Ontology — generation reference

The Architecture Graph is a fixed 8-layer model under a single root `Architectural`
node. **Every component belongs to exactly one layer.** Never invent a 9th layer;
if something fits none, flag it for the user (Phase 6) rather than forcing it.

Canonical per-layer field samples are in `../analyze-architecture/references/guide.md`
(single source of truth for the node data model). This file is the
generation-focused companion: which layer, which fields, and the gotchas.

## The 8 layers

| # | Layer (`label`) | Level | Owns | Typical tech |
|---|---|---|---|---|
| 1 | `UserExperience` | 1 | Client-side **delivery modalities** — one node per channel | React, Next.js, mobile, CLI; HTTP/WS |
| 2 | `ApiGateway` | 2 | Routing, auth delegation, rate limiting, request shaping | Kong, NGINX, Envoy, AWS API GW |
| 3 | `ObservabilityMonitoring` | 6 | Metrics, traces, logs, alerting | Prometheus, Grafana, OpenTelemetry, Jaeger |
| 4 | `Agents` | 3 | AI / LLM workflows & orchestration | LangChain, CrewAI |
| 5 | `Services` | 3 | Domain + platform business logic | FastAPI, Spring Boot, Go, Express |
| 6 | `EventQueue` | 4 | Async messaging — **one node per broker**; its topics are `EventTopic` children | Kafka, RabbitMQ, SQS, SNS, EventBridge, Pub/Sub, Redis Streams |
| 7 | `DataLake` | 5 | Storage + analytics + AI-ML + vector search | Snowflake, Postgres, Pinecone, dbt, Spark |
| 8 | `Infrastructure` | 7 | Compute, network, deploy, scaling | Kubernetes, Docker, Terraform, VPC, CDN |

> The numbered list above follows the order the layers were specified. The
> **`level`** column is the data-flow level committed on each node (see
> "Layer levels" below) — it is NOT the same as the row number.

## Fields common to every layer

`architecturalId` (parent root id) · `projectUuid` · `name` · `level` ·
`category` · `technologies[]` · `pattern[]` · `protocols[]` · `description` ·
`emits_events` (bool) · `metrics[]` · `deployment` · `access_url` ·
`citation` (**mandatory** — spec ref or file hash) ·
`code_ontology_id` + `repositoryName` (**code-grounded mode only**, when the node maps to indexed code).

## Layer-specific fields

| Layer | Extra fields (beyond the common set) |
|---|---|
| **UserExperience** | `repository_url` |
| **ApiGateway** | `capabilities[]`, `auth_methods[]`, `rate_limit` |
| **Services** | `domain[]` |
| **Agents** | **`model_backend`**, **`tools_available[]`** |
| **EventQueue** | *(common set only)* — the broker. Its topics/queues are `EventTopic` nodes (below), not fields. |
| **DataLake** | **`type`** (Relational / Elastic / Non-Relational / Graph / Key-Value / Object Store — see SKILL Phase 4), **`model_type`** (relational / document / graph / warehouse / …), **`vector_db`** (engine name or "") |
| **ObservabilityMonitoring** | `pillers[]` (metrics/traces/logs), `alert_channels[]`, `self_monitored` (bool) |
| **Infrastructure** | `cloud_provider`, `regions[]`, `deployment_model`, `node_count`, `cpu_cores_total`, `storage_pb`, `scalability`, `backup_frequency` |

**Metadata priority:** prefer the fields above per layer first. Only add extra
metadata fields if the spec (or the user) explicitly provides them — do not
invent fields.

## Placement rules (resolve ambiguity here)

- **UserExperience is modality-level, not component-level.** One node per channel
  (web app, mobile app, voice, CLI, API client). Pages/components belong to the
  **Design Ontology**, not here. A typical product has 1–4 UX nodes total.
- **Services split into two sub-types** — *Custom Services* (Entity / Workflow /
  Integration, domain-specific) and *Platform Services* (cross-cutting: Auth,
  Search, Notifications, Logging, Audit).
- **Auth / Search / Notifications → `Services` (Platform Services)** — never
  `ApiGateway`, never `Infrastructure`.
- **AI agent / LLM workflow / assistant → `Agents`** — never `Services`. Set
  `model_backend` + `tools_available`.
- **ML training / dbt / Spark / feature store / vector DB → `DataLake`** — never
  `Services`. Set `model_type` + `vector_db`. This layer is broader than
  data-at-rest: "Data Lake, Analytics, AI/ML".
- **Message broker → `EventQueue`; each topic / queue / exchange / stream → `EventTopic`** under
  it. The producing/consuming logic lives in `Services`. One EventQueue per broker — never one
  per queue, and never a separate EventQueue for a dead-letter queue (see below).
- **No UX → DataLake direct calls; no reverse data flow** (Services calling UX).
  Flag boundary violations in the Phase 6 gate.

## Layer levels (data-flow order — commit `level` accordingly)

| `level` | Layer |
|---|---|
| 1 | UserExperience |
| 2 | ApiGateway |
| 3 | Services / Agents |
| 4 | EventQueue |
| 5 | DataLake |
| 6 | ObservabilityMonitoring |
| 7 | Infrastructure |

Commit order (parents/levels land consistently):
`UserExperience → ApiGateway → Services → Agents → EventQueue → DataLake → ObservabilityMonitoring → Infrastructure`.

## ⚠ The `label` gotcha

`Create_Architecture_Node` / `Update_Architecture_Node` take a `label` = the
**bare layer name**. The tool schema misleadingly documents `...Label`-suffixed
values; passing them returns a generic **400**.

```
✓ label: "DataLake"       → success
✗ label: "DataLakeLabel"  → 400 Bad Request
```

## The topic layer beneath EventQueue

An `EventQueue` is **one message broker** — Amazon SQS, a Kafka cluster, RabbitMQ, Amazon SNS, an
EventBridge bus, Google Pub/Sub, an Azure Service Bus namespace. Each topic / queue / exchange /
stream inside it is an `EventTopic` child, the way `DDLTable` sits under `DataLake`. The layer count
stays 8; `EventTopic` is not a layer.

- **One broker node per broker.** Reuse it for every queue in that broker. A second EventQueue only
  when the brokers are genuinely separate (another AWS account, another Kafka cluster).
- **Topic name is unique per EventQueue.** A topic cannot move to another queue through an update.
- **Deleting an EventQueue deletes its topics.**
- **Producers / consumers are not fields.** Name them in the topic `description`, and keep the
  Services nodes as today.
- **Dead-letter queues are topics.** A DLQ is an EventTopic with `role: "dead_letter"` in the same
  EventQueue; the main topic names it in `deadLetter`.
- EventTopic does **not** take the common layer fields (`level`, `category`, `technologies[]`, …) —
  only the fields below.

**R** required

| Field | Values / shape |
|---|---|
| `name` **R** | topic / queue / exchange / stream name as the broker knows it |
| `kind` **R** | `topic` \| `queue` \| `exchange` \| `stream` |
| `role` | `main` \| `dead_letter` \| `retry` \| `delay` |
| `description` | what flows through it, who produces and who consumes it |
| `format` | `json` \| `avro` \| `protobuf` \| `xml` \| `text` \| `binary` |
| `payloadStyle` | `data` (full message) \| `id` (just an id) \| `reference` (pointer, e.g. an S3 key) |
| `payload`, `headers` | `[{name, type, required?, description?}]` |
| `ordering` | `none` \| `fifo` \| `per_key` (`per_key` needs `partitionKey`) |
| `partitionKey`, `partitions` | key field name; partition / shard count (number) |
| `delivery` | `at_most_once` \| `at_least_once` \| `exactly_once` |
| `retentionHours` | number |
| `deadLetter` | name of a sibling topic in the same EventQueue |
| `routesTo` | `[{target, key?}]` — exchange bindings, fan-out subscriptions, rule targets |
| `options` | free key-value object for anything else (visibility timeout, max receive count, …) |

`payload`, `headers`, `routesTo` and `options` **replace the whole stored value on update** — send the
full list, not just the new item.

**Old flat shape.** Projects generated before EventTopic often hold one EventQueue per queue (including
"… dead-letter queue" nodes) and no broker node. Read both shapes. Do not convert an old project
automatically — that is for the project owner to decide. When adding topics to such a project, create
them under a broker node only if one exists; otherwise flag it and ask instead of mixing shapes.

## The schema layer beneath DataLake

A `DataLake` is **one physical database or store** — not a schema, not a logical
grouping. Two schema families hang beneath it, both first-class searchable nodes:

```
DataLake
├── HAS_TABLE     → DDLTable
│                   ├── HAS_COLUMN     → DDLColumn
│                   ├── HAS_CONSTRAINT → DDLConstraint
│                   ├── HAS_INDEX      → DDLIndex
│                   └── REFERENCES     → DDLTable      (FK edge, cross-table)
├── HAS_VIEW      → DDLView
├── HAS_PROCEDURE → DDLProcedure                        (procedure|function|trigger)
├── HAS_SEQUENCE  → DDLSequence
└── HAS_ES_INDEX  → ESIndex
                    ├── HAS_FIELD → ESField ──HAS_SUB_FIELD→ ESField
                    └── HAS_ALIAS → ESAlias
```

Every schema node carries `projectUuid` + `dbOntologyId` (the owning DataLake id).
Table children also carry `tableId`; ES children carry `indexId`.

**R** required · *O* optional · ⚙ server-derived (never send)

| Node | Attributes |
|---|---|
| `DDLTable` | `name` **R** · `schema` · `tableType` (`table`\|`view`\|`materialized_view`\|`temporary`) · `comment` · `ddlText` (capped 1000) · `columnCount` ⚙ · `hasPrimaryKey` ⚙ |
| `DDLColumn` | `name` **R** · `tableId` **R** · `dataType` **R** (base type only) · `ordinalPosition` **R** · `nullable` **R** · `length` / `precision` / `scale` · `charSemantics` · `defaultValue` · `isPrimaryKey` · `isUnique` · `checkExpression` · `comment` · `isForeignKey` ⚙ · `isIndexed` ⚙ |
| `DDLConstraint` | `constraintType` **R** (`PRIMARY_KEY`\|`FOREIGN_KEY`\|`UNIQUE`\|`CHECK`) · `columns[]` **R** · `tableId` **R** · `name` · `onDelete` (FK) · `checkExpression` (CHECK) · `enabled` · `validated` |
| `DDLIndex` | `name` **R** · `tableId` **R** · `columns[]` **R** (order is semantic) · `isUnique` **R** · `indexType` **R** (`BTREE`\|`BITMAP`\|`FUNCTION_BASED`\|`DOMAIN`) · `whereClause` · `tablespace` |
| `DDLView` | `name` **R** · `viewType` **R** (`view`\|`materialized_view`) · `definition` (capped 1000) · `columns[]` · `schema` · `comment` · `repositoryName` |
| `DDLProcedure` | `name` **R** · `procedureType` **R** (`procedure`\|`function`\|`trigger`) · `parameters` (array in → JSON string stored) · `returnType` · `body` (capped 1000) · `schema` · `comment` · `repositoryName` |
| `DDLSequence` | `name` **R** · `tableId` · `startWith` / `incrementBy` / `minValue` / `maxValue` / `cache` · `cycle` · `order` |
| `ESIndex` | `name` **R** · `shards` · `replicas` · `defaultAnalyzer` · `aliasNames[]` · `sourcePath` · `fieldCount` ⚙ |
| `ESField` | `name` **R** · `fullPath` **R** (dotted) · `parentPath` **R** · `indexId` **R** · `type` **R** · `analyzer` · `searchAnalyzer` · `format` · `copyTo[]` · `index` · `docValues` · `isNested` · `isObject` · `isMultiField` · `ignoreAbove` |
| `ESAlias` | `name` **R** · `indexId` **R** · `filter` · `isWriteIndex` |

**Attribute traps.** `dataType` is decomposed — `nvarchar(150)` → `dataType=NVARCHAR` +
`length=150`. `parameters` is asymmetric — array in, JSON string out. `indexType` has no
clustered/nonclustered, so SQL Server's physical-ordering distinction is lost.

**How to populate it:** see `db-schema-ingestion.md`. In short — **bulk REST for
tables/columns/indexes/views** (the only path that builds FK edges), **per-object REST for
procedures** (the parser drops them), and **never** loop the per-object column endpoint
(O(n²) re-embedding).


### Graph-database schema (type `Graph`)

```
DataLake (type Graph)
 ├─ GraphNodeType   name · properties[{name,type,required}] · description      (one per node label)
 ├─ GraphEdgeType   name · from · to · properties · description                (one per relationship type + endpoints)
 └─ GraphIndex      name · kind (range|unique|composite|fulltext|vector|existence) · definition
```
Written with sync-nodes (`create` + link to the DataLake). Natural keys: node type by name; edge type by
(name, from, to); index by name — all case-insensitive, so a rerun reuses. `properties` is the whole list; an update
replaces it.

## MCP tools

| Operation | Tool |
|---|---|
| Read full graph | `Get_All_architecture_Graph` |
| Read one layer (no semantic filter) | `Get_Architecture_Nodes_By_Label` (EventQueue rows carry `topicCount`) |
| Read one broker's topics | `Get_Architecture_Nodes_By_Label(label="EventTopic", event_queue_id=<EventQueue id>)` — `Get_All_architecture_Graph` does not include topics |
| Semantic search / dedup | `Architecture_Graph_Search` (`include_labels=[...]`) |
| Create node | Generation: one `sync_nodes.py ops` write (EventTopic links to its EventQueue). Single edits: `Create_Architecture_Node` (`label="EventTopic"` also needs `event_queue_id`) |
| Update node | `Update_Architecture_Node` |
| Read schema nodes | `Get_DataLake_Schema_Nodes` (`with_children` / `with_parent` / `filters`) |
| Read ES nodes | `Get_DataLake_Schema_Nodes` |
| Create schema nodes | `Create_DataLake_Schema_Node (label DDLTable / DDLColumn / DDLConstraint / DDLIndex / DDLView / DDLProcedure / DDLSequence)` — ⚠ per-object; see the bulk caveat above |
| Code grounding | `Code_Graph_Search`, `Call_List_Repositories_` |
| Scenario anchoring (optional) | `Functional_Graph_Search` |
