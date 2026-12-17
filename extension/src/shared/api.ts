import type {
  AnalyticsOverview,
  AuthState,
  BackendHealth,
  CampaignActionResponse,
  CampaignActionType,
  CampaignCreatePayload,
  CampaignDetailResponse,
  CampaignReport,
  CampaignSummary,
  ContactListDetailResponse,
  ContactListSummary,
  EmailTemplateSummary,
  FollowupSequenceItem,
  ImportContactsResponse,
  MailMergePreviewPayload,
  MailMergePreviewResponse,
  RuntimeRequest,
  RuntimeResponse,
  SendingProfileSummary,
  SheetMetadataResponse,
  SuppressionEntrySummary,
  TemplateAnalyzeResponse,
  TestSendPayload,
  TestSendResult,
} from './types';

function sendRuntimeMessage<T>(message: RuntimeRequest): Promise<RuntimeResponse<T>> {
  return new Promise((resolve) => {
    try {
      if (!chrome?.runtime?.id) {
        resolve({ ok: false, error: 'Extension was reloaded — refresh Gmail tab (F5).' });
        return;
      }
      chrome.runtime.sendMessage(message, (response: RuntimeResponse<T> | undefined) => {
        if (chrome.runtime.lastError) {
          resolve({ ok: false, error: chrome.runtime.lastError.message });
          return;
        }
        resolve(response ?? { ok: false, error: 'Empty response from service worker' });
      });
    } catch (err) {
      resolve({
        ok: false,
        error:
          err instanceof Error
            ? err.message
            : 'Extension context invalidated — refresh Gmail tab (F5).',
      });
    }
  });
}

export function checkBackendHealth(): Promise<RuntimeResponse<BackendHealth>> {
  return sendRuntimeMessage<BackendHealth>({ type: 'CHECK_HEALTH' });
}

export function getExtensionSettings(): Promise<RuntimeResponse<{ backendUrl: string }>> {
  return sendRuntimeMessage<{ backendUrl: string }>({ type: 'GET_SETTINGS' });
}

export function saveExtensionSettings(
  backendUrl: string
): Promise<RuntimeResponse<{ backendUrl: string }>> {
  return sendRuntimeMessage<{ backendUrl: string }>({
    type: 'SAVE_SETTINGS',
    backendUrl,
  });
}

export function getAuthState(): Promise<RuntimeResponse<AuthState>> {
  return sendRuntimeMessage<AuthState>({ type: 'GET_AUTH_STATE' });
}

export function startGoogleOAuth(includeSheets = true): Promise<RuntimeResponse<AuthState>> {
  return sendRuntimeMessage<AuthState>({ type: 'START_GOOGLE_OAUTH', includeSheets });
}

export function linkGoogleSender(includeSheets = false): Promise<RuntimeResponse<AuthState>> {
  return sendRuntimeMessage<AuthState>({ type: 'LINK_GOOGLE_SENDER', includeSheets });
}

export function refreshProfile(): Promise<RuntimeResponse<AuthState>> {
  return sendRuntimeMessage<AuthState>({ type: 'REFRESH_PROFILE' });
}

export function logoutExtension(): Promise<RuntimeResponse<AuthState>> {
  return sendRuntimeMessage<AuthState>({ type: 'LOGOUT' });
}

export function disconnectGoogleAccount(
  googleAccountId: string
): Promise<RuntimeResponse<AuthState>> {
  return sendRuntimeMessage<AuthState>({
    type: 'DISCONNECT_GOOGLE',
    googleAccountId,
  });
}

export function sendTestEmail(
  payload: TestSendPayload
): Promise<RuntimeResponse<TestSendResult>> {
  return sendRuntimeMessage<TestSendResult>({
    type: 'SEND_TEST_EMAIL',
    payload,
  });
}

export function listContactLists(): Promise<RuntimeResponse<ContactListSummary[]>> {
  return sendRuntimeMessage<ContactListSummary[]>({ type: 'LIST_CONTACT_LISTS' });
}

export function getContactListDetail(
  listId: string
): Promise<RuntimeResponse<ContactListDetailResponse>> {
  return sendRuntimeMessage<ContactListDetailResponse>({
    type: 'GET_LIST_DETAIL',
    listId,
  });
}

export function importCsvContacts(
  filename: string,
  csvText: string,
  listName?: string
): Promise<RuntimeResponse<ImportContactsResponse>> {
  return sendRuntimeMessage<ImportContactsResponse>({
    type: 'IMPORT_CSV',
    filename,
    csvText,
    listName,
  });
}

export function inspectGoogleSheet(
  spreadsheetIdOrUrl: string,
  sheetName?: string
): Promise<RuntimeResponse<SheetMetadataResponse>> {
  return sendRuntimeMessage<SheetMetadataResponse>({
    type: 'INSPECT_SHEET',
    spreadsheetIdOrUrl,
    sheetName,
  });
}

export function importGoogleSheet(
  spreadsheetIdOrUrl: string,
  sheetName?: string,
  listName?: string
): Promise<RuntimeResponse<ImportContactsResponse>> {
  return sendRuntimeMessage<ImportContactsResponse>({
    type: 'IMPORT_SHEET',
    spreadsheetIdOrUrl,
    sheetName,
    listName,
  });
}

export function previewMailMerge(
  payload: MailMergePreviewPayload
): Promise<RuntimeResponse<MailMergePreviewResponse>> {
  return sendRuntimeMessage<MailMergePreviewResponse>({
    type: 'PREVIEW_MERGE',
    payload,
  });
}

export function listCampaigns(): Promise<RuntimeResponse<CampaignSummary[]>> {
  return sendRuntimeMessage<CampaignSummary[]>({ type: 'LIST_CAMPAIGNS' });
}

