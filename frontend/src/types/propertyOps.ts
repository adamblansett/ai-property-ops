export interface HealthStatus {
  status: string;
  service: string;
  app_name: string;
  version: string;
  environment: string;
  llm_provider: string;
}

export interface DashboardSummary {
  open_tickets: number;
  emergency_tickets: number;
  pending_quotes: number;
  expiring_leases_60d: number;
  pending_hitl_notices: number;
  sent_notices: number;
  completed_inspections: number;
  total_proposed_deductions_usd: number;
}

export interface MaintenanceTicket {
  id: string;
  unit_label: string;
  resident_name: string;
  issue_title: string;
  description: string;
  urgency: string;
  trade_category: string;
  ai_guidance: string;
  status: string;
}

export interface VendorQuote {
  id: string;
  ticket_id: string;
  vendor_name: string;
  trade_category: string;
  quote_amount: number;
  eta_hours: number;
  warranty_days: number;
  status: string;
}

export interface WorkOrderDispatch {
  id: string;
  vendor_name: string;
  scheduled_window: string;
  notes: string;
  status: string;
}

export interface LeaseRecord {
  id: string;
  unit_label: string;
  resident_name: string;
  monthly_rent: number;
  days_to_expiry: number;
  balance_due: number;
  renewal_status: string;
}

export interface TenantNotice {
  id: string;
  unit_label: string;
  resident_name: string;
  notice_type: string;
  subject: string;
  body_preview: string;
  status: string;
  approved_by: string | null;
}

export interface InspectionChecklist {
  id: string;
  unit_label: string;
  inspection_type: string;
  items_checked: number;
  defects_found: number;
  proposed_deduction_usd: number;
  condition_notes: string;
  status: string;
}

export interface AuditLogEntry {
  id: string;
  sequence_num: number;
  actor: string;
  action: string;
  summary: string;
}

export interface AuditVerifyResult {
  valid: boolean;
  total_entries: number;
}
