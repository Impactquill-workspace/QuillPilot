const DEFAULT_API_BASE = 'http://localhost:8000';

export function getApiBase(): string {
  return (localStorage.getItem('quillpilot_api_base') || DEFAULT_API_BASE).replace(/\/+$/, '');
}

export function getSessionToken(): string | null {
  return localStorage.getItem('quillpilot_session_token');
}

export function setSessionToken(token: string | null): void {
  if (token) {
    localStorage.setItem('quillpilot_session_token', token);
  } else {
    localStorage.removeItem('quillpilot_session_token');
  }
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  requireAuth = true
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(options.headers as Record<string, string> | undefined),
  };
  if (options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  if (requireAuth) {
    const token = getSessionToken();
    if (!token) {
      throw new Error('Not signed in');
    }
    headers.Authorization = `Bearer ${token}`;
  }

  const resp = await fetch(`${getApiBase()}${path}`, { ...options, headers });
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const err = (await resp.json()) as { detail?: string };
      if (err.detail) message = err.detail;
    } catch {
      // ignore non-json
    }
    throw new Error(message);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export function consumeTokenFromUrlHash(): string | null {
  const hash = window.location.hash || '';
  if (!hash.startsWith('#token=')) {
    return null;
  }
  const rawAfterToken = hash.slice('#token='.length);
  const ampIdx = rawAfterToken.indexOf('&');
  const encodedToken = ampIdx >= 0 ? rawAfterToken.slice(0, ampIdx) : rawAfterToken;
  const token = decodeURIComponent(encodedToken);
  if (token) {
    setSessionToken(token);
  }
  window.history.replaceState(null, '', window.location.pathname + window.location.search);
  return token || null;
}