export function getCampaignDetail(
  campaignId: string
): Promise<RuntimeResponse<CampaignDetailResponse>> {
  return sendRuntimeMessage<CampaignDetailResponse>({ type: 'GET_CAMPAIGN_DETAIL', campaignId });
}

export function createCampaign(
  payload: CampaignCreatePayload
): Promise<RuntimeResponse<CampaignSummary>> {
  return sendRuntimeMessage<CampaignSummary>({ type: 'CREATE_CAMPAIGN', payload });
}

export function performCampaignAction(
  campaignId: string,
  action: CampaignActionType
): Promise<RuntimeResponse<CampaignActionResponse>> {
  return sendRuntimeMessage<CampaignActionResponse>({
    type: 'CAMPAIGN_ACTION',
    campaignId,
    action,
  });
}

export function getAnalyticsOverview(): Promise<RuntimeResponse<AnalyticsOverview>> {
  return sendRuntimeMessage<AnalyticsOverview>({ type: 'GET_ANALYTICS_OVERVIEW' });
}

export function getCampaignReport(
  campaignId: string
): Promise<RuntimeResponse<CampaignReport>> {
  return sendRuntimeMessage<CampaignReport>({ type: 'GET_CAMPAIGN_REPORT', campaignId });
}

export function syncMailbox(): Promise<
  RuntimeResponse<{ replies_matched: number; bounces_matched: number; followups_cancelled: number }>
> {
  return sendRuntimeMessage({ type: 'SYNC_MAILBOX' });
}

export function analyzeTemplate(
  subjectTemplate: string,
  htmlBodyTemplate: string
): Promise<RuntimeResponse<TemplateAnalyzeResponse>> {
  return sendRuntimeMessage<TemplateAnalyzeResponse>({
    type: 'ANALYZE_TEMPLATE',
    subjectTemplate,
    htmlBodyTemplate,
  });
}

export function listSavedTemplates(): Promise<RuntimeResponse<EmailTemplateSummary[]>> {
  return sendRuntimeMessage<EmailTemplateSummary[]>({ type: 'LIST_TEMPLATES' });
}

export function listSendingProfiles(): Promise<RuntimeResponse<SendingProfileSummary[]>> {
  return sendRuntimeMessage<SendingProfileSummary[]>({ type: 'LIST_PROVIDERS' });
}

export function createSmtpProvider(payload: {
  name: string;
  sender_email: string;
  host: string;
  port: number;
  username: string;
  password: string;
}): Promise<RuntimeResponse<SendingProfileSummary>> {
  return sendRuntimeMessage<SendingProfileSummary>({ type: 'CREATE_SMTP_PROVIDER', payload });
}

export function deleteProvider(providerId: string): Promise<RuntimeResponse<void>> {
  return sendRuntimeMessage<void>({ type: 'DELETE_PROVIDER', providerId });
}

export function deleteContactList(listId: string): Promise<RuntimeResponse<void>> {
  return sendRuntimeMessage<void>({ type: 'DELETE_CONTACT_LIST', listId });
}

export function createSavedTemplate(payload: {
  name: string;
  subject_template: string;
  html_body_template: string;
}): Promise<RuntimeResponse<EmailTemplateSummary>> {
  return sendRuntimeMessage<EmailTemplateSummary>({ type: 'CREATE_TEMPLATE', payload });
}

export function deleteSavedTemplate(templateId: string): Promise<RuntimeResponse<void>> {
  return sendRuntimeMessage<void>({ type: 'DELETE_TEMPLATE', templateId });
}

export function listSuppression(): Promise<RuntimeResponse<SuppressionEntrySummary[]>> {
  return sendRuntimeMessage<SuppressionEntrySummary[]>({ type: 'LIST_SUPPRESSION' });
}

export function addSuppression(
  email: string,
  reason: 'manual' | 'unsubscribe' | 'bounce' = 'manual'
): Promise<RuntimeResponse<SuppressionEntrySummary>> {
  return sendRuntimeMessage<SuppressionEntrySummary>({ type: 'ADD_SUPPRESSION', email, reason });
}

export function deleteSuppression(entryId: string): Promise<RuntimeResponse<void>> {
  return sendRuntimeMessage<void>({ type: 'DELETE_SUPPRESSION', entryId });
}

export function listFollowups(campaignId: string): Promise<RuntimeResponse<FollowupSequenceItem[]>> {
  return sendRuntimeMessage<FollowupSequenceItem[]>({ type: 'LIST_FOLLOWUPS', campaignId });
}

export function addFollowup(
  campaignId: string,
  payload: {
    step_number: number;
    delay_hours: number;
    subject_template?: string;
    html_body_template: string;
    stop_on_open?: boolean;
    stop_on_click?: boolean;
    send_to_everyone?: boolean;
    new_thread?: boolean;
  }
): Promise<RuntimeResponse<FollowupSequenceItem>> {
  return sendRuntimeMessage<FollowupSequenceItem>({ type: 'ADD_FOLLOWUP', campaignId, payload });
}

export function exportPrivacyData(): Promise<RuntimeResponse<Record<string, unknown>>> {
  return sendRuntimeMessage<Record<string, unknown>>({ type: 'EXPORT_PRIVACY_DATA' });
}

export function configureTrackingUrl(
  publicBaseUrl?: string
): Promise<
  RuntimeResponse<{
    public_base_url: string;
    is_local_tracking_url: boolean;
    reachable: boolean;
    status_code: number | null;
    error_detail: string | null;
  }>
> {
  return sendRuntimeMessage({ type: 'CONFIGURE_TRACKING_URL', publicBaseUrl });
}
