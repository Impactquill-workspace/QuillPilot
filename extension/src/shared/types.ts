export const DEFAULT_BACKEND_URL = 'http://localhost:8000';

export interface BackendHealth {
  status: string;
  service: string;
  environment: string;
  version: string;
}

export interface UserSummary {
  id: string;
  email: string;
  full_name: string | null;
}

export interface GoogleAccountSummary {
  id: string;
  email: string;
  display_name: string | null;
  picture_url: string | null;
  is_connected: boolean;
  scopes: string[];
}

export interface AuthState {
  sessionToken: string | null;
  user: UserSummary | null;
  googleAccounts: GoogleAccountSummary[];
}

export interface TestSendPayload {
  google_account_id?: string;
  contact_list_id?: string;
  to_email: string;
  subject: string;
  html_body: string;
  text_body?: string;
  reply_to?: string;
  action_mode?: 'send' | 'draft';
}

export interface TestSendResult {
  accepted: boolean;
  provider: string;
  sender_email: string;
  provider_message_id: string | null;
  thread_id: string | null;
  error_code: string | null;
  error_message: string | null;
}

export interface ContactListSummary {
  id: string;
  name: string;
  source_type: string;
  source_metadata: Record<string, unknown>;
  contact_count: number;
  created_at: string;
}

export interface ContactRecordSummary {
  id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  company: string | null;
}

export interface ContactListDetailResponse {
  contact_list: ContactListSummary;
  total_contacts: number;
  available_fields: string[];
  contacts: ContactRecordSummary[];
}

export interface ImportContactsResponse {
  contact_list: ContactListSummary;
  total_rows: number;
  imported_count: number;
  duplicate_count: number;
  invalid_count: number;
  detected_headers: string[];
  applied_mapping: Record<string, string>;
}

export interface SheetTabInfo {
  sheet_id: number;
  title: string;
}

export interface SheetMetadataResponse {
  spreadsheet_id: string;
  title: string;
  sheets: SheetTabInfo[];
  selected_sheet: string;
  headers: string[];
  suggested_mapping: Record<string, string>;
}

export interface RecipientPreviewItem {
  contact_id: string;
  email: string;
  rendered_subject: string;
  rendered_html: string;
  rendered_text: string | null;
  missing_variables: string[];
}

export interface MailMergePreviewResponse {
  contact_list_id: string;
  total_previewed: number;
  variables_detected: string[];
  previews: RecipientPreviewItem[];
}

export interface MailMergePreviewPayload {
  contact_list_id: string;
  subject_template: string;
  html_body_template: string;
  limit?: number;
}

export interface FollowupStepInput {
  step_number: number;
  delay_hours: number;
  subject_template?: string;
  html_body_template: string;
  stop_on_reply: boolean;
  stop_on_bounce: boolean;
  stop_on_unsubscribe: boolean;
  stop_on_open: boolean;
  stop_on_click: boolean;
  send_to_everyone?: boolean;
  new_thread?: boolean;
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
  followups: FollowupStepInput[];
}

export interface CampaignSummary {
  id: string;
  name: string;
  status: string;
  provider_type: string;
  action_mode: 'send' | 'drafts';
  track_opens: boolean;
  track_clicks: boolean;
  reply_to?: string | null;
  preview_text?: string | null;
  send_as_replies?: boolean;
  verify_emails?: boolean;
  advanced_settings?: Record<string, unknown>;
  subject_template?: string;
  html_body_template?: string;
  google_account_id: string | null;
  contact_list_id: string;
  scheduled_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  daily_limit: number;
  delay_min_seconds: number;
  delay_max_seconds: number;
  max_retries: number;
  created_at: string;
  stats: CampaignStats;
}

export interface CampaignCreatePayload {
  name: string;
  provider_type?: 'gmail' | 'smtp' | 'ses';
  google_account_id?: string;
  sending_profile_id?: string;
  contact_list_id: string;
  subject_template: string;
  html_body_template: string;
  text_body_template?: string;
  scheduled_at?: string;
  start_now?: boolean;
  action_mode?: 'send' | 'drafts';
  track_opens?: boolean;
  track_clicks?: boolean;
  reply_to?: string;
  preview_text?: string;
  send_as_replies?: boolean;
  verify_emails?: boolean;
  advanced_settings?: Record<string, unknown>;
  daily_limit?: number;
  delay_min_seconds?: number;
  delay_max_seconds?: number;
  followups?: FollowupStepInput[];
}

export interface CampaignActionResponse {
  campaign: CampaignSummary;
  affected_jobs: number;
  message: string;
}

