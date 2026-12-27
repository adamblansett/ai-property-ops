# AI Property Operations Coordinator

> Open-source, self-hosted AI property operations coordinator for maintenance triage, vendor quote comparison, lease renewals, HITL resident notice workflows, and move-in/move-out inspections.

**Roadmap Stage:** Phase 3 — Engineering, Security, Customer & Operational Specialists · **Status:** Production Hardened (`v1.2.0`)

## Core Capabilities

- **Maintenance Request Triage & Signed Intake Webhook (`/api/v1/maintenance`):** Classifies resident repair requests into `emergency`/`urgent`/`routine` priority by trade category (`plumbing`, `hvac`, `electrical`, `general_maintenance`) and supports HMAC-SHA256 signed webhook intake (`/api/v1/maintenance/webhooks/intake`) with SLA escalation and owner capex gating.
- **Vendor Quote Comparison & Dispatch (`/api/v1/vendors`):** Compares competitive vendor bids by price, ETA, and warranty and awards work-order dispatches.
- **Lease Renewal & HITL Notice Gate (`/api/v1/leases`):** Tracks expiring leases across 30/60/90-day windows and enforces an explicit HTTP `409 Conflict` Human-in-the-Loop property-manager approval gate before dispatching formal legal/delinquency notices.
- **Move-In/Move-Out Inspections (`/api/v1/inspections`):** Records turnover checklist inspections, defect counts, condition notes, and proposed security-deposit deductions.
- **Celery Beat Scheduled Operational Sweeps (`/api/v1/workers`):** Runs periodic SLA breach escalation (`maintenance_sla_sweep`), 30/60/90-day lease renewal window checks (`lease_renewal_window_check`), pending turnover & vendor quote SLA sweeps (`turnover_and_quote_sla_sweep`), and SHA-256 audit-chain verification (`audit_chain_integrity_verify`), with `GET /api/v1/workers/schedules` and RBAC-protected `POST /api/v1/workers/tasks/{task_key}/run`.
- **Prometheus Observability (`/metrics`):** Rate-limit-exempt Prometheus `0.0.4` exposition endpoint reporting HTTP request counts/latency histograms, emergency work-order & lease-renewal gauges, HITL notice approval counters, worker execution counters, and live SHA-256 audit-chain integrity health (`property_ops_audit_chain_valid`).
- **Cryptographic Audit Trail & Resident PII Scrubbing (`/api/v1/audit`):** SHA-256 hash-chained audit ledger with chain verification plus deterministic resident PII redaction (`redact_pii`) prior to cloud LLM calls.
- **Playwright Chromium E2E Testing (`frontend/e2e/`):** Deterministic route-intercepted browser E2E suite verifying dashboard KPIs, maintenance triage/vendor dispatch, HTTP 409 HITL lease-notice approval gating, and audit-chain verification in CI.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the domain module plan.

## License

Licensed under the [MIT License](LICENSE).
