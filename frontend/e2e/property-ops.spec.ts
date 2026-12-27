import { expect, test, type Page } from '@playwright/test';

interface MockState {
  tickets: Array<{
    id: string;
    unit_label: string;
    resident_name: string;
    issue_title: string;
    description: string;
    urgency: string;
    trade_category: string;
    ai_guidance: string;
    status: string;
  }>;
  quotes: Array<{
    id: string;
    ticket_id: string;
    vendor_name: string;
    trade_category: string;
    quote_amount: number;
    eta_hours: number;
    warranty_days: number;
    status: string;
  }>;
  dispatches: Array<{
    id: string;
    vendor_name: string;
    scheduled_window: string;
    notes: string;
    status: string;
  }>;
  leases: Array<{
    id: string;
    unit_label: string;
    resident_name: string;
    monthly_rent: number;
    days_to_expiry: number;
    balance_due: number;
    renewal_status: string;
  }>;
  notices: Array<{
    id: string;
    unit_label: string;
    resident_name: string;
    notice_type: string;
    subject: string;
    body_preview: string;
    status: string;
    approved_by: string | null;
  }>;
  auditLogs: Array<{
    id: string;
    sequence_num: number;
    actor: string;
    action: string;
    summary: string;
  }>;
}

function createInitialMockState(): MockState {
  return {
    tickets: [
      {
        id: 't-1',
        unit_label: 'Oakwood #4B',
        resident_name: 'Jordan Alvarez',
        issue_title: 'Burst water supply valve under kitchen sink',
        description: 'Water leaking onto cabinet floor; main shutoff closed.',
        urgency: 'emergency',
        trade_category: 'plumbing',
        ai_guidance: '[mock] Emergency hazard: dispatch licensed emergency trade within 2 hours.',
        status: 'triaged',
      },
      {
        id: 't-2',
        unit_label: 'Maple Lofts #210',
        resident_name: 'Priya Nair',
        issue_title: 'AC condenser blowing warm air',
        description: 'Thermostat set to 68F; indoor temp holding at 81F.',
        urgency: 'urgent',
        trade_category: 'hvac',
        ai_guidance: '[mock] Urgent HVAC ticket: dispatch HVAC technician within 24 hours.',
        status: 'triaged',
      },
    ],
    quotes: [
      {
        id: 'q-1',
        ticket_id: 't-1',
        vendor_name: 'RapidFlow Plumbing LLC',
        trade_category: 'plumbing',
        quote_amount: 285.0,
        eta_hours: 2,
        warranty_days: 180,
        status: 'submitted',
      },
      {
        id: 'q-2',
        ticket_id: 't-2',
        vendor_name: 'Summit Climate Control',
        trade_category: 'hvac',
        quote_amount: 420.0,
        eta_hours: 6,
        warranty_days: 365,
        status: 'submitted',
      },
    ],
    dispatches: [],
    leases: [
      {
        id: 'l-1',
        unit_label: 'Cedar Court #108',
        resident_name: 'Devon Mercer',
        monthly_rent: 1980.0,
        days_to_expiry: 19,
        balance_due: 1980.0,
        renewal_status: 'delinquent_review',
      },
      {
        id: 'l-2',
        unit_label: 'Oakwood #4B',
        resident_name: 'Jordan Alvarez',
        monthly_rent: 2250.0,
        days_to_expiry: 44,
        balance_due: 0.0,
        renewal_status: 'renewal_window',
      },
    ],
    notices: [
      {
        id: 'n-1',
        unit_label: 'Oakwood #4B',
        resident_name: 'Jordan Alvarez',
        notice_type: '60_day_renewal_offer',
        subject: 'Lease Renewal Options — Oakwood #4B',
        body_preview: '12-month renewal rate proposal ($2,315/mo) queued for manager sign-off.',
        status: 'pending_approval',
        approved_by: null,
      },
    ],
    auditLogs: [
      {
        id: 'a-2',
        sequence_num: 2,
        actor: 'ai-property-ops-triage',
        action: 'ticket_triaged',
        summary: 'Triaged Oakwood #4B burst water supply valve as emergency/plumbing',
      },
      {
        id: 'a-1',
        sequence_num: 1,
        actor: 'ai-property-ops-bootstrap',
        action: 'portfolio_seeded',
        summary: 'Initialized work orders, vendor bids, lease renewals, notices, and turnover.',
      },
    ],
  };
}

