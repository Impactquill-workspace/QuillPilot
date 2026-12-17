import {
  DEFAULT_BACKEND_URL,
  type AnalyticsOverview,
  type AuthState,
  type BackendHealth,
  type CampaignActionResponse,
  type CampaignCreatePayload,
  type CampaignDetailResponse,
  type CampaignReport,
  type CampaignSummary,
  type ContactListDetailResponse,
  type ContactListSummary,
  type EmailTemplateSummary,
  type GoogleAccountSummary,
  type ImportContactsResponse,
  type MailMergePreviewPayload,
  type MailMergePreviewResponse,
  type RuntimeRequest,
  type RuntimeResponse,
  type SendingProfileSummary,
  type SheetMetadataResponse,
  type SuppressionEntrySummary,
  type TemplateAnalyzeResponse,
  type TestSendPayload,
  type TestSendResult,
  type UserSummary,
} from '../shared/types';

const AUTH_STORAGE_KEYS = {
  sessionToken: 'sessionToken',
  user: 'user',
  googleAccounts: 'googleAccounts',
};

const EMPTY_AUTH_STATE: AuthState = {
  sessionToken: null,
  user: null,
  googleAccounts: [],
};

async function getBackendUrl(): Promise<string> {
  const stored = await chrome.storage.sync.get({ backendUrl: DEFAULT_BACKEND_URL });
  const raw = typeof stored.backendUrl === 'string' ? stored.backendUrl : DEFAULT_BACKEND_URL;
  return raw.replace(/\/+$/, '');
}

async function readAuthState(): Promise<AuthState> {
  const stored = await chrome.storage.local.get({
    [AUTH_STORAGE_KEYS.sessionToken]: null,
    [AUTH_STORAGE_KEYS.user]: null,
    [AUTH_STORAGE_KEYS.googleAccounts]: [],
  });
  return {
    sessionToken: (stored.sessionToken as string | null) ?? null,
    user: (stored.user as UserSummary | null) ?? null,
    googleAccounts: (stored.googleAccounts as GoogleAccountSummary[]) ?? [],
  };
}

async function writeAuthState(state: AuthState): Promise<void> {
  await chrome.storage.local.set({
    [AUTH_STORAGE_KEYS.sessionToken]: state.sessionToken,
    [AUTH_STORAGE_KEYS.user]: state.user,
    [AUTH_STORAGE_KEYS.googleAccounts]: state.googleAccounts,
  });
}

async function clearAuthState(): Promise<AuthState> {
  await writeAuthState(EMPTY_AUTH_STATE);
  return EMPTY_AUTH_STATE;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function extractErrorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string; error_message?: string };
    return body.detail || body.error_message || fallback;
  } catch {
    return fallback;
  }
}

async function authedJsonFetch<T>(
  path: string,
  options: { method?: string; body?: unknown } = {}
): Promise<RuntimeResponse<T>> {
  const current = await readAuthState();
  if (!current.sessionToken) {
    return { ok: false, error: 'Please connect your Google account first.' };
  }

  try {
    const baseUrl = await getBackendUrl();
    const headers: Record<string, string> = {
      Accept: 'application/json',
      Authorization: `Bearer ${current.sessionToken}`,
    };
    const init: RequestInit = {
      method: options.method ?? 'GET',
      headers,
    };
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }

    const resp = await fetch(`${baseUrl}${path}`, init);
    if (!resp.ok) {
      const message = await extractErrorMessage(resp, `Request failed (HTTP ${resp.status})`);
      return { ok: false, error: message };
    }

    if (resp.status === 204) {
      return { ok: true, data: undefined as T };
    }

    const data = (await resp.json()) as T;
    return { ok: true, data };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'Backend request failed',
    };
  }
}

async function handleCheckHealth(): Promise<RuntimeResponse<BackendHealth>> {
  try {
    const baseUrl = await getBackendUrl();
    const response = await fetch(`${baseUrl}/api/v1/health`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
    });

    if (!response.ok) {
      return { ok: false, error: `Backend returned HTTP ${response.status}` };
    }

    const data = (await response.json()) as BackendHealth;
    return { ok: true, data };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'Unable to reach backend',
    };
  }
}

