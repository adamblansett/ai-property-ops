import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Building2,
  ClipboardCheck,
  FileSignature,
  LayoutDashboard,
  ShieldCheck,
  Wrench,
} from 'lucide-react';
import { propertyOpsApi } from './api/client';
import type {
  AuditLogEntry,
  AuditVerifyResult,
  DashboardSummary,
  HealthStatus,
  InspectionChecklist,
  LeaseRecord,
  MaintenanceTicket,
  TenantNotice,
  VendorQuote,
  WorkOrderDispatch,
} from './types/propertyOps';

type TabId = 'overview' | 'maintenance' | 'vendors' | 'leases' | 'inspections' | 'audit';

const TABS: Array<{ id: TabId; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'maintenance', label: 'Maintenance Triage', icon: Wrench },
  { id: 'vendors', label: 'Vendors & Quotes', icon: Building2 },
  { id: 'leases', label: 'Leases & Notices', icon: FileSignature },
  { id: 'inspections', label: 'Inspections', icon: ClipboardCheck },
  { id: 'audit', label: 'Audit Trail', icon: ShieldCheck },
];

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('overview');
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [offline, setOffline] = useState(false);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [tickets, setTickets] = useState<MaintenanceTicket[]>([]);
  const [quotes, setQuotes] = useState<VendorQuote[]>([]);
  const [dispatches, setDispatches] = useState<WorkOrderDispatch[]>([]);
  const [leases, setLeases] = useState<LeaseRecord[]>([]);
  const [notices, setNotices] = useState<TenantNotice[]>([]);
  const [inspections, setInspections] = useState<InspectionChecklist[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [auditVerify, setAuditVerify] = useState<AuditVerifyResult | null>(null);
  const [unitInput, setUnitInput] = useState('Birch #302');
  const [residentInput, setResidentInput] = useState('Taylor Brooks');
  const [issueInput, setIssueInput] = useState('Kitchen drain backup');
  const [approverInput, setApproverInput] = useState('Regional Manager');
  const [banner, setBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [sRes, tRes, qRes, dRes, lRes, nRes, iRes, aRes] = await Promise.all([
        propertyOpsApi.getSummary(),
        propertyOpsApi.listTickets(),
        propertyOpsApi.listQuotes(),
        propertyOpsApi.listDispatches(),
        propertyOpsApi.listLeases(),
        propertyOpsApi.listNotices(),
        propertyOpsApi.listInspections(),
        propertyOpsApi.listAuditLogs(),
      ]);
      setSummary(sRes);
      setTickets(tRes);
      setQuotes(qRes);
      setDispatches(dRes);
      setLeases(lRes);
      setNotices(nRes);
      setInspections(iRes);
      setAuditLogs(aRes);
    } catch {
      // handled gracefully in UI
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function boot() {
      try {
        const h = await propertyOpsApi.getHealth();
        if (!cancelled) {
          setHealth(h);
          setOffline(false);
          await refreshAll();
        }
      } catch {
        if (!cancelled) setOffline(true);
      }
    }
    void boot();
    return () => {
      cancelled = true;
    };
  }, [refreshAll]);

  async function handleTriage(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setBanner(null);
    try {
      const created = await propertyOpsApi.triageTicket({
        unit_label: unitInput,
        resident_name: residentInput,
        issue_title: issueInput,
        description: `${issueInput} reported by resident.`,
      });
      setBanner(`Triaged ${created.unit_label}: ${created.urgency} (${created.trade_category})`);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Triage failed');
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              Phase 3 — Self-Hosted Property Operations Workbench
            </p>
            <h1 className="mt-0.5 text-2xl font-bold tracking-tight">
              AI Property Operations Coordinator
            </h1>
          </div>
          <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3.5 py-1.5 text-xs font-medium">
            <Activity
              className={`h-3.5 w-3.5 ${
                health?.status === 'ok'
                  ? 'text-emerald-600'
                  : offline
                  ? 'text-amber-600'
                  : 'text-slate-400'
              }`}
            />
            <span>
              {health?.status === 'ok'
                ? `API Healthy (${health.llm_provider})`
                : offline
                ? 'Offline Preview'
                : 'Connecting...'}
            </span>
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-6">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium ${
                  activeTab === tab.id
                    ? 'border-indigo-600 text-indigo-700'
                    : 'border-transparent text-slate-600 hover:text-slate-900'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-6 py-6">
        {banner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs text-emerald-900">
            {banner}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-900">
            {errorMsg}
          </div>
        )}

        {activeTab === 'overview' && (
          <section className="grid gap-4 sm:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Open Work Orders</p>
              <p className="mt-1 text-2xl font-bold">{summary?.open_tickets ?? 0}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Pending Vendor Quotes</p>
              <p className="mt-1 text-2xl font-bold">{summary?.pending_quotes ?? 0}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Expiring Leases (60d)</p>
              <p className="mt-1 text-2xl font-bold text-amber-600">
                {summary?.expiring_leases_60d ?? 0}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Pending HITL Notices</p>
              <p className="mt-1 text-2xl font-bold text-indigo-600">
                {summary?.pending_hitl_notices ?? 0}
              </p>
            </div>
          </section>
        )}

        {activeTab === 'maintenance' && (
          <section className="space-y-4">
            <form
              onSubmit={(e) => void handleTriage(e)}
              className="grid gap-2 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-4"
            >
              <input
                aria-label="Unit"
                value={unitInput}
                onChange={(e) => setUnitInput(e.target.value)}
                className="rounded border border-slate-300 px-3 py-1.5 text-xs"
              />
              <input
                aria-label="Resident"
                value={residentInput}
                onChange={(e) => setResidentInput(e.target.value)}
                className="rounded border border-slate-300 px-3 py-1.5 text-xs"
              />
              <input
                aria-label="Issue"
                value={issueInput}
                onChange={(e) => setIssueInput(e.target.value)}
                className="rounded border border-slate-300 px-3 py-1.5 text-xs"
              />
              <button
                type="submit"
                className="rounded bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white"
              >
                AI Triage Work Order
              </button>
            </form>
            {tickets.map((t) => (
              <article key={t.id} className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
                <div className="flex justify-between font-semibold">
                  <span>
                    {t.unit_label} · {t.issue_title}
                  </span>
                  <span className="uppercase text-indigo-700">
                    {t.urgency} · {t.trade_category}
                  </span>
                </div>
                <p className="mt-1 text-slate-600">{t.ai_guidance}</p>
              </article>
            ))}
          </section>
        )}

        {activeTab === 'vendors' && (
          <section className="space-y-3">
            {quotes.map((q) => (
              <div key={q.id} className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
                <div className="flex items-center justify-between font-semibold">
                  <span>
                    {q.vendor_name} ({q.trade_category})
                  </span>
                  <span>
                    ${q.quote_amount.toFixed(2)} · ETA {q.eta_hours}h · {q.status}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void propertyOpsApi.dispatchQuote(q.id).then(refreshAll)}
                  className="mt-2 rounded bg-indigo-600 px-2.5 py-1 text-xs text-white"
                >
                  Award & Dispatch
                </button>
              </div>
            ))}
            {dispatches.map((d) => (
              <div key={d.id} className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs">
                Dispatched {d.vendor_name} · {d.scheduled_window}
              </div>
            ))}
          </section>
        )}

        {activeTab === 'leases' && (
          <section className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">HITL Resident Notice Gate</h2>
                <input
                  aria-label="Approver"
                  value={approverInput}
                  onChange={(e) => setApproverInput(e.target.value)}
                  className="rounded border border-slate-300 px-2 py-1 text-xs"
                />
              </div>
              {notices.map((n) => (
                <div key={n.id} className="rounded border border-slate-200 p-3">
                  <div className="flex justify-between font-semibold">
                    <span>
                      {n.unit_label} · {n.subject}
                    </span>
                    <span>{n.status}</span>
                  </div>
                  <p className="mt-1 text-slate-600">{n.body_preview}</p>
                  <div className="mt-2 flex gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        void propertyOpsApi.approveNotice(n.id, approverInput).then(refreshAll)
                      }
                      className="rounded bg-slate-800 px-2.5 py-1 text-white"
                    >
                      Approve Notice
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void propertyOpsApi
                          .sendNotice(n.id)
                          .then(refreshAll)
                          .catch((err) =>
                            setErrorMsg(err instanceof Error ? err.message : 'Blocked'),
                          )
                      }
                      className="rounded bg-indigo-600 px-2.5 py-1 text-white"
                    >
                      Send Notice
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-2 text-xs">
              <h2 className="text-sm font-semibold">Lease Renewals</h2>
              {leases.map((l) => (
                <div key={l.id} className="flex justify-between border-b border-slate-100 py-1.5">
                  <span>
                    {l.unit_label} ({l.resident_name})
                  </span>
                  <span>
                    ${l.monthly_rent}/mo · {l.days_to_expiry}d left
                  </span>
                </div>
              ))}
            </div>
          </section>
        )}

        {activeTab === 'inspections' && (
          <section className="space-y-3">
            {inspections.map((i) => (
              <div key={i.id} className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
                <p className="font-semibold">
                  {i.unit_label} · {i.inspection_type} · {i.defects_found} defects
                </p>
                <p className="mt-1 text-slate-600">
                  Proposed deduction: ${i.proposed_deduction_usd.toFixed(2)} — {i.condition_notes}
                </p>
              </div>
            ))}
          </section>
        )}

        {activeTab === 'audit' && (
          <section className="rounded-xl border border-slate-200 bg-white p-4 space-y-2 text-xs">
            <div className="flex justify-between">
              <h2 className="text-sm font-semibold">SHA-256 Hash-Chained Audit Trail</h2>
              <button
                type="button"
                onClick={() => void propertyOpsApi.verifyAudit().then(setAuditVerify)}
                className="rounded bg-slate-900 px-2.5 py-1 text-white"
              >
                Verify Chain
              </button>
            </div>
            {auditVerify && (
              <p className="text-emerald-700">Valid: {String(auditVerify.valid)}</p>
            )}
            {auditLogs.map((l) => (
              <div key={l.id} className="rounded bg-slate-50 p-2">
                #{l.sequence_num} {l.action}: {l.summary}
              </div>
            ))}
          </section>
        )}
      </main>
    </div>
  );
}