export function consumeInitialViewFromUrl(): string | null {
  const hash = window.location.hash || '';
  const search = new URLSearchParams(window.location.search);
  const qView = search.get('view');
  if (qView) {
    return qView;
  }
  const match = hash.match(/(?:^|[#&])view=([^&]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

export interface OverviewData {
  total_campaigns: number;
  total_sent: number;
  total_replies: number;
  total_bounces: number;
  total_unsubscribes: number;
  estimated_opens: number;
  estimated_clicks: number;
  suppressed_count: number;
  public_base_url?: string;
  is_local_tracking_url?: boolean;
  tracking_disclaimer: string;
}

export interface CampaignStats {
  total_recipients: number;
  pending: number;
  queued: number;
  sending: number;
  sent: number;
  draft_created: number;
  failed: number;
  cancelled: number;
  ambiguous: number;
  unique_opens?: number;
  total_opens?: number;
  unique_clicks?: number;
  total_clicks?: number;
  replies?: number;
  bounces?: number;
  unsubscribes?: number;
}

export interface CampaignSummary {
  id: string;
  name: string;
  subject_template?: string;
  status: string;
  provider_type: string;
  action_mode: 'send' | 'drafts';
  track_opens: boolean;
  track_clicks: boolean;
  created_at: string;
  stats: CampaignStats;
}

export interface CampaignRecipientDetail {
  id: string;
  email: string;
  rendered_subject: string;
  status: string;
  last_error: string | null;
  sent_at: string | null;
  replied_at: string | null;
  bounced_at: string | null;
  unsubscribed_at: string | null;
  open_count: number;
  click_count: number;
}

export interface CampaignDetailResponse {
  campaign: CampaignSummary;
  recipients: CampaignRecipientDetail[];
  followups: FollowupStep[];
}

export interface EmailEventSummary {
  id: string;
  email: string;
  event_type: string;
  occurred_at: string;
  event_metadata: Record<string, unknown>;
}

export interface CampaignReport {
  campaign_id: string;
  campaign_name: string;
  status: string;
  stats: CampaignStats;
  estimated_unique_opens: number;
  estimated_total_opens: number;
  estimated_unique_clicks: number;
  estimated_total_clicks: number;
  replies: number;
  bounces: number;
  unsubscribes: number;
  tracking_disclaimer: string;
  recent_events: EmailEventSummary[];
}

export interface FollowupStep {
  id: string;
  step_number: number;
  delay_hours: number;
  subject_template: string | null;
  html_body_template: string;
  stop_on_reply?: boolean;
  stop_on_bounce?: boolean;
  stop_on_unsubscribe?: boolean;
  stop_on_open?: boolean;
  stop_on_click?: boolean;
  send_to_everyone?: boolean;
  new_thread?: boolean;
}

export interface ContactListSummary {
  id: string;
  name: string;
  source_type: string;
  source_metadata: Record<string, unknown>;
  contact_count: number;
  created_at: string;
}

export interface ContactSummary {
  id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  company: string | null;
  custom_fields: Record<string, unknown>;
  validation_status: string;
}

export interface ContactListDetailResponse {
  contact_list: ContactListSummary;
  contacts: ContactSummary[];
  total_contacts: number;
  available_fields: string[];
}

export interface EmailTemplateSummary {
  id: string;
  name: string;
  subject_template: string;
  html_body_template: string;
  text_body_template: string | null;
  variables: string[];
  created_at: string;
  updated_at: string;
}

export interface SuppressionEntry {
  id: string;
  email: string;
  reason: string;
  source: string;
  created_at: string;
}

export interface UserProfile {
  user: { id: string; email: string; full_name: string | null };
  google_accounts: Array<{ id: string; email: string; is_connected: boolean; scopes: string[] }>;
}

export interface SendingProfile {
  id: string;
  name: string;
  provider_type: 'smtp' | 'ses';
  sender_email: string;
  config: Record<string, unknown>;
  daily_limit: number;
  is_active: boolean;
}

export const dashboardApi = {
  initGoogleAuth: () =>
    apiRequest<{ login_id: string; auth_url: string }>(
      '/api/v1/auth/google/init?include_sheets=true&include_gmail_read=true&include_gmail_compose=true',
      { method: 'POST' },
      false
    ),
  pollGoogleAuth: (loginId: string) =>
    apiRequest<{ status: string; access_token?: string; error_message?: string }>(
      `/api/v1/auth/google/poll/${loginId}`,
      {},
      false
    ),
  getProfile: () => apiRequest<UserProfile>('/api/v1/auth/me'),
  getOverview: () => apiRequest<OverviewData>('/api/v1/analytics/overview'),
  listCampaigns: () => apiRequest<CampaignSummary[]>('/api/v1/campaigns'),
  getCampaignDetail: (id: string) => apiRequest<CampaignDetailResponse>(`/api/v1/campaigns/${id}`),
  getCampaignReport: (id: string) => apiRequest<CampaignReport>(`/api/v1/analytics/campaigns/${id}`),
  listFollowups: (id: string) => apiRequest<FollowupStep[]>(`/api/v1/campaigns/${id}/followups`),
  addFollowup: (
    id: string,
    body: {
      step_number: number;
      delay_hours: number;
      html_body_template: string;
      subject_template?: string;
      stop_on_reply?: boolean;
      stop_on_open?: boolean;
      stop_on_click?: boolean;
      send_to_everyone?: boolean;
      new_thread?: boolean;
    }
  ) =>
    apiRequest<FollowupStep>(`/api/v1/campaigns/${id}/followups`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  campaignAction: (id: string, action: 'start' | 'pause' | 'resume' | 'cancel' | 'retry-failed') =>
    apiRequest(`/api/v1/campaigns/${id}/${action}`, { method: 'POST' }),
  listSuppression: () => apiRequest<SuppressionEntry[]>('/api/v1/analytics/suppression'),
  addSuppression: (email: string, reason: 'manual' | 'unsubscribe' | 'bounce' = 'manual') =>
    apiRequest<SuppressionEntry>('/api/v1/analytics/suppression', {
      method: 'POST',
      body: JSON.stringify({ email, reason }),
    }),
  deleteSuppression: (id: string) =>
    apiRequest<void>(`/api/v1/analytics/suppression/${id}`, { method: 'DELETE' }),
  syncMailbox: () =>
    apiRequest<{ replies_matched: number; bounces_matched: number; followups_cancelled: number }>(
      '/api/v1/analytics/sync-mailbox',
      { method: 'POST', body: JSON.stringify({}) }
    ),
  configureTrackingUrl: (public_base_url?: string) =>
    apiRequest<{
      public_base_url: string;
      is_local_tracking_url: boolean;
      reachable: boolean;
      status_code: number | null;
      error_detail: string | null;
    }>('/api/v1/analytics/tracking-url', {
      method: 'POST',
      body: JSON.stringify(public_base_url ? { public_base_url } : {}),
    }),
  listContactLists: () => apiRequest<ContactListSummary[]>('/api/v1/contacts/lists'),
  getContactListDetail: (id: string) =>
    apiRequest<ContactListDetailResponse>(`/api/v1/contacts/lists/${id}?limit=200`),
  createContactList: (name: string) =>
    apiRequest<ContactListSummary>('/api/v1/contacts/lists', {
      method: 'POST',
      body: JSON.stringify({ name }),
    }),
  deleteContactList: (id: string) =>
    apiRequest<void>(`/api/v1/contacts/lists/${id}`, { method: 'DELETE' }),
  importCsvContacts: async (filename: string, csvText: string, listName: string) => {
    const token = getSessionToken();
    if (!token) throw new Error('Not signed in');
    const form = new FormData();
    form.append('file', new Blob([csvText], { type: 'text/csv' }), filename);
    form.append('list_name', listName);
    const resp = await fetch(`${getApiBase()}/api/v1/contacts/import/csv`, {
      method: 'POST',
      headers: { Accept: 'application/json', Authorization: `Bearer ${token}` },
      body: form,
    });
    if (!resp.ok) {
      let message = `HTTP ${resp.status}`;
      try {
        const err = (await resp.json()) as { detail?: string };
        if (err.detail) message = err.detail;
      } catch {
        // ignore
      }
      throw new Error(message);
    }
    return (await resp.json()) as { contact_list: ContactListSummary; imported_count: number };
  },
  listTemplates: () => apiRequest<EmailTemplateSummary[]>('/api/v1/templates'),
  createTemplate: (body: {
    name: string;
    subject_template: string;
    html_body_template: string;
  }) =>
    apiRequest<EmailTemplateSummary>('/api/v1/templates', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateTemplate: (
    id: string,
    body: { name?: string; subject_template?: string; html_body_template?: string }
  ) =>
    apiRequest<EmailTemplateSummary>(`/api/v1/templates/${id}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  deleteTemplate: (id: string) =>
    apiRequest<void>(`/api/v1/templates/${id}`, { method: 'DELETE' }),
  listProviders: () => apiRequest<SendingProfile[]>('/api/v1/providers'),
  createSmtpProvider: (body: {
    name: string;
    sender_email: string;
    host: string;
    port: number;
    username: string;
    password: string;
  }) =>
    apiRequest<SendingProfile>('/api/v1/providers/smtp', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  createSesProvider: (body: {
    name: string;
    sender_email: string;
    region: string;
    access_key_id: string;
    secret_access_key: string;
  }) =>
    apiRequest<SendingProfile>('/api/v1/providers/ses', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  deleteProvider: (id: string) =>
    apiRequest<void>(`/api/v1/providers/${id}`, { method: 'DELETE' }),
  exportData: () => apiRequest<Record<string, unknown>>('/api/v1/privacy/export'),
  deleteAccount: () =>
    apiRequest<{ deleted: boolean; email: string }>('/api/v1/privacy/account', {
      method: 'DELETE',
      body: JSON.stringify({ confirm: 'DELETE_MY_ACCOUNT' }),
    }),
};