async function handleStartGoogleOAuth(
  includeSheets = true,
  includeGmailRead = true,
  includeGmailCompose = true,
  mode: 'login' | 'link' = 'login'
): Promise<RuntimeResponse<AuthState>> {
  try {
    const baseUrl = await getBackendUrl();
    const params = new URLSearchParams();
    if (includeSheets) params.set('include_sheets', 'true');
    if (includeGmailRead) params.set('include_gmail_read', 'true');
    if (includeGmailCompose) params.set('include_gmail_compose', 'true');
    const query = params.toString() ? `?${params.toString()}` : '';

    const headers: Record<string, string> = { Accept: 'application/json' };
    let endpoint = '/api/v1/auth/google/init';
    if (mode === 'link') {
      const current = await readAuthState();
      if (!current.sessionToken) {
        return { ok: false, error: 'Please sign in first before linking another Gmail sender.' };
      }
      headers.Authorization = `Bearer ${current.sessionToken}`;
      endpoint = '/api/v1/auth/google/link';
    }

    const initResp = await fetch(`${baseUrl}${endpoint}${query}`, {
      method: 'POST',
      headers,
    });
    if (!initResp.ok) {
      const message = await extractErrorMessage(
        initResp,
        `Failed to initiate OAuth (HTTP ${initResp.status})`
      );
      return { ok: false, error: message };
    }

    const { login_id, auth_url } = (await initResp.json()) as {
      login_id: string;
      auth_url: string;
    };

    await chrome.tabs.create({ url: auth_url });

    const maxAttempts = 80;
    for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
      await sleep(1500);
      const pollResp = await fetch(`${baseUrl}/api/v1/auth/google/poll/${login_id}`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
      });

      if (!pollResp.ok) {
        continue;
      }

      const pollData = (await pollResp.json()) as {
        status: string;
        access_token?: string;
        user?: UserSummary;
        google_accounts?: GoogleAccountSummary[];
        error_message?: string;
      };

      if (pollData.status === 'completed' && pollData.access_token && pollData.user) {
        const nextState: AuthState = {
          sessionToken: pollData.access_token,
          user: pollData.user,
          googleAccounts: pollData.google_accounts ?? [],
        };
        await writeAuthState(nextState);
        return { ok: true, data: nextState };
      }

      if (pollData.status === 'failed' || pollData.status === 'expired') {
        return {
          ok: false,
          error: pollData.error_message ?? `Google OAuth ${pollData.status}`,
        };
      }
    }

    return { ok: false, error: 'Google sign-in timed out. Please try again.' };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'Google OAuth failed',
    };
  }
}

async function handleRefreshProfile(): Promise<RuntimeResponse<AuthState>> {
  const current = await readAuthState();
  if (!current.sessionToken) {
    return { ok: true, data: EMPTY_AUTH_STATE };
  }

  try {
    const baseUrl = await getBackendUrl();
    const resp = await fetch(`${baseUrl}/api/v1/auth/me`, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${current.sessionToken}`,
      },
    });

    if (resp.status === 401) {
      const cleared = await clearAuthState();
      return { ok: true, data: cleared };
    }

    if (!resp.ok) {
      const message = await extractErrorMessage(resp, `HTTP ${resp.status}`);
      return { ok: false, error: message };
    }

    const data = (await resp.json()) as {
      user: UserSummary;
      google_accounts: GoogleAccountSummary[];
    };

    const nextState: AuthState = {
      sessionToken: current.sessionToken,
      user: data.user,
      googleAccounts: data.google_accounts,
    };
    await writeAuthState(nextState);
    return { ok: true, data: nextState };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'Failed to refresh profile',
    };
  }
}

async function handleDisconnectGoogle(
  googleAccountId: string
): Promise<RuntimeResponse<AuthState>> {
  const res = await authedJsonFetch('/api/v1/auth/google/disconnect', {
    method: 'POST',
    body: { google_account_id: googleAccountId },
  });
  if (!res.ok) {
    return { ok: false, error: res.error };
  }
  return handleRefreshProfile();
}

async function handleImportCsv(
  filename: string,
  csvText: string,
  listName?: string
): Promise<RuntimeResponse<ImportContactsResponse>> {
  const current = await readAuthState();
  if (!current.sessionToken) {
    return { ok: false, error: 'Please connect your Google account first.' };
  }

  try {
    const baseUrl = await getBackendUrl();
    const form = new FormData();
    form.append('file', new Blob([csvText], { type: 'text/csv' }), filename);
    if (listName?.trim()) {
      form.append('list_name', listName.trim());
    }

    const resp = await fetch(`${baseUrl}/api/v1/contacts/import/csv`, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${current.sessionToken}`,
      },
      body: form,
    });

    if (!resp.ok) {
      const message = await extractErrorMessage(resp, `CSV import failed (HTTP ${resp.status})`);
      return { ok: false, error: message };
    }

    const data = (await resp.json()) as ImportContactsResponse;
    return { ok: true, data };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : 'CSV import failed',
    };
  }
}

