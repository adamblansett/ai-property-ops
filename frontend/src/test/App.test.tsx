import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from '../App';

function createMockFetch() {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    const okJson = (data: unknown) => ({ ok: true, status: 200, json: async () => data });

    if (url.endsWith('/api/v1/health')) {
      return okJson({
        status: 'ok',
        service: 'ai-property-ops',
        app_name: 'AI Property Operations Coordinator',
        version: '1.0.0',
        environment: 'test',
        llm_provider: 'mock',
      });
    }
    if (url.endsWith('/api/v1/dashboard/summary')) {
      return okJson({
        open_tickets: 2,
        emergency_tickets: 1,
        pending_quotes: 2,
        expiring_leases_60d: 2,
        pending_hitl_notices: 2,
        sent_notices: 0,
        completed_inspections: 1,
        total_proposed_deductions_usd: 165,
      });
    }
    if (url.endsWith('/api/v1/maintenance')) {
      return okJson([
        {
          id: 't-1',
          unit_label: 'Oakwood #4B',
          resident_name: 'Jordan Alvarez',
          issue_title: 'Burst water supply valve',
          description: 'Water leak',
          urgency: 'emergency',
          trade_category: 'plumbing',
          ai_guidance: '[mock] Dispatch emergency plumbing trade',
          status: 'triaged',
        },
      ]);
    }
    return okJson([]);
  });
}

describe('AI Property Operations Coordinator workbench', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders live API health, KPIs, and maintenance triage tab', async () => {
    vi.stubGlobal('fetch', createMockFetch());
    const user = userEvent.setup();

    render(<App />);

    expect(
      screen.getByRole('heading', { name: 'AI Property Operations Coordinator' }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/API Healthy \(mock\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText('Open Work Orders')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Maintenance Triage/i }));
    await waitFor(() => {
      expect(screen.getByText(/Oakwood #4B/i)).toBeInTheDocument();
    });
  });
});
