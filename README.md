# AI Property Operations Coordinator

> Open-source, self-hosted AI property operations coordinator for maintenance triage, vendor quote comparison, lease renewals, HITL resident notice workflows, and move-in/move-out inspections.

**Roadmap Stage:** Phase 3 — Engineering, Security, Customer & Operational Specialists · **Status:** MVP Workbench Released (`v1.0.0`)

## Core Capabilities

- **Maintenance Request Triage (`/api/v1/maintenance`):** Classifies resident repair requests into `emergency`/`urgent`/`routine` priority and routes them by trade category (`plumbing`, `hvac`, `electrical`, `general_maintenance`).
- **Vendor Quote Comparison & Dispatch (`/api/v1/vendors`):** Compares competitive vendor bids by price, ETA, and warranty and awards work-order dispatches.
- **Lease Renewal & HITL Notice Gate (`/api/v1/leases`):** Tracks expiring leases and enforces an explicit HTTP `409 Conflict` Human-in-the-Loop property-manager approval gate before dispatching formal legal/delinquency notices.
- **Move-In/Move-Out Inspections (`/api/v1/inspections`):** Records turnover checklist inspections, defect counts, condition notes, and proposed security-deposit deductions.
- **Cryptographic Audit Trail & Resident PII Scrubbing (`/api/v1/audit`):** SHA-256 hash-chained audit ledger with chain verification plus deterministic resident PII redaction (`redact_pii`) prior to cloud LLM calls.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the domain module plan.

## License

Licensed under the [MIT License](LICENSE).