async function installPropertyOpsMocks(page: Page, state: MockState): Promise<void> {
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();

    if (path === '/api/v1/health' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          status: 'ok',
          service: 'ai-property-ops',
          app_name: 'AI Property Operations Coordinator',
          version: '1.2.0',
          environment: 'test',
          llm_provider: 'mock',
        }),
      });
      return;
    }

    if (path === '/api/v1/dashboard/summary' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          open_tickets: state.tickets.filter((t) => t.status !== 'resolved').length,
          emergency_tickets: state.tickets.filter((t) => t.urgency === 'emergency').length,
          pending_quotes: state.quotes.filter((q) => q.status === 'submitted').length,
          expiring_leases_60d: state.leases.filter((l) => l.days_to_expiry <= 60).length,
          pending_hitl_notices: state.notices.filter((n) => n.status === 'pending_approval').length,
          sent_notices: state.notices.filter((n) => n.status === 'sent').length,
          completed_inspections: 1,
          total_proposed_deductions_usd: 165.0,
        }),
      });
      return;
    }

    if (path === '/api/v1/maintenance' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(state.tickets),
      });
      return;
    }

    if (path === '/api/v1/maintenance/triage' && method === 'POST') {
      const body = req.postDataJSON() as {
        unit_label: string;
        resident_name: string;
        issue_title: string;
        description: string;
      };
      const created = {
        id: `t-${state.tickets.length + 1}`,
        unit_label: body.unit_label,
        resident_name: body.resident_name,
        issue_title: body.issue_title,
        description: body.description,
        urgency: 'emergency',
        trade_category: 'hvac',
        ai_guidance: '[mock] Emergency no-heat hazard: dispatch HVAC technician immediately.',
        status: 'triaged',
      };
      state.tickets.unshift(created);
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify(created),
      });
      return;
    }

    if (path === '/api/v1/vendors/quotes' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(state.quotes),
      });
      return;
    }

    if (path === '/api/v1/vendors/dispatches' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(state.dispatches),
      });
      return;
    }

    const dispatchMatch = path.match(/^\/api\/v1\/vendors\/quotes\/([^/]+)\/dispatch$/);
    if (dispatchMatch && method === 'POST') {
      const quote = state.quotes.find((q) => q.id === dispatchMatch[1]);
      if (quote) {
        quote.status = 'awarded';
        const dispatch = {
          id: `d-${state.dispatches.length + 1}`,
          vendor_name: quote.vendor_name,
          scheduled_window: 'Tomorrow 09:00-12:00',
          notes: 'Approved bid',
          status: 'dispatched',
        };
        state.dispatches.unshift(dispatch);
        await route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify(dispatch),
        });
        return;
      }
    }

    if (path === '/api/v1/leases' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(state.leases),
      });
      return;
    }

    if (path === '/api/v1/leases/notices' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(state.notices),
      });
      return;
    }

    const approveMatch = path.match(/^\/api\/v1\/leases\/notices\/([^/]+)\/approve$/);
    if (approveMatch && method === 'POST') {
      const body = req.postDataJSON() as { approved_by: string };
      const notice = state.notices.find((n) => n.id === approveMatch[1]);
      if (notice) {
        notice.status = 'approved';
        notice.approved_by = body.approved_by;
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(notice),
        });
        return;
      }
    }

    const sendMatch = path.match(/^\/api\/v1\/leases\/notices\/([^/]+)\/send$/);
    if (sendMatch && method === 'POST') {
      const notice = state.notices.find((n) => n.id === sendMatch[1]);
      if (notice) {
        if (notice.status !== 'approved' || !notice.approved_by) {
          await route.fulfill({
            status: 409,
            contentType: 'application/json',
            body: JSON.stringify({
              detail: `HITL property-manager approval required before sending formal '${notice.notice_type}' notice to ${notice.unit_label}.`,
            }),
          });
          return;
        }
        notice.status = 'sent';
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(notice),
        });
        return;
      }
    }

    if (path === '/api/v1/inspections' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([
          {
            id: 'i-1',
            unit_label: 'Maple Lofts #115',
            inspection_type: 'move_out',
            items_checked: 24,
            defects_found: 2,
            proposed_deduction_usd: 165.0,
            condition_notes: 'Bedroom carpet steam cleaning ($110) and blind slat replacement ($55).',
            status: 'completed',
          },
        ]),
      });
      return;
    }

    if (path === '/api/v1/audit' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(state.auditLogs),
      });
      return;
    }

    if (path === '/api/v1/audit/verify' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          valid: true,
          total_entries: state.auditLogs.length,
          latest_hash: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
          broken_at_sequence: null,
        }),
      });
      return;
    }

    await route.fulfill({ status: 404, contentType: 'application/json', body: '{}' });
  });
}