export interface AnalyticsOverview {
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
  recent_events?: EmailEventSummary[];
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

export interface AnalyzedLinkItem {
  url: string;
  valid: boolean;
  note: string;
}

export interface TemplateAnalyzeResponse {
  spam_score: number;
  grade: string;
  warnings: string[];
  recommendations: string[];
  links: AnalyzedLinkItem[];
  has_unsubscribe_tag: boolean;
  image_count: number;
  word_count: number;
  variables_detected: string[];
}

export interface SendingProfileSummary {
  id: string;
  name: string;
  provider_type: 'smtp' | 'ses';
  sender_email: string;
  daily_limit: number;
  is_active: boolean;
}

export interface SuppressionEntrySummary {
  id: string;
  email: string;
  reason: string;
  source: string;
  created_at: string;
}

export interface FollowupSequenceItem {
  id: string;
  step_number: number;
  delay_hours: number;
  subject_template: string | null;
  html_body_template: string;
  stop_on_reply: boolean;
  stop_on_bounce: boolean;
  stop_on_unsubscribe: boolean;
  stop_on_open?: boolean;
  stop_on_click?: boolean;
  send_to_everyone?: boolean;
  new_thread?: boolean;
}

export type CampaignActionType = 'start' | 'pause' | 'resume' | 'cancel' | 'retry-failed';

export type RuntimeRequest =
  | { type: 'CHECK_HEALTH' }
  | { type: 'GET_SETTINGS' }
  | { type: 'SAVE_SETTINGS'; backendUrl: string }
  | { type: 'GET_AUTH_STATE' }
  | { type: 'START_GOOGLE_OAUTH'; includeSheets?: boolean }
  | { type: 'LINK_GOOGLE_SENDER'; includeSheets?: boolean }
  | { type: 'REFRESH_PROFILE' }
  | { type: 'LOGOUT' }
  | { type: 'DISCONNECT_GOOGLE'; googleAccountId: string }
  | { type: 'SEND_TEST_EMAIL'; payload: TestSendPayload }
  | { type: 'LIST_CONTACT_LISTS' }
  | { type: 'GET_LIST_DETAIL'; listId: string }
  | { type: 'DELETE_CONTACT_LIST'; listId: string }
  | { type: 'IMPORT_CSV'; filename: string; csvText: string; listName?: string }
  | { type: 'INSPECT_SHEET'; spreadsheetIdOrUrl: string; sheetName?: string }
  | { type: 'IMPORT_SHEET'; spreadsheetIdOrUrl: string; sheetName?: string; listName?: string }
  | { type: 'PREVIEW_MERGE'; payload: MailMergePreviewPayload }
  | { type: 'ANALYZE_TEMPLATE'; subjectTemplate: string; htmlBodyTemplate: string }
  | { type: 'LIST_TEMPLATES' }
  | {
      type: 'CREATE_TEMPLATE';
      payload: { name: string; subject_template: string; html_body_template: string };
    }
  | { type: 'DELETE_TEMPLATE'; templateId: string }
  | { type: 'LIST_PROVIDERS' }
  | {
      type: 'CREATE_SMTP_PROVIDER';
      payload: {
        name: string;
        sender_email: string;
        host: string;
        port: number;
        username: string;
        password: string;
      };
    }
  | { type: 'DELETE_PROVIDER'; providerId: string }
  | { type: 'LIST_SUPPRESSION' }
  | { type: 'ADD_SUPPRESSION'; email: string; reason: 'manual' | 'unsubscribe' | 'bounce' }
  | { type: 'DELETE_SUPPRESSION'; entryId: string }
  | { type: 'LIST_FOLLOWUPS'; campaignId: string }
  | {
      type: 'ADD_FOLLOWUP';
      campaignId: string;
      payload: {
        step_number: number;
        delay_hours: number;
        subject_template?: string;
        html_body_template: string;
        stop_on_open?: boolean;
        stop_on_click?: boolean;
        send_to_everyone?: boolean;
        new_thread?: boolean;
      };
    }
  | { type: 'EXPORT_PRIVACY_DATA' }
  | { type: 'CONFIGURE_TRACKING_URL'; publicBaseUrl?: string }
  | { type: 'LIST_CAMPAIGNS' }
  | { type: 'GET_CAMPAIGN_DETAIL'; campaignId: string }
  | { type: 'CREATE_CAMPAIGN'; payload: CampaignCreatePayload }
  | { type: 'CAMPAIGN_ACTION'; campaignId: string; action: CampaignActionType }
  | { type: 'GET_ANALYTICS_OVERVIEW' }
  | { type: 'GET_CAMPAIGN_REPORT'; campaignId: string }
  | { type: 'SYNC_MAILBOX' };

export interface RuntimeResponse<T = unknown> {
  ok: boolean;
  data?: T;
  error?: string;
}
