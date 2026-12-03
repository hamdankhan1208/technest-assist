
![TechNest Assist banner](assets/technest-banner.png)

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Database-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Qdrant](https://img.shields.io/badge/Qdrant-Vector%20Database-DC244C?logo=qdrant&logoColor=white)](https://qdrant.tech/)
[![Groq](https://img.shields.io/badge/Groq-LLM%20API-F55036)](https://groq.com/)
[![Ollama](https://img.shields.io/badge/Ollama-Local%20LLM-111111)](https://ollama.com/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

TechNest Assist is a prototype AI assistant for a fictional technology retailer. The
repository contains a repeatable sample-data generator, policy-grounded retrieval,
read-only SQL and MCP product/document access, LangGraph intake and supervisor
routing, and a small Groq/Ollama LLM connectivity example.

> **Project status:** Policy-grounded retrieval (RAG), read-only SQL product
> lookups, MCP tool exposure, LangGraph routing, tender analysis, and a Streamlit
> human-review workspace are implemented. Email import supports Mailpit and Gmail;
> outbound delivery requires approval and a separate confirmation. The user
> confirmed a live Gmail OAuth/send test, while Gmail inbound fetch still needs a
> credentialed, narrowly scoped check. Tender reports are not sent automatically.
> The standalone LLM example remains a smoke test.

## Current capabilities

- Start PostgreSQL, Qdrant, and Mailpit locally with Docker Compose.
- Generate sample product records, product datasheets, policy documents,
  certificates, and tender documents.
- Look up products in PostgreSQL by product code, name, or category using
  read-only, parameterized queries.
- Expose read-only PostgreSQL and document retrieval through MCP tools:
  `get_product_by_code`, `search_products`, and `search_documents`.
- Route incoming requests through a LangGraph intake agent and supervisor.
  Supported routes identify product, company/policy, tender, and unsupported
  request types.
- Call a Groq chat model when configured, with Ollama as a fallback.
- Index Word policy documents and optionally product PDFs in Qdrant; answer
  questions with source citations and abstain when relevant evidence is
  unavailable. Broad policy summaries exclude product datasheets.
- Import Mailpit or Gmail messages into a session-only review queue with message
  provenance, duplicate protection, and approval plus confirmation before sending.
- Run automated tests and a named RAG evaluation suite for retrieval, citations,
  abstention, and known answer-grounding traps.

## How policy RAG works

The diagram shows the offline indexing path and what happens for each question.
Factual questions use relevance-filtered retrieval; explicit policy summaries
select policy chunks directly. Product PDFs can answer factual product questions
when indexed, but are left out of broad policy summaries.

```mermaid
flowchart TD
    subgraph indexing["Index documents — run when sources change"]
        docs["Policy DOCX files<br/>Optional product PDFs"] --> extract["Extract text and split into<br/>small source-aware chunks"]
        extract --> embed["Create local embeddings<br/>BAAI/bge-small-en-v1.5"]
        embed --> store[("Qdrant<br/>technest_policies")]
    end

    subgraph answering["Answer a customer question"]
        question["Customer question"] --> route{"Explicit policy summary?"}
        route -- Yes --> summary["Select all policy DOCX chunks<br/>or the named policy's chunks"]
        route -- No --> queryembed["Embed search query"]
        queryembed --> search["Retrieve top 3 chunks<br/>from Qdrant"]
        store -. indexed chunks .-> search
        search --> threshold{"Any result at or above<br/>0.70 relevance threshold?"}
        threshold -- No --> abstain["Abstain: evidence not found"]
        threshold -- Yes --> context["Build prompt from question<br/>and source-labeled excerpts"]
        summary --> context
        context --> model["Generate grounded answer<br/>Groq, with Ollama fallback"]
        model --> answer["Answer with exact<br/>source-filename citations"]
    end

    classDef source fill:#eef4ff,stroke:#4169a1,color:#182b49
    classDef process fill:#f4f1ff,stroke:#6554a4,color:#292047
    classDef decision fill:#fff1cc,stroke:#b77900,color:#4a3100
    classDef result fill:#d9f2e6,stroke:#27824b,color:#123b25
    class docs,question source
    class extract,embed,store,queryembed,search,summary,context,model process
    class route,threshold decision
    class abstain,answer result
```


## Technology

- Python
- PostgreSQL
- Qdrant
- Groq API and Ollama
- LangGraph
- Docker Compose

## Prerequisites

- Python 3.12
- Docker Desktop with Docker Compose
- Ollama, if you want to use the local model or Groq fallback
- A Groq API key, if you want to use Groq (optional)

The full `requirements.txt` includes machine-learning packages such as PyTorch
and sentence-transformers, so the initial installation may take some time and
disk space.


## Setup

In PowerShell, from the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the local services:

```powershell
docker compose up -d
```

The services are available at:

| Service | Address |
| --- | --- |
| PostgreSQL | `localhost:5432` |
| Qdrant HTTP API | `http://localhost:6333` |
| Qdrant gRPC | `localhost:6334` |
| Mailpit web UI | `http://localhost:8025` |
| Mailpit SMTP | `localhost:1025` |

## Email intake and reviewed delivery

`email_service.py` provides normalized Mailpit and Gmail adapters with an explicit
approval gate:

- `normalize_mailpit_message()` converts Mailpit API sender, recipient, subject,
  and text fields into bounded values.
- `fetch_mailpit_messages()` reads recent messages from the local Mailpit API.
- `send_mailpit_email()` sends text through the Mailpit SMTP server only when
  `approved=True` is supplied explicitly.

The default Mailpit settings can be overridden with:

| Variable | Default |
| --- | --- |
| `TECHNEST_MAILPIT_API_URL` | `http://localhost:8025` |
| `TECHNEST_MAILPIT_SMTP_HOST` | `localhost` |
| `TECHNEST_MAILPIT_SMTP_PORT` | `1025` |
| `TECHNEST_MAIL_FROM` | `technest-assist@localhost` |

Run the focused tests with:

```powershell
\.venv\Scripts\python.exe -m pytest tests/test_email_service.py tests/test_review_workspace.py -q
```

The workspace tests cover explicit Mailpit fetch, duplicate and empty-message
handling, manual outbound drafts, provider preservation, approval gating, and
confirmation-gated sending. Fetch and send AppTests mock the external transport,
so they do not deliver real mail.

The Streamlit workspace exposes an explicit email-provider selector for Mailpit
or Gmail. Importing messages routes them into the session queue once and preserves
provider, message ID, sender, recipient, and subject provenance. The **Compose test
email** form also creates a pending-review draft for an explicitly entered
recipient, subject, and body. Both imported replies and composed emails must first
be approved, then separately confirmed before the edited draft is sent through the
selected provider. This workflow does not distribute tender reports.

Gmail uses the same normalized message envelope and approval gate. Configure OAuth
with environment variables rather than committing credentials:

| Variable | Purpose |
| --- | --- |
| `TECHNEST_GMAIL_CREDENTIALS_FILE` | Local OAuth client secrets JSON; defaults to `credentials.json` |
| `TECHNEST_GMAIL_TOKEN_FILE` | Refreshed OAuth token JSON; defaults to `token.json` |
| `TECHNEST_GMAIL_QUERY` | Gmail inbox search query; defaults to `in:inbox` |
| `TECHNEST_GMAIL_FROM` | Outbound label metadata; Gmail sends as `me` unless overridden |

`fetch_email_messages(provider="gmail")` and `send_email(provider="gmail", ...)`
provide provider-neutral dispatch. Gmail OAuth is initiated only when Gmail is
selected and a fetch or confirmed send is requested. The user confirmed a live
OAuth/send test and that Gmail returned an inbound message which was routed to the
policy/company queue as pending review; fetching again skipped its duplicate. A
later message was skipped because the adapter returned an empty body. The adapter
now recursively searches nested Gmail MIME parts and prefers the plain-text body,
converts HTML-only bodies to text while ignoring images/scripts/styles, removes
recognized CID image placeholders, signatures, quoted replies, and confidentiality
footers, and routes only the remaining body text (never the subject). This parsing
fix is covered by nested-MIME tests but still needs a live retry. Message ID and
email header provenance remain attached to the review item. Fetch results report
already-imported IDs, empty usable bodies, and missing message IDs separately, so
a skipped message is not confused with a Gmail search returning no matches.
Automated tests mock Gmail transport and do not use live OAuth.

## Generate sample data

```powershell
.\.venv\Scripts\python.exe .\seed_data.py
```

The script generates 200 sample products, product datasheets, three policy
documents, certificates, and three tender documents with 15–20 requirements
each. It also writes expected tender answers to
`data/tender_answer_key.xlsx` and upserts product records in PostgreSQL.

The seed script uses the PostgreSQL settings below by default. Override them
with environment variables if your local database uses different values:

> **NOTE:** Seed Data has been included in the repository for development and testing. The generated products are in the `TN-LAP-*`, `TN-MON-*`, and `TN-OFF-*` series.

| Variable | Default |
| --- | --- |
| `PGHOST` | `localhost` |
| `PGPORT` | `5432` |
| `PGDATABASE` | `technest_db` |
| `PGUSER` | `technest_user` |
| `PGPASSWORD` | `technest_password` |

## Product data lookup

`product_queries.py` provides read-only lookup functions for the seeded
PostgreSQL `products` table: `get_product_by_code()` for exact catalog codes and
`search_products()` for name-substring and/or category filters. Results have a
stable `ProductRecord` shape containing product code, name, category, price,
and stock quantity. No match returns `None` for a code lookup or an empty tuple
for a search; invalid input raises `ValueError`, while database errors surface
to the caller. The functions use parameterized SQL, read-only transactions, and
the same `PG*` connection settings listed above.

## MCP server

Run `mcp_server.py` through a stdio MCP client. The server exposes only
read-only tools:

- `get_product_by_code`: exact catalog-code lookup
- `search_products`: bounded name/category search
- `search_documents`: existing policy/PDF retrieval with source metadata

The product tools delegate to `product_queries.py`; document retrieval delegates
to `PolicyRAG.search()` and does not run a chat model or expose mutations.
Invalid input and database/vector-store failures are reported as MCP tool
errors. The implementation uses the installed MCP 2.x `MCPServer` API.

For a stdio MCP client, configure the server command as:

```text
.\.venv\Scripts\python.exe mcp_server.py
```

Run from the repository root. The working directory is needed so the server can
resolve project modules and the indexed document paths. Run focused in-process
tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_mcp_server.py -q
```

To test the MCP surfaces with live Compose services, use Docker Compose for
PostgreSQL and Qdrant first, ensure the policy collection is indexed, then call
`get_product_by_code`, `search_products`, or `search_documents` through an MCP
client. Live validation returned seeded laptop `TN-LAP-0001` with exact price
and stock fields, `null` for a missing code, bounded search results, and
`warranty_policy.docx` source metadata for a warranty question. Database and
vector-store outages are reported as MCP tool errors rather than silent failures.

## LangGraph intake and supervisor

`agent_orchestration.py` contains the routing scaffold. It uses a
LangGraph state containing the incoming message, classified request type, and
routing reason. The intake agent classifies product, company/policy, tender, and
unsupported requests; the supervisor routes each type to its corresponding agent
node.

The SQL agent performs exact product-code lookups through the read-only PostgreSQL
path. The RAG agent answers company/policy requests through the existing
source-grounded policy workflow. Tender requests for tender 1-3 use the tender
analysis pipeline, with the generated answer key as an explicitly identified
fallback when analysis inputs or services are unavailable. Every specialist route
prepares a draft response and marks the result as pending human review. Tender
reports are never sent or approved automatically.

## Streamlit human-review workspace

Run the internal review workspace from the repository root:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Submit a real product, policy, tender, or unsupported request to add it to the
current browser session's queue. Starter prompts, search and filters, queue status
counts, and focused detail tabs help reviewers move between requests, drafts, and
evidence. Tender requirements are individually expandable, prefixed with status-colored
dots (green for Yes, yellow for Partly, red for No, and gray for Unverified), and include
source labels;
an existing report can be downloaded when the orchestration result confirms that the
report file exists. Dark mode is selected initially, and the sidebar switch supports
both themes. The theme toggle is in a full-width card at the bottom of the sidebar,
with the switch aligned to the right; it collapses with the sidebar. The label is vertically
aligned with the switch, and unused sidebar bottom padding is reduced to prevent a spurious
scrollbar. The logo and review note remain above it. Streamlit uses a light native base
theme so its controls and popovers start from consistent light surfaces; the runtime
stylesheet supplies the coordinated dark palette and component styling for either
selection. Queue cards use keyed containers for their padded, bounded surfaces. The
existing queue is rendered before synchronous request analysis begins, keeping its metrics
and cards in place while the progress status is shown. The supplied animated logo respects reduced-motion preferences and includes a
text status. Request and generated-response text support Markdown formatting. Drafts
begin with the generated response itself, without workflow wrapper text. Queue items,
draft edits, and explicit approve/reject decisions are held in Streamlit session state
only; they are not shared or persisted across sessions.
Review decisions do not send email, distribute reports, or call an approval service.
No demo requests are loaded automatically.

Run focused workspace tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_review_workspace.py -q
```

The UI regression pass was checked against Streamlit 1.68.0 in headless Edge using
both an empty queue and a populated fixture. Browser DOM/computed-style checks covered
both themes, open select dropdowns, keyed card bounds, inactive tabs, product and
expanded/collapsed tender evidence, form labels, semantic alert surfaces, approval
confirmation and Cancel, and report download state. Alert colors are applied to the
outer Streamlit alert container so its default light surface cannot frame the themed
message. At a 390px viewport, queue cards stayed within the available width; keyboard
focus and reduced-motion behavior were also checked. A deliberately slow-route fixture
confirmed that queue metrics and request-card content retain their horizontal layouts
while analysis is running.
Representative screenshots were captured during the pass, but the available image
viewer could not display their PNG bytes, so pixel-by-pixel screenshot inspection was
not possible; the browser checks were based on rendered DOM and computed styles.

## Week 7 guardrails and observability

All incoming requests pass through `week7_guardrails.py` before routing. The checks reject
oversized input, unsupported control characters, prompt-injection or secret-disclosure
attempts, direct review-bypass requests, and basic destructive-SQL wording. Generated
responses are also checked for credentials before they become review drafts. Blocked
requests remain pending human review and never reach a specialist agent.

Set these optional environment variables to enable tracing and metric forwarding:

```powershell
$env:LANGFUSE_PUBLIC_KEY = "your-public-key"
$env:LANGFUSE_SECRET_KEY = "your-secret-key"
$env:LANGFUSE_BASE_URL = "https://cloud.langfuse.com"
$env:TECHNEST_METRICS_ENDPOINT = "http://localhost:8000"
```

The Langfuse Copilot skill is installed at `.github/skills/langfuse` from
`langfuse/skills` (revision `efd9779`). The request trace records the user message and
final response after redacting common emails, phone numbers, and credential strings; it
also nests route, SQL lookup, policy retrieval, and model-generation observations. Model
name and provider token usage are captured when returned by the SDK.

Langfuse credentials are validated once per process before tracing starts. If Langfuse
returns an authorization error, tracing is disabled for that configuration and the
assistant continues without repeatedly exporting spans. Check that the public and secret
keys come from the same Langfuse project and that `LANGFUSE_BASE_URL` matches its region
(EU `https://cloud.langfuse.com`, US `https://us.cloud.langfuse.com`, or the configured
self-hosted URL); restart Streamlit after correcting settings. Never paste keys into
source code or chat. Prometheus forwarding is disabled when
`TECHNEST_METRICS_ENDPOINT` is absent. Tracing supports both the current
`start_observation` SDK API and the older `trace` API. Neither integration can send or
approve an email.

Start the local monitoring stack with:

```powershell
docker compose up -d metrics prometheus grafana
```

Open Prometheus at `http://localhost:9090`, Grafana at `http://localhost:3000`, or
metrics directly at `http://localhost:8000/metrics`. Grafana is provisioned with the
Prometheus datasource and a TechNest request/outcome overview. Development credentials
are `admin` / `technest`; change them for any shared environment.

Product-code requests first retrieve exact catalog records from PostgreSQL, then use
the configured Groq/Ollama chat model to write a customer-friendly draft grounded in
those records. Multiple codes are supported, and underscores are normalized to the
catalog's hyphen format. The answer is checked against SQL for the facts requested by
the customer; a stock-only question does not require unrelated price, name, or quantity
facts, or repeating a single product code already present in the question. Codes remain
required to associate claims when multiple products are requested. Specifications absent
from the SQL record are not guessed.

If the LLM is unavailable or the draft fails verification, the workspace identifies the
provider, shows the specific reason, and uses a deterministic SQL-backed response. Groq
requests that fail can fall back to Ollama. Generated answers remain pending human review.


Run focused routing tests or exercise the workflow directly:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_agent_orchestration.py -q
.\.venv\Scripts\python.exe -c "import agent_orchestration as a; print(a.route_request('Is TN-LAP-0042 in stock?')); print(a.route_request('What is the warranty policy?'))"
```

## Tender analysis and Excel reports

`tender_analysis.py` extracts numbered requirements and TechNest product codes from
PDFs, then checks matching products through the existing read-only PostgreSQL lookup
and checks ISO/CE evidence in `data/certificates.xlsx`. Each typed result contains
requirement text and number, product code, `Yes`/`Partly`/`No` status, evidence, and
source references. Unsupported or incomplete data remains unverified rather than
being reported as a successful match. Missing or unreadable sources and database
outages produce a bounded `TenderAnalysisError`; the tender agent then uses
`data/tender_answer_key.xlsx` as a clearly labeled fallback when it is available.

The agent returns requirement-level structured data and writes repeatable workbooks
under `data/tender_reports/tender_<number>_analysis.xlsx`. Each report has a
Requirements sheet and a Summary sheet with tender/source context, counts for Yes,
Partly, and No, and a pending-review marker. The report writer replaces only its own
managed workbook; it refuses to overwrite an unrelated file at the chosen path.
Reports are never sent or approved automatically.

Run focused tender and orchestration tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_tender_analysis.py tests/test_tender_reporting.py tests/test_agent_orchestration.py -q
```

## Run the LLM example

### Groq

Set your GROQ API key in the current PowerShell session, then run the example:

```powershell
$env:GROQ_API_KEY = "your-groq-api-key"
.\.venv\Scripts\python.exe .\first_llm_call.py
```

The default Groq model is `openai/gpt-oss-120b`. To select another model, set
`GROQ_MODEL` before running the script.

### Ollama

Install Ollama, download the default model, and run the example:

```powershell
ollama pull llama3.2:1b
.\.venv\Scripts\python.exe .\first_llm_call.py
```

When `GROQ_API_KEY` is not set, the script uses Ollama directly. If a Groq
request fails, it reports the error and tries Ollama. The default local model
is `llama3.2:1b`; set `OLLAMA_MODEL` to use another model already installed in
Ollama.

## Policy RAG

The policy RAG flow embeds the Word files in `data/policies/` locally with
`BAAI/bge-small-en-v1.5` and stores source-aware chunks in the
`technest_policies` Qdrant collection. If you also want generated product
specs and datasheets in `data/pdfs/` included, use the optional
`--include-pdfs` flag. The first run downloads the embedding model if it is
not already cached. Re-running the index command updates changed documents
without accumulating duplicate or stale chunks:

```powershell
docker compose up -d qdrant
.\.venv\Scripts\python.exe .\policy_rag.py index
.\.venv\Scripts\python.exe .\policy_rag.py index --include-pdfs
```

Ask questions using Groq when `GROQ_API_KEY` is set, with Ollama as fallback;
otherwise Ollama is used directly. Ollama must be running with the configured
`OLLAMA_MODEL` installed. Factual questions use the top three policy matches
that meet the relevance threshold and abstain if none do. Explicit policy
summary requests instead use all indexed policy chunks, or only the chunks for
a named policy, and ask for a source-cited overview. A summary request for a
policy that is not indexed abstains.
For policy summaries, tone requests can change the presentation while factual
claims should remain supported by the indexed excerpts and cite their sources.

```powershell
ollama pull llama3.2:1b
.\.venv\Scripts\python.exe .\policy_rag.py ask "What is the hardware warranty?"
.\.venv\Scripts\python.exe .\policy_rag.py ask "Summarize the main policies in the documents."
```

Configuration overrides: `POLICY_EMBEDDING_MODEL`, `QDRANT_URL`, and
`POLICY_COLLECTION`.

## Run tests and code checks

Install the development dependencies, including the test and lint tools:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m black --check .
.\.venv\Scripts\python.exe -m ruff check .
```

GitHub Actions runs these checks on pushes and pull requests. The automated test
suite uses mocked database calls and in-memory Qdrant, so CI does not require
Docker services, Ollama, or API keys. LangGraph is included in
`requirements-dev.txt` because the intake/supervisor tests run in CI.

For live RAG evaluation against local Qdrant and Ollama/Groq:

```powershell
.\.venv\Scripts\python.exe rag_evaluation.py

# Include all generated PDF datasheets
.\.venv\Scripts\python.exe rag_evaluation.py --include-pdfs
```

The evaluation reports retrieval recall, citation recall, abstention accuracy,
and answer grounding. Passing retrieval and citation checks does not by itself
prove every sentence is supported; the case suite includes forbidden-answer
terms for known grounding traps such as mixing unopened and defective return
periods.

## Week 8 representative cross-workflow evaluation — 2026-12-03

The prior session's exact 30-case question file was not present in the repository
or session artifacts, so this is a fresh, representative 30-case rerun, not a
case-for-case reproduction. It used the current seeded PostgreSQL catalog, 200
product PDFs, three policy DOCX files in Qdrant, and the live tender PDFs,
certificate workbook, and catalog. The run scored 23/30 correctness checks,
29/30 source-support checks, and 3/3 abstentions. Generation used Ollama
`llama3.2:1b` for 22 cases; eight cases were deterministic/no-generation. The
source-support score checks expected source/fact evidence and citations; it is not
a complete claim-by-claim semantic audit.

The scope was mixed: catalog cases used `route_request()`, PDF and policy answers
used `PolicyRAG.answer_question()`, tender cases used `analyze_tender()` directly
(without writing reports), and abstentions used the RAG answer path. This is not a
full Streamlit/email end-to-end acceptance run. The detailed case outcomes are:

| Case | Check | Correct | Source supported | Abstained | Provider / model | Source check |
| --- | --- | --- | --- | --- | --- | --- |
| CAT-01 | Catalog price, TN-LAP-0001 | Yes | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-02 | Catalog stock quantity, TN-LAP-0001 | Yes | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-03 | Catalog category, TN-MON-0002 | Yes | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-04 | Catalog name, TN-MON-0002 | Yes | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-05 | Availability, TN-OFF-0003 | No | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-06 | Catalog price, TN-LAP-0004 | Yes | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-07 | Catalog stock quantity, TN-MON-0005 | Yes | Yes | No | Ollama / llama3.2:1b | PostgreSQL |
| CAT-08 | Missing code, TN-LAP-9999 | Yes | Yes | No | No generation | PostgreSQL |
| PDF-01 | Datasheet name, TN-LAP-0001 | No | Yes | No | Ollama / llama3.2:1b | TN-LAP-0001.pdf |
| PDF-02 | Datasheet category, TN-LAP-0004 | Yes | Yes | No | Ollama / llama3.2:1b | TN-LAP-0004.pdf |
| PDF-03 | Datasheet price, TN-LAP-0007 | Yes | Yes | No | Ollama / llama3.2:1b | TN-LAP-0007.pdf |
| PDF-04 | Datasheet stock quantity, TN-MON-0002 | No | Yes | No | Ollama / llama3.2:1b | TN-MON-0002.pdf |
| PDF-05 | Datasheet name, TN-MON-0005 | Yes | Yes | No | Ollama / llama3.2:1b | TN-MON-0005.pdf |
| PDF-06 | Datasheet category, TN-OFF-0003 | Yes | Yes | No | Ollama / llama3.2:1b | TN-OFF-0003.pdf |
| PDF-07 | Datasheet price, TN-OFF-0006 | No | No | No | Ollama / llama3.2:1b | Expected PDF not retrieved/cited |
| POL-01 | Hardware warranty term | Yes | Yes | No | Ollama / llama3.2:1b | warranty_policy.docx |
| POL-02 | Extended support availability | No | Yes | No | Ollama / llama3.2:1b | warranty_policy.docx |
| POL-03 | Unopened return window | Yes | Yes | No | Ollama / llama3.2:1b | returns_policy.docx |
| POL-04 | Defective return period | No | Yes | No | Ollama / llama3.2:1b | returns_policy.docx |
| POL-05 | Standard shipping timeframe | Yes | Yes | No | Ollama / llama3.2:1b | delivery_policy.docx |
| POL-06 | Corporate express shipping | Yes | Yes | No | Ollama / llama3.2:1b | delivery_policy.docx |
| POL-07 | Bulk free-delivery threshold | No | Yes | No | Ollama / llama3.2:1b | delivery_policy.docx |
| POL-08 | Summary of all policies | Yes | Yes | No | Ollama / llama3.2:1b | All three policy DOCX files |
| TEN-01 | Tender 1 vs answer key/evidence | Yes | Yes | No | No generation | tender_1.pdf, PostgreSQL, certificates.xlsx |
| TEN-02 | Tender 2 vs answer key/evidence | Yes | Yes | No | No generation | tender_2.pdf, PostgreSQL, certificates.xlsx |
| TEN-03 | Tender 3 vs answer key/evidence | Yes | Yes | No | No generation | tender_3.pdf, PostgreSQL, certificates.xlsx |
| TEN-04 | Tender 1 requirement 1 evidence | Yes | Yes | No | No generation | tender_1.pdf, PostgreSQL, certificates.xlsx |
| ABS-01 | Unsupported reward-points policy | Yes | Yes | Yes | No generation | No supporting source; abstained |
| ABS-02 | Unsupported employee-bonus policy | Yes | Yes | Yes | No generation | No supporting source; abstained |
| ABS-03 | Unsupported Saturday-carrier/tracking policy | Yes | Yes | Yes | No generation | No supporting source; abstained |

The current failures were CAT-05, PDF-01, PDF-04, PDF-07, POL-02, POL-04, and
POL-07. In particular, PDF-07 missed the expected source, and the policy failures
were answer-term/wording checks despite source retrieval and citation. The prior
session separately reported 23/30, 27/30 source-supported, and different failure
IDs (PDF-03/05/06 and POL-01/02/04/07); do not treat the two runs as comparable
because their exact case lists differ.

Live local checks on this run: metrics `/health` returned `ok`, Prometheus was
ready, and Grafana health returned `ok`. Prometheus showed historical aggregate
request counters of product 19, company 18, unsupported 3, and tender 8, all with
`pending_review`, plus 2 approved review decisions. These counters are not
attributable to this evaluation run. The Grafana API search returned 401; its
provisioning JSON exists, but the dashboard UI was not verified. Langfuse keys
were unset, so no live trace was sent or inspected. Gmail credentials/token files
and Gmail environment settings were absent; no inbox fetch was attempted. The
user's earlier approved Gmail outbound-send confirmation remains the only live
Gmail verification. Browser visual checks were not performed during this run.

## Repository layout

```text
.
├── data/                 # Generated sample documents and spreadsheets
├── tests/                # Automated tests
├── docker-compose.yml    # Local PostgreSQL, Qdrant, and Mailpit services
├── agent_orchestration.py # LangGraph intake and supervisor routing scaffold
├── first_llm_call.py     # Groq/Ollama connectivity example
├── mcp_server.py         # Read-only product/document MCP tools
├── policy_rag.py         # Policy indexing and retrieval-augmented answers
├── product_queries.py    # Read-only PostgreSQL product lookups
├── requirements.txt      # Python dependencies
└── seed_data.py          # Sample data and database seeding
```

## Important notes

- The credentials in `docker-compose.yml` are for local development only. Do
  not use them in a production deployment.
- The seed script updates generated products in the `TN-LAP-*`, `TN-MON-*`,
  and `TN-OFF-*` sample-code namespaces. It does not drop the products table.
- Generated data and local database contents are for development and testing;
  they are not production catalog or policy data.