test.describe('AI Property Operations Coordinator E2E', () => {
  test('renders Property Ops dashboard KPIs and healthy API status', async ({ page }) => {
    const state = createInitialMockState();
    await installPropertyOpsMocks(page, state);

    await page.goto('/');
    await expect(
      page.getByRole('heading', { name: 'AI Property Operations Coordinator' }),
    ).toBeVisible();
    await expect(page.getByText('API Healthy (mock)')).toBeVisible();

    await expect(page.getByText('Open Work Orders')).toBeVisible();
    await expect(page.getByText('Pending Vendor Quotes')).toBeVisible();
    await expect(page.getByText('Expiring Leases (60d)')).toBeVisible();
    await expect(page.getByText('Pending HITL Notices')).toBeVisible();

    const openOrdersCard = page.locator('div', { hasText: /^Open Work Orders/ }).first();
    await expect(openOrdersCard).toContainText('2');
    const pendingNoticesCard = page.locator('div', { hasText: /^Pending HITL Notices/ }).first();
    await expect(pendingNoticesCard).toContainText('1');
  });

  test('triages an emergency maintenance ticket and dispatches a vendor quote', async ({
    page,
  }) => {
    const state = createInitialMockState();
    await installPropertyOpsMocks(page, state);

    await page.goto('/');
    await page.getByRole('button', { name: 'Maintenance Triage' }).click();
    await expect(page.getByText(/Oakwood #4B/)).toBeVisible();

    await page.getByLabel('Unit').fill('Elm #3A');
    await page.getByLabel('Resident').fill('Samira Patel');
    await page.getByLabel('Issue').fill('No heat in unit');
    await page.getByRole('button', { name: 'AI Triage Work Order' }).click();

    await expect(page.getByText('Triaged Elm #3A: emergency (hvac)')).toBeVisible();
    await expect(page.getByText(/Elm #3A · No heat in unit/)).toBeVisible();

    await page.getByRole('button', { name: 'Vendors & Quotes' }).click();
    await expect(page.getByText(/RapidFlow Plumbing LLC/)).toBeVisible();
    await page.getByRole('button', { name: 'Award & Dispatch' }).first().click();

    await expect(
      page.getByText('Dispatched RapidFlow Plumbing LLC · Tomorrow 09:00-12:00'),
    ).toBeVisible();
  });

  test('enforces HTTP 409 HITL lease renewal notice approval gate before sending', async ({
    page,
  }) => {
    const state = createInitialMockState();
    await installPropertyOpsMocks(page, state);

    await page.goto('/');
    await page.getByRole('button', { name: 'Leases & Notices' }).click();
    await expect(page.getByText('HITL Resident Notice Gate')).toBeVisible();
    await expect(page.getByText(/Lease Renewal Options — Oakwood #4B/)).toBeVisible();

    // Attempting to send before approval triggers HTTP 409 Conflict gate
    await page.getByRole('button', { name: 'Send Notice' }).click();
    await expect(
      page.getByText(
        "HITL property-manager approval required before sending formal '60_day_renewal_offer' notice to Oakwood #4B.",
      ),
    ).toBeVisible();
    await expect(page.getByText('pending_approval')).toBeVisible();

    // Grant explicit HITL manager approval, then send succeeds
    await page.getByLabel('Approver').fill('Senior Property Manager');
    await page.getByRole('button', { name: 'Approve Notice' }).click();
    await expect(page.getByText('approved')).toBeVisible();

    await page.getByRole('button', { name: 'Send Notice' }).click();
    await expect(page.getByText('sent')).toBeVisible();
  });

  test('verifies SHA-256 hash-chained audit trail integrity', async ({ page }) => {
    const state = createInitialMockState();
    await installPropertyOpsMocks(page, state);

    await page.goto('/');
    await page.getByRole('button', { name: 'Audit Trail' }).click();
    await expect(page.getByText('SHA-256 Hash-Chained Audit Trail')).toBeVisible();
    await expect(page.getByText(/#1 portfolio_seeded/)).toBeVisible();

    await page.getByRole('button', { name: 'Verify Chain' }).click();
    await expect(page.getByText('Valid: true')).toBeVisible();
  });
});
