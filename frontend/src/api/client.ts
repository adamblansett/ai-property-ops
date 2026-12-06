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
} from '../types/propertyOps';

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody.detail) detail = errBody.detail;
    } catch {
      // ignore parse failures
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const propertyOpsApi = {
  getHealth: () => requestJson<HealthStatus>('/api/v1/health'),
  getSummary: () => requestJson<DashboardSummary>('/api/v1/dashboard/summary'),
  listTickets: () => requestJson<MaintenanceTicket[]>('/api/v1/maintenance'),
  triageTicket: (payload: {
    unit_label: string;
    resident_name: string;
    issue_title: string;
    description: string;
  }) =>
    requestJson<MaintenanceTicket>('/api/v1/maintenance/triage', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listQuotes: () => requestJson<VendorQuote[]>('/api/v1/vendors/quotes'),
  listDispatches: () => requestJson<WorkOrderDispatch[]>('/api/v1/vendors/dispatches'),
  dispatchQuote: (quoteId: string) =>
    requestJson<WorkOrderDispatch>(`/api/v1/vendors/quotes/${quoteId}/dispatch`, {
      method: 'POST',
      body: JSON.stringify({ scheduled_window: 'Tomorrow 09:00-12:00', notes: 'Approved bid' }),
    }),
  listLeases: () => requestJson<LeaseRecord[]>('/api/v1/leases'),
  listNotices: () => requestJson<TenantNotice[]>('/api/v1/leases/notices'),
  approveNotice: (id: string, approved_by: string) =>
    requestJson<TenantNotice>(`/api/v1/leases/notices/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ approved_by }),
    }),
  sendNotice: (id: string) =>
    requestJson<TenantNotice>(`/api/v1/leases/notices/${id}/send`, { method: 'POST' }),
  listInspections: () => requestJson<InspectionChecklist[]>('/api/v1/inspections'),
  listAuditLogs: () => requestJson<AuditLogEntry[]>('/api/v1/audit'),
  verifyAudit: () => requestJson<AuditVerifyResult>('/api/v1/audit/verify'),
};
