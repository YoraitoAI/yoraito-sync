# PRD: yoraito-sync

## Overview

**Product:** yoraito-sync
**Alternative to:** LiveFlow, G-Accon
**Category:** Accounting-to-Spreadsheet Sync
**License:** AGPL-3.0-only (open source)
**Status:** Draft
**Target Release:** v1.0.0

## Product Vision

yoraito-sync is an open-source, local-first financial automation middleware and spreadsheet add-on that connects cloud accounting providers (QuickBooks Online, Xero, NetSuite) directly to Google Sheets and Microsoft Excel. No third-party cloud database servers, no SaaS subscriptions, no recurring API egress charges.

Financial records go straight from Intuit/Xero servers to the local machine — no intermediate vendor cloud processing or storing client data.

## Primary Value Proposition

- **Zero Infrastructure Overhead:** Stores raw general ledger history locally in Apache Parquet files and queries them instantly using embedded DuckDB.
- **Full Data Privacy & Compliance:** Financial records go straight from accounting provider to local machine. No intermediate vendor cloud.
- **Accountant-First Interface:** Standard sidebars for Google Sheets and Microsoft Excel with single-click manual/scheduled syncs, multi-entity consolidating trial balance rules, and cell-level transaction drill-downs.
- **No Per-User Fees:** Free and open source. No subscription, no per-seat pricing.
- **AI Integration:** Embedded AI agent works with any model (local or cloud). AI proposes, code executes.

## AI Integration (Embedded AI Agent)

### What is the AI Agent?

The AI agent is the embedded intelligence layer that ships with every Yoraito micro-solution. AI helps users interact with the tool through natural language, proposes actions, explains results, and guides workflows.

### Model Flexibility

The AI agent works with **whatever model the user has configured**:
- **Local models:** Ollama, MLX (Apple Silicon), vLLM, llama.cpp
- **Cloud models:** OpenAI, Anthropic, Google, OpenRouter, or any OpenAI-compatible endpoint
- **No model lock-in:** The user chooses. AI adapts to the model's capabilities.

### AI Boundary (Non-Negotiable)

- **AI proposes, code executes.** The AI agent never calculates numbers.
- **No AI-generated numbers.** Every number comes from code/SQL, not the LLM.
- **Human approval for writes.** AI can propose writes but a human must approve.
- **Evidence trail.** Every AI action is logged with input, proposed action, approval status, execution result.
- **Fallback:** If no model is configured, AI features are disabled but the app works normally.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         YORAITO-SYNC ARCHITECTURE                           │
└─────────────────────────────────────────────────────────────────────────────┘

  ┌───────────────────────┐             ┌───────────────────────┐
  │ QuickBooks Online API │             │       Xero API        │
  └───────────┬───────────┘             └───────────┬───────────┘
              │ OAuth 2.0                            │ OAuth 2.0
              │ Delta Sync (CDC)                     │ If-Modified-Since
              ▼                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│               LOCAL DAEMON / RUNTIME (Python FastAPI)                        │
│                                                                             │
│ ┌───────────────────┐    ┌────────────────────┐    ┌─────────────────────┐ │
│ │ Auth & Vault      │    │ API Normalizer     │    │ Sync Orchestrator   │ │
│ │ (OS Keyring)      │    │ (Tree -> Flat)     │    │ (Incremental Delta) │ │
│ └───────────────────┘    └────────────────────┘    └─────────────────────┘ │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                        │
                                        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         LOCAL PARQUET FILE STORAGE                          │
│ path: ~/.yoraito-sync/storage/tenants/{tenant_id}/{year}.parquet            │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                        │
                                        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         DUCKDB IN-MEMORY ENGINE                             │