async function handleMessage(message: RuntimeRequest): Promise<RuntimeResponse> {
  switch (message.type) {
    case 'CHECK_HEALTH':
      return handleCheckHealth();
    case 'GET_SETTINGS': {
      const backendUrl = await getBackendUrl();
      return { ok: true, data: { backendUrl } };
    }
    case 'SAVE_SETTINGS': {
      const normalized = message.backendUrl.trim().replace(/\/+$/, '') || DEFAULT_BACKEND_URL;
      await chrome.storage.sync.set({ backendUrl: normalized });
      return { ok: true, data: { backendUrl: normalized } };
    }
    case 'GET_AUTH_STATE': {
      const state = await readAuthState();
      return { ok: true, data: state };
    }
    case 'START_GOOGLE_OAUTH':
      return handleStartGoogleOAuth(message.includeSheets ?? true);
    case 'LINK_GOOGLE_SENDER':
      return handleStartGoogleOAuth(message.includeSheets ?? true, true, true, 'link');
    case 'REFRESH_PROFILE':
      return handleRefreshProfile();
    case 'LOGOUT':
      return { ok: true, data: await clearAuthState() };
    case 'DISCONNECT_GOOGLE':
      return handleDisconnectGoogle(message.googleAccountId);
    case 'SEND_TEST_EMAIL':
      return authedJsonFetch<TestSendResult>('/api/v1/emails/test-send', {
        method: 'POST',
        body: message.payload satisfies TestSendPayload,
      });
    case 'LIST_CONTACT_LISTS':
      return authedJsonFetch<ContactListSummary[]>('/api/v1/contacts/lists');
    case 'GET_LIST_DETAIL':
      return authedJsonFetch<ContactListDetailResponse>(
        `/api/v1/contacts/lists/${message.listId}?limit=200`
      );
    case 'DELETE_CONTACT_LIST':
      return authedJsonFetch<void>(`/api/v1/contacts/lists/${message.listId}`, {
        method: 'DELETE',
      });
    case 'IMPORT_CSV':
      return handleImportCsv(message.filename, message.csvText, message.listName);
    case 'INSPECT_SHEET':
      return authedJsonFetch<SheetMetadataResponse>('/api/v1/contacts/sheets/metadata', {
        method: 'POST',
        body: {
          spreadsheet_id_or_url: message.spreadsheetIdOrUrl,
          sheet_name: message.sheetName,
        },
      });
    case 'IMPORT_SHEET':
      return authedJsonFetch<ImportContactsResponse>('/api/v1/contacts/import/sheets', {
        method: 'POST',
        body: {
          spreadsheet_id_or_url: message.spreadsheetIdOrUrl,
          sheet_name: message.sheetName,
          list_name: message.listName,
        },
      });
    case 'PREVIEW_MERGE':
      return authedJsonFetch<MailMergePreviewResponse>('/api/v1/templates/preview', {
        method: 'POST',
        body: message.payload satisfies MailMergePreviewPayload,
      });
    case 'ANALYZE_TEMPLATE':
      return authedJsonFetch<TemplateAnalyzeResponse>('/api/v1/templates/analyze', {
        method: 'POST',
        body: {
          subject_template: message.subjectTemplate,
          html_body_template: message.htmlBodyTemplate,
        },
      });
    case 'LIST_TEMPLATES':
      return authedJsonFetch<EmailTemplateSummary[]>('/api/v1/templates');
    case 'CREATE_TEMPLATE':
      return authedJsonFetch<EmailTemplateSummary>('/api/v1/templates', {
        method: 'POST',
        body: message.payload,
      });
    case 'DELETE_TEMPLATE':
      return authedJsonFetch<void>(`/api/v1/templates/${message.templateId}`, {
        method: 'DELETE',
      });
    case 'LIST_PROVIDERS':
      return authedJsonFetch<SendingProfileSummary[]>('/api/v1/providers');
    case 'CREATE_SMTP_PROVIDER':
      return authedJsonFetch<SendingProfileSummary>('/api/v1/providers/smtp', {
        method: 'POST',
        body: message.payload,
      });
    case 'DELETE_PROVIDER':
      return authedJsonFetch<void>(`/api/v1/providers/${message.providerId}`, {
        method: 'DELETE',
      });
    case 'LIST_SUPPRESSION':
      return authedJsonFetch<SuppressionEntrySummary[]>('/api/v1/analytics/suppression');
    case 'ADD_SUPPRESSION':
      return authedJsonFetch<SuppressionEntrySummary>('/api/v1/analytics/suppression', {
        method: 'POST',
        body: { email: message.email, reason: message.reason },
      });
    case 'DELETE_SUPPRESSION':
      return authedJsonFetch<void>(`/api/v1/analytics/suppression/${message.entryId}`, {
        method: 'DELETE',
      });
    case 'LIST_FOLLOWUPS':
      return authedJsonFetch(`/api/v1/campaigns/${message.campaignId}/followups`);
    case 'ADD_FOLLOWUP':
      return authedJsonFetch(`/api/v1/campaigns/${message.campaignId}/followups`, {
        method: 'POST',
        body: message.payload,
      });
    case 'EXPORT_PRIVACY_DATA':
      return authedJsonFetch<Record<string, unknown>>('/api/v1/privacy/export');
    case 'CONFIGURE_TRACKING_URL':
      return authedJsonFetch('/api/v1/analytics/tracking-url', {
        method: 'POST',
        body: message.publicBaseUrl ? { public_base_url: message.publicBaseUrl } : {},
      });
    case 'LIST_CAMPAIGNS':
      return authedJsonFetch<CampaignSummary[]>('/api/v1/campaigns');
    case 'GET_CAMPAIGN_DETAIL':
      return authedJsonFetch<CampaignDetailResponse>(`/api/v1/campaigns/${message.campaignId}`);
    case 'CREATE_CAMPAIGN':
      return authedJsonFetch<CampaignSummary>('/api/v1/campaigns', {
        method: 'POST',
        body: message.payload satisfies CampaignCreatePayload,
      });
    case 'CAMPAIGN_ACTION':
      return authedJsonFetch<CampaignActionResponse>(
        `/api/v1/campaigns/${message.campaignId}/${message.action}`,
        { method: 'POST' }
      );
    case 'GET_ANALYTICS_OVERVIEW':
      return authedJsonFetch<AnalyticsOverview>('/api/v1/analytics/overview');
    case 'GET_CAMPAIGN_REPORT':
      return authedJsonFetch<CampaignReport>(`/api/v1/analytics/campaigns/${message.campaignId}`);
    case 'SYNC_MAILBOX':
      return authedJsonFetch('/api/v1/analytics/sync-mailbox', { method: 'POST', body: {} });
    default:
      return { ok: false, error: 'Unsupported message type' };
  }
}

chrome.runtime.onMessage.addListener((message: RuntimeRequest, _sender, sendResponse) => {
  handleMessage(message)
    .then(sendResponse)
    .catch((err) => {
      sendResponse({
        ok: false,
        error: err instanceof Error ? err.message : 'Unexpected background error',
      });
    });
  return true;
});