│ Executes analytical SQL aggregation & matrix pivots across multi-entity data│
└──────────────────────────────────────┬──────────────────────────────────────┘
                                        │ Local HTTP REST API / WebSockets
                                        │ (http://127.0.0.1:8765)
                    ┌───────────────────┴───────────────────┐
                    ▼                                       ▼
┌──────────────────────────────────────┐┌─────────────────────────────────────┐
│ Google Sheets Extension              ││ Microsoft Excel Add-in              │
│ (Google Apps Script / Web Sidebar)   ││ (Office.js Framework)               │
└──────────────────────────────────────┘└─────────────────────────────────────┘
```

## User Journeys

### Journey 1: First sync
1. Accountant opens yoraito-sync
2. Clicks "Connect to QuickBooks"
3. OAuth flow: authenticates with QBO
4. System pulls: chart of accounts, trial balance, GL transactions
5. System stores in Parquet files (partitioned by year)
6. Accountant selects "P&L" template
7. System generates P&L in Excel via Office.js add-in
8. Accountant sees: revenue, expenses, net income by month
9. Accountant clicks a cell → drill-down shows raw transactions

### Journey 2: Multi-entity consolidation
1. Controller connects 5 QBO companies
2. System pulls data from all 5
3. Controller opens COA mapping UI
4. Maps: "6100 - Travel" (Entity A) → "6200 - Airfare" (Entity B) → "Travel" (unified)
5. System generates consolidated trial balance
6. Controller sees: total revenue, total expenses across all entities
7. Controller exports consolidated P&L to Excel

### Journey 3: Scheduled sync
1. Controller sets sync schedule: daily at 6 AM
2. System runs delta sync (only changed records)
3. System updates Parquet files
4. System refreshes Excel sheets automatically
5. Controller arrives at work, data is already updated
6. Controller reviews changes (diff from yesterday)

### Journey 4: Data lineage query
1. Auditor asks: "Where did this revenue number come from?"
2. Controller opens yoraito-sync
3. Queries lineage: "Show me the source for cell B12"
4. System returns: QBO transaction #12345, account 4000, date 2026-09-15, amount $5,000
5. Auditor verifies against QBO
6. Auditor confirms: number is correct and traceable

---

## Core Functional Requirements

### 1. Accounting Integration (from LiveFlow)
- QuickBooks Online integration (full support)
- Xero integration (beta → full)
- NetSuite integration (beta → full)
- OAuth 2.0 authentication
- Multiple account management (unlimited QBO/Xero accounts)
- Read-only access (never modifies accounting data)

### 2. Spreadsheet Integration (from LiveFlow)
- Google Sheets add-in (sidebar, auto-refresh)
- Microsoft Excel add-in (Office.js, desktop + online)
- Cell references that don't break on refresh
- Auto-refresh (on open, hourly, daily, manual)
- Scheduled updates (every hour, every 6 hours, daily)
- Live data in spreadsheets (no manual export/import)

### 3. Report Templates (from LiveFlow)
- P&L (Profit & Loss) by month/quarter/year
- Balance Sheet
- Trial Balance
- AR Aging (Accounts Receivable)
- AP Aging (Accounts Payable)
- Custom report builder
- 100+ free templates
- Template sharing (share with team/clients)

### 4. Multi-Entity Consolidation (from LiveFlow)
- Consolidate multiple QBO/Xero accounts
- Multi-entity COA mapping (map variant GL codes to unified standard)
- Consolidated trial balance
- Consolidated P&L
- Entity-level filtering
- Diocese/multi-location support

### 5. Drill-Down (from LiveFlow)
- Cell-level drill-down (click any cell → see raw transactions)
- Transaction detail view
- Source document links
- Audit trail per cell

### 6. Data Lineage
- Every cell has a lineage tag: "This value came from QBO account 4000, pulled on 2026-11-05"
- Lineage stored in sidecar JSON
- Queryable via MCP

### 7. Local Storage (Parquet + DuckDB)
- Apache Parquet files (partitioned by tenant/year)
- DuckDB in-memory query engine
- Incremental delta sync (QBO CDC, Xero If-Modified-Since)
- Version history (each sync creates a versioned snapshot)
- Diff between versions

### 8. Security
- Local-first: data stays on your machine
- Zero telemetry
- OS keychain for OAuth tokens
- No cloud dependency after initial sync

## Technical Architecture Specifications

### Technology Stack

- **Core Engine/Daemon:** Python (FastAPI) compiled into a single binary desktop service
- **Database Engine:** DuckDB (embedded)
- **Storage Standard:** Apache Parquet (v2.6 spec with Snappy compression)
- **Spreadsheet Extensions:**
  - Google Sheets: Apps Script (HTMLService sidebar) + Google Workspace Manifest v3
  - Microsoft Excel: Office.js framework (TypeScript + React sidebar panel)
- **Desktop Wrapper (Optional GUI Admin):** Tauri v2 (Rust shell around web view)
- **MCP Server:** Python (FastMCP)

### Data Schema Specification (Normalized General Ledger)

```sql
CREATE TABLE general_ledger (
    tenant_id VARCHAR NOT NULL,
    source_system VARCHAR NOT NULL,
    transaction_id VARCHAR NOT NULL,
    line_item_id VARCHAR NOT NULL,
    transaction_date DATE NOT NULL,
    posting_date TIMESTAMP,
    account_id VARCHAR NOT NULL,
    account_code VARCHAR,
    account_name VARCHAR NOT NULL,
    account_type VARCHAR NOT NULL,
    account_sub_type VARCHAR,
    debit DECIMAL(18,4) DEFAULT 0.0000,
    credit DECIMAL(18,4) DEFAULT 0.0000,
    amount DECIMAL(18,4) NOT NULL,
    currency VARCHAR(3) DEFAULT 'USD',
    entity_name VARCHAR NOT NULL,
    memo TEXT,
    contact_name VARCHAR,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (tenant_id, transaction_id, line_item_id)
);
```

### Data Flow & Execution Mechanics

```
[ Spreadsheet UI Sidebar ]
            │
            │ 1. HTTP POST /api/reports/query
            │ Payload: { tenant_ids: ["t1","t2"], report: "PNL", range: "2026-Q1" }
            ▼
[ Local yoraito-sync Daemon (localhost:8765) ]
            │
            │ 2. Read OAuth Token & Check Stale Age
            ├──► (If stale: Execute API Delta Fetch ──► Append to .parquet)
            │
            │ 3. Execute DuckDB SQL Query directly over .parquet files
            ▼
[ Raw Matrix Response ]
            │
            │ 4. Return JSON Payload to Spreadsheet Script
            ▼
[ Spreadsheet UI Sidebar ] ──► 5. Write Range Values to Active Sheet via Batch API
```

## Security & Data Compliance

- **Local-First Isolation:** Financial data NEVER passes through a centralized cloud server. All network requests run strictly client-to-API.
- **Zero Analytics/Telemetry:** By default, no telemetry, usage data, or client metadata is collected or transmitted.
- **OS Keychain:** OAuth tokens stored in native OS encryption.
- **No Cloud Dependency:** Works fully offline after initial sync.

## MCP Tools

- `sync.connect` — connect to QBO/Xero/Zoho (OAuth flow)
- `sync.pull` — pull data from source (delta sync)
- `sync.export` — export to Excel/Sheets/CSV
- `sync.diff` — diff between sync versions
- `sync.lineage` — query data lineage for any cell
- `sync.schedule` — set up recurring sync
- `sync.status` — check sync status and staleness
- `sync.coa_map` — manage COA mapping rules

## Skills

- `yoraito-sync.md` — teaches AI agent the sync workflow: connect → pull → export → verify lineage

## Development Roadmap

### Phase 1: Core Engine & Parquet Pipeline
- [ ] Establish Python daemon with OAuth authentication callbacks for QBO and Xero
- [ ] Implement API transformation parsers to flatten QBO/Xero JSON into standardized Parquet files
- [ ] Integrate DuckDB to execute aggregation SQL for P&L and Balance Sheet matrices
- [ ] Implement incremental delta sync (QBO CDC, Xero If-Modified-Since)
- [ ] OS Keychain integration for token storage

### Phase 2: Spreadsheet Add-on Integrations
- [ ] Build Google Apps Script sidebar extension connecting to localhost:8765
- [ ] Build Office.js Add-in for Microsoft Excel (desktop + online)
- [ ] Implement standard pre-formatted P&L and Trial Balance templates
- [ ] Add cell-level drill-down inspector in sidebar

### Phase 3: Advanced Features
- [ ] Multi-entity COA consolidation mapping editor UI
- [ ] Background daemon scheduling for silent periodic updates
- [ ] Version history with diff and rollback
- [ ] Data lineage sidecar JSON

### Phase 4: Polish & Launch
- [ ] MCP server + skills
- [ ] README + documentation
- [ ] Demo video (connect QBO → sync → Excel with drill-down)
- [ ] Blog post
- [ ] Publish to GitHub + npm

## Success Metrics
- 500 GitHub stars in first month
- 50 active users (accountants using it weekly)
- 5 blog posts / demo videos / community mentions

## What We're NOT Building
- No accounting (use QBO/Xero for that)
- No reporting (use yoraito-reporting for that)
- No ERP integration (that's yoraito-erp's job)
- No AI that calculates numbers (AI proposes, code executes)
- No real-time sync (batch sync with scheduling is fine for v1)
- No payment processing
- No multi-user collaboration (single-user first, multi-tenant in v2)
- No mobile app (responsive web first)
- No e-signing (use existing e-sign tools)
