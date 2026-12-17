import React, { useEffect, useState } from 'react';
import { StatusBadge } from '../components/StatusBadge';
import {
  checkBackendHealth,
  createCampaign,
  disconnectGoogleAccount,
  getAuthState,
  importCsvContacts,
  importGoogleSheet,
  inspectGoogleSheet,
  listCampaigns,
  listContactLists,
  performCampaignAction,
  previewMailMerge,
  refreshProfile,
  sendTestEmail,
  startGoogleOAuth,
} from '../shared/api';
import type {
  AuthState,
  BackendHealth,
  CampaignActionType,
  CampaignSummary,
  ContactListSummary,
  MailMergePreviewResponse,
  SheetTabInfo,
} from '../shared/types';

type ActiveTab = 'account' | 'merge' | 'campaigns';

export const Popup: React.FC = () => {
  const [activeTab, setActiveTab] = useState<ActiveTab>('account');
  const [loadingHealth, setLoadingHealth] = useState(true);
  const [health, setHealth] = useState<BackendHealth | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [authState, setAuthState] = useState<AuthState>({
    sessionToken: null,
    user: null,
    googleAccounts: [],
  });
  const [includeSheets, setIncludeSheets] = useState(true);
  const [authBusy, setAuthBusy] = useState(false);
  const [authMessage, setAuthMessage] = useState<string | null>(null);

  // Phase 1 Test Send state
  const [toEmail, setToEmail] = useState('');
  const [subject, setSubject] = useState('QuillPilot Test Email');
  const [messageBody, setMessageBody] = useState('Hello from QuillPilot!');
  const [sendBusy, setSendBusy] = useState(false);
  const [sendStatus, setSendStatus] = useState<{ ok: boolean; text: string } | null>(null);

  // Phase 2 Contacts & Mail Merge state
  const [contactLists, setContactLists] = useState<ContactListSummary[]>([]);
  const [selectedListId, setSelectedListId] = useState<string>('');
  const [csvListName, setCsvListName] = useState('');
  const [importStatus, setImportStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [importBusy, setImportBusy] = useState(false);

  const [sheetUrl, setSheetUrl] = useState('');
  const [sheetTabs, setSheetTabs] = useState<SheetTabInfo[]>([]);
  const [selectedSheetTab, setSelectedSheetTab] = useState('');

  const [mergeSubject, setMergeSubject] = useState('Hi {first_name|there}!');
  const [mergeBody, setMergeBody] = useState(
    '<p>Hello {first_name|there},</p><p>Quick note for {company|your team}.</p>'
  );
  const [previewResult, setPreviewResult] = useState<MailMergePreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);

  // Phase 3 Campaigns state
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [campaignName, setCampaignName] = useState('Outreach Campaign');
  const [scheduledAtInput, setScheduledAtInput] = useState('');
  const [campaignBusy, setCampaignBusy] = useState(false);
  const [campaignStatus, setCampaignStatus] = useState<{ ok: boolean; text: string } | null>(null);

  const refreshContactLists = async () => {
    const res = await listContactLists();
    if (res.ok && res.data) {
      setContactLists(res.data);
      if (res.data.length > 0 && !selectedListId) {
        setSelectedListId(res.data[0].id);
      }
    }
  };

  const refreshCampaigns = async () => {
    const res = await listCampaigns();
    if (res.ok && res.data) {
      setCampaigns(res.data);
    }
  };

  const loadInitialState = async () => {
    setLoadingHealth(true);
    setHealthError(null);
    const [healthRes, authRes] = await Promise.all([checkBackendHealth(), getAuthState()]);

    if (healthRes.ok && healthRes.data) {
      setHealth(healthRes.data);
    } else {
      setHealth(null);
      setHealthError(healthRes.error ?? 'Backend unreachable');
    }
    setLoadingHealth(false);

    if (authRes.ok && authRes.data) {
      setAuthState(authRes.data);
      if (authRes.data.sessionToken) {
        const refreshed = await refreshProfile();
        if (refreshed.ok && refreshed.data) {
          setAuthState(refreshed.data);
          if (refreshed.data.sessionToken) {
            await Promise.all([refreshContactLists(), refreshCampaigns()]);
          }
        }
      }
    }
  };

  useEffect(() => {
    void loadInitialState();
  }, []);

  const connectedAccounts = authState.googleAccounts.filter((acc) => acc.is_connected);
  const primaryAccount = connectedAccounts[0] ?? null;
  const hasSheetsScope = Boolean(
    primaryAccount?.scopes.some((s) => s.includes('spreadsheets.readonly'))
  );

  const handleConnect = async () => {
    setAuthBusy(true);
    setAuthMessage('Complete Google sign-in in the opened tab...');
    const res = await startGoogleOAuth(includeSheets);
    setAuthBusy(false);

    if (res.ok && res.data) {
      setAuthState(res.data);
      setAuthMessage('Google account connected.');
      await Promise.all([refreshContactLists(), refreshCampaigns()]);
    } else {
      setAuthMessage(res.error ?? 'Failed to connect Google account.');
    }
  };

  const handleDisconnect = async (accountId: string) => {
    setAuthBusy(true);
    setAuthMessage(null);
    const res = await disconnectGoogleAccount(accountId);
    setAuthBusy(false);

    if (res.ok && res.data) {
      setAuthState(res.data);
      setAuthMessage('Account disconnected.');
    } else {
      setAuthMessage(res.error ?? 'Failed to disconnect account.');
    }
  };

  const handleSendTest = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!primaryAccount) return;

    setSendBusy(true);
    setSendStatus(null);
    const res = await sendTestEmail({
      google_account_id: primaryAccount.id,
      to_email: toEmail.trim(),
      subject: subject.trim(),
      html_body: `<p>${messageBody.replace(/\n/g, '<br/>')}</p>`,
      text_body: messageBody,
    });
    setSendBusy(false);

    if (res.ok && res.data) {
      setSendStatus({
        ok: true,
        text: `Sent! Gmail Message ID: ${res.data.provider_message_id ?? 'accepted'}`,
      });
    } else {
      setSendStatus({ ok: false, text: res.error ?? 'Failed to send test email.' });
    }
  };

  const handleCsvChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setImportBusy(true);
    setImportStatus(null);
    const csvText = await file.text();
    const res = await importCsvContacts(file.name, csvText, csvListName || undefined);
    setImportBusy(false);
    event.target.value = '';

    if (res.ok && res.data) {
      setImportStatus({
        ok: true,
        text: `Imported ${res.data.imported_count} contacts (${res.data.duplicate_count} dup, ${res.data.invalid_count} invalid).`,
      });
      setSelectedListId(res.data.contact_list.id);
      await refreshContactLists();
    } else {
      setImportStatus({ ok: false, text: res.error ?? 'CSV import failed.' });
    }
  };

  const handleInspectSheet = async () => {
    if (!sheetUrl.trim()) return;
    setImportBusy(true);
    setImportStatus(null);
    const res = await inspectGoogleSheet(sheetUrl.trim(), selectedSheetTab || undefined);
    setImportBusy(false);
    if (res.ok && res.data) {
      setSheetTabs(res.data.sheets);
      setSelectedSheetTab(res.data.selected_sheet);
      setImportStatus({
        ok: true,
        text: `Loaded "${res.data.title}" (${res.data.headers.join(', ')})`,
      });
    } else {
      setImportStatus({ ok: false, text: res.error ?? 'Failed to read Google Sheet.' });
    }
  };

  const handleImportSheet = async () => {
    if (!sheetUrl.trim()) return;
    setImportBusy(true);
    setImportStatus(null);
    const res = await importGoogleSheet(
      sheetUrl.trim(),
      selectedSheetTab || undefined,
      csvListName || undefined
    );
    setImportBusy(false);
    if (res.ok && res.data) {
      setImportStatus({
        ok: true,
        text: `Imported ${res.data.imported_count} from Sheet (${res.data.duplicate_count} dup, ${res.data.invalid_count} invalid).`,
      });
      setSelectedListId(res.data.contact_list.id);
      await refreshContactLists();
    } else {
      setImportStatus({ ok: false, text: res.error ?? 'Google Sheet import failed.' });
    }
  };

  const handlePreviewMerge = async () => {
    if (!selectedListId) {
      setPreviewError('Select or import a contact list first.');
      return;
    }
    setPreviewBusy(true);
    setPreviewError(null);
    const res = await previewMailMerge({
      contact_list_id: selectedListId,
      subject_template: mergeSubject,
      html_body_template: mergeBody,
      limit: 5,
    });
    setPreviewBusy(false);

    if (res.ok && res.data) {
      setPreviewResult(res.data);
    } else {
      setPreviewResult(null);
      setPreviewError(res.error ?? 'Failed to generate preview.');
    }
  };

  const handleCreateCampaign = async (startNow: boolean) => {
    if (!primaryAccount || !selectedListId) {
      setCampaignStatus({ ok: false, text: 'Connect Google account and select a contact list.' });
      return;
    }

    setCampaignBusy(true);
    setCampaignStatus(null);

    const scheduledIso =
      !startNow && scheduledAtInput ? new Date(scheduledAtInput).toISOString() : undefined;

    const res = await createCampaign({
      name: campaignName.trim() || 'Outreach Campaign',
      google_account_id: primaryAccount.id,
      contact_list_id: selectedListId,
      subject_template: mergeSubject,
      html_body_template: mergeBody,
      scheduled_at: scheduledIso,
      start_now: startNow,
    });
    setCampaignBusy(false);

    if (res.ok && res.data) {
      setCampaignStatus({
        ok: true,
        text: `Campaign "${res.data.name}" (${res.data.status}) created for ${res.data.stats.total_recipients} contact(s).`,
      });
      await refreshCampaigns();
    } else {
      setCampaignStatus({ ok: false, text: res.error ?? 'Failed to create campaign.' });
    }
  };

  const handleCampaignAction = async (campaignId: string, action: CampaignActionType) => {
    setCampaignBusy(true);
    setCampaignStatus(null);
    const res = await performCampaignAction(campaignId, action);
    setCampaignBusy(false);

    if (res.ok && res.data) {
      setCampaignStatus({ ok: true, text: res.data.message });
      await refreshCampaigns();
    } else {
      setCampaignStatus({ ok: false, text: res.error ?? `Action ${action} failed.` });
    }
  };

  return (
    <div style={{ width: 380, padding: 14, fontFamily: 'system-ui, sans-serif', color: '#202124' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>QuillPilot</h2>
        <StatusBadge
          ok={loadingHealth ? null : Boolean(health)}
          label={loadingHealth ? 'Checking...' : health ? `API v${health.version}` : 'Offline'}
        />
      </div>

      {healthError && <div style={errorBoxStyle}>{healthError}</div>}

      <div style={{ display: 'flex', gap: 6, marginTop: 10, marginBottom: 12 }}>
        <button
          type="button"
          onClick={() => setActiveTab('account')}
          style={tabBtnStyle(activeTab === 'account')}
        >
          Account
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('merge')}
          style={tabBtnStyle(activeTab === 'merge')}
        >
          Contacts
        </button>
        <button
          type="button"
          onClick={() => {
            setActiveTab('campaigns');
            if (primaryAccount) void refreshCampaigns();
          }}
          style={tabBtnStyle(activeTab === 'campaigns')}
        >
          Campaigns
        </button>
      </div>

      {activeTab === 'account' && (
        <div>
          <div style={{ marginBottom: 12 }}>
            <div style={sectionTitleStyle}>Gmail Connection</div>
            {primaryAccount ? (
              <div style={cardStyle}>
                <div style={{ fontWeight: 600 }}>{primaryAccount.email}</div>
                <div style={{ color: '#137333', marginTop: 2 }}>
                  Connected {hasSheetsScope ? '(Gmail + Sheets)' : '(Gmail Send only)'}
                </div>
                <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
                  {!hasSheetsScope && (
                    <button
                      type="button"
                      disabled={authBusy}
                      onClick={() => void handleConnect()}
                      style={secondaryBtnStyle}
                    >
                      Enable Sheets
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={authBusy}
                    onClick={() => void handleDisconnect(primaryAccount.id)}
                    style={{ ...secondaryBtnStyle, color: '#c5221f' }}
                  >
                    {authBusy ? 'Working...' : 'Disconnect'}
                  </button>
                </div>
              </div>
            ) : (
              <div>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, marginBottom: 8 }}>
                  <input
                    type="checkbox"
                    checked={includeSheets}
                    onChange={(e) => setIncludeSheets(e.target.checked)}
                  />
                  Include Google Sheets read access
                </label>
                <button
                  type="button"
                  disabled={authBusy || !health}
                  onClick={() => void handleConnect()}
                  style={primaryBtnStyle(authBusy || !health)}
                >
                  {authBusy ? 'Waiting for Google Sign-In...' : 'Connect Google Account'}
                </button>
              </div>
            )}
            {authMessage && <div style={{ marginTop: 6, fontSize: 12 }}>{authMessage}</div>}
          </div>

          {primaryAccount && (
            <form onSubmit={(e) => void handleSendTest(e)} style={{ marginBottom: 12 }}>
              <div style={sectionTitleStyle}>Send Test Email</div>
              <input
                type="email"
                required
                placeholder="Recipient email"
                value={toEmail}
                onChange={(e) => setToEmail(e.target.value)}
                style={inputStyle}
              />
              <input
                type="text"
                required
                placeholder="Subject"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                style={inputStyle}
              />
              <textarea
                required
                rows={3}
                placeholder="Email message"
                value={messageBody}
                onChange={(e) => setMessageBody(e.target.value)}
                style={{ ...inputStyle, resize: 'vertical' }}
              />
              <button
                type="submit"
                disabled={sendBusy}
                style={{ ...primaryBtnStyle(sendBusy), background: sendBusy ? '#9aa0a6' : '#188038' }}
              >
                {sendBusy ? 'Sending...' : 'Send Test Email'}
              </button>
              {sendStatus && (
                <div style={sendStatus.ok ? okBoxStyle : errorBoxStyle}>{sendStatus.text}</div>
              )}
            </form>
          )}
        </div>
      )}

      {activeTab === 'merge' && (
        <div>
          {!primaryAccount ? (
            <div style={cardStyle}>Connect your Google account first to import contacts and preview mail merge.</div>
          ) : (
            <div>
              <div style={sectionTitleStyle}>Import Contacts (CSV or Google Sheets)</div>
              <input
                type="text"
                placeholder="Optional list name"
                value={csvListName}
                onChange={(e) => setCsvListName(e.target.value)}
                style={inputStyle}
              />
              <div style={{ marginBottom: 8 }}>
                <label style={{ display: 'block', fontSize: 11, color: '#5f6368', marginBottom: 4 }}>
                  Upload CSV file:
                </label>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  disabled={importBusy}
                  onChange={(e) => void handleCsvChange(e)}
                  style={{ fontSize: 12, width: '100%' }}
                />
              </div>

              <div style={{ marginTop: 8, marginBottom: 8 }}>
                <input
                  type="text"
                  placeholder="Google Sheet URL or Spreadsheet ID"
                  value={sheetUrl}
                  onChange={(e) => setSheetUrl(e.target.value)}
                  style={inputStyle}
                />
                {sheetTabs.length > 0 && (
                  <select
                    value={selectedSheetTab}
                    onChange={(e) => setSelectedSheetTab(e.target.value)}
                    style={inputStyle}
                  >
                    {sheetTabs.map((tab) => (
                      <option key={tab.sheet_id} value={tab.title}>
                        {tab.title}
                      </option>
                    ))}
                  </select>
                )}
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    disabled={importBusy || !sheetUrl.trim()}
                    onClick={() => void handleInspectSheet()}
                    style={{ ...secondaryBtnStyle, flex: 1 }}
                  >
                    Load Tabs
                  </button>
                  <button
                    type="button"
                    disabled={importBusy || !sheetUrl.trim()}
                    onClick={() => void handleImportSheet()}
                    style={{ ...primaryBtnStyle(importBusy || !sheetUrl.trim()), flex: 1 }}
                  >
                    Import Sheet
                  </button>
                </div>
              </div>

              {importStatus && (
                <div style={importStatus.ok ? okBoxStyle : errorBoxStyle}>{importStatus.text}</div>
              )}

              <hr style={{ margin: '10px 0', border: 'none', borderTop: '1px solid #e8eaed' }} />

              <div style={sectionTitleStyle}>Mail Merge Preview</div>
              <select
                value={selectedListId}
                onChange={(e) => setSelectedListId(e.target.value)}
                style={inputStyle}
              >
                <option value="">-- Select Contact List --</option>
                {contactLists.map((list) => (
                  <option key={list.id} value={list.id}>
                    {list.name} ({list.contact_count})
                  </option>
                ))}
              </select>
              <input
                type="text"
                placeholder="Subject template"
                value={mergeSubject}
                onChange={(e) => setMergeSubject(e.target.value)}
                style={inputStyle}
              />
              <textarea
                rows={3}
                placeholder="HTML body template"
                value={mergeBody}
                onChange={(e) => setMergeBody(e.target.value)}
                style={{ ...inputStyle, resize: 'vertical' }}
              />
              <button
                type="button"
                disabled={previewBusy || !selectedListId}
                onClick={() => void handlePreviewMerge()}
                style={primaryBtnStyle(previewBusy || !selectedListId)}
              >
                {previewBusy ? 'Rendering...' : 'Preview Mail Merge'}
              </button>

              {previewError && <div style={errorBoxStyle}>{previewError}</div>}

              {previewResult && (
                <div style={{ marginTop: 8, maxHeight: 150, overflowY: 'auto' }}>
                  {previewResult.previews.map((item) => (
                    <div key={item.contact_id} style={{ ...cardStyle, marginBottom: 6 }}>
                      <div style={{ fontWeight: 600 }}>{item.email}</div>
                      <div style={{ color: '#3c4043', marginTop: 2 }}>
                        Subj: {item.rendered_subject}
                      </div>
                      <div style={{ color: '#5f6368', marginTop: 2, fontSize: 11 }}>
                        {item.rendered_html.replace(/<[^>]+>/g, ' ').trim()}
                      </div>
                      {item.missing_variables.length > 0 && (
                        <div style={{ color: '#b06000', fontSize: 11, marginTop: 2 }}>
                          Missing: {item.missing_variables.join(', ')}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {activeTab === 'campaigns' && (
        <div>
          {!primaryAccount ? (
            <div style={cardStyle}>Connect your Google account first to create and manage campaigns.</div>
          ) : (
            <div>
              <div style={sectionTitleStyle}>Launch / Schedule Campaign</div>
              <input
                type="text"
                placeholder="Campaign name"
                value={campaignName}
                onChange={(e) => setCampaignName(e.target.value)}
                style={inputStyle}
              />
              <select
                value={selectedListId}
                onChange={(e) => setSelectedListId(e.target.value)}
                style={inputStyle}
              >
                <option value="">-- Select Contact List --</option>
                {contactLists.map((list) => (
                  <option key={list.id} value={list.id}>
                    {list.name} ({list.contact_count})
                  </option>
                ))}
              </select>
              <label style={{ display: 'block', fontSize: 11, color: '#5f6368', marginBottom: 4 }}>
                Optional schedule time (leave blank to send immediately):
              </label>
              <input
                type="datetime-local"
                value={scheduledAtInput}
                onChange={(e) => setScheduledAtInput(e.target.value)}
                style={inputStyle}
              />
              <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
                <button
                  type="button"
                  disabled={campaignBusy || !selectedListId}
                  onClick={() => void handleCreateCampaign(true)}
                  style={{ ...primaryBtnStyle(campaignBusy || !selectedListId), flex: 1 }}
                >
                  Send Now
                </button>
                <button
                  type="button"
                  disabled={campaignBusy || !selectedListId || !scheduledAtInput}
                  onClick={() => void handleCreateCampaign(false)}
                  style={{ ...secondaryBtnStyle, flex: 1 }}
                >
                  Schedule
                </button>
              </div>

              {campaignStatus && (
                <div style={campaignStatus.ok ? okBoxStyle : errorBoxStyle}>{campaignStatus.text}</div>
              )}

              <hr style={{ margin: '10px 0', border: 'none', borderTop: '1px solid #e8eaed' }} />

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <span style={sectionTitleStyle}>Your Campaigns</span>
                <button
                  type="button"
                  onClick={() => void refreshCampaigns()}
                  style={{ ...secondaryBtnStyle, padding: '3px 8px', fontSize: 11 }}
                >
                  Refresh
                </button>
              </div>

              <div style={{ maxHeight: 190, overflowY: 'auto' }}>
                {campaigns.length === 0 ? (
                  <div style={cardStyle}>No campaigns yet.</div>
                ) : (
                  campaigns.map((camp) => (
                    <div key={camp.id} style={{ ...cardStyle, marginBottom: 8 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 600 }}>
                        <span>{camp.name}</span>
                        <span style={{ textTransform: 'uppercase', fontSize: 11, color: '#1a73e8' }}>
                          {camp.status}
                        </span>
                      </div>
                      <div style={{ fontSize: 11, color: '#5f6368', marginTop: 4 }}>
                        Sent {camp.stats.sent}/{camp.stats.total_recipients} • Queued {camp.stats.queued} • Failed {camp.stats.failed}
                        {camp.stats.ambiguous > 0 ? ` • Ambiguous ${camp.stats.ambiguous}` : ''}
                      </div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 6 }}>
                        {(camp.status === 'draft' || camp.status === 'scheduled') && (
                          <button
                            type="button"
                            disabled={campaignBusy}
                            onClick={() => void handleCampaignAction(camp.id, 'start')}
                            style={miniBtnStyle}
                          >
                            Start
                          </button>
                        )}
                        {camp.status === 'running' && (
                          <button
                            type="button"
                            disabled={campaignBusy}
                            onClick={() => void handleCampaignAction(camp.id, 'pause')}
                            style={miniBtnStyle}
                          >
                            Pause
                          </button>
                        )}
                        {camp.status === 'paused' && (
                          <button
                            type="button"
                            disabled={campaignBusy}
                            onClick={() => void handleCampaignAction(camp.id, 'resume')}
                            style={miniBtnStyle}
                          >
                            Resume
                          </button>
                        )}
                        {(camp.status === 'running' || camp.status === 'paused' || camp.status === 'scheduled') && (
                          <button
                            type="button"
                            disabled={campaignBusy}
                            onClick={() => void handleCampaignAction(camp.id, 'cancel')}
                            style={{ ...miniBtnStyle, color: '#c5221f' }}
                          >
                            Cancel
                          </button>
                        )}
                        {camp.stats.failed > 0 && camp.status !== 'cancelled' && (
                          <button
                            type="button"
                            disabled={campaignBusy}
                            onClick={() => void handleCampaignAction(camp.id, 'retry-failed')}
                            style={{ ...miniBtnStyle, color: '#b06000' }}
                          >
                            Retry Failed
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      )}

      <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
        <button
          type="button"
          onClick={() => void chrome.tabs.create({ url: 'https://mail.google.com/' })}
          style={{ ...secondaryBtnStyle, flex: 1, color: '#d93025', borderColor: '#d93025' }}
        >
          Open Gmail
        </button>
        <button type="button" onClick={() => void loadInitialState()} style={{ ...secondaryBtnStyle, flex: 1 }}>
          Refresh
        </button>
        <button
          type="button"
          onClick={() => chrome.runtime.openOptionsPage()}
          style={{ ...secondaryBtnStyle, flex: 1 }}
        >
          Settings
        </button>
      </div>
    </div>
  );
};

const sectionTitleStyle: React.CSSProperties = {
  fontSize: 12,
  fontWeight: 600,
  marginBottom: 6,
};

const cardStyle: React.CSSProperties = {
  padding: 10,
  borderRadius: 8,
  border: '1px solid #dadce0',
  background: '#f8f9fa',
  fontSize: 12,
};

const inputStyle: React.CSSProperties = {
  width: '100%',
  padding: '6px 8px',
  marginBottom: 8,
  borderRadius: 6,
  border: '1px solid #dadce0',
  fontSize: 12,
  boxSizing: 'border-box',
  fontFamily: 'inherit',
};

const primaryBtnStyle = (disabled: boolean): React.CSSProperties => ({
  width: '100%',
  padding: '7px 12px',
  borderRadius: 6,
  border: 'none',
  background: disabled ? '#9aa0a6' : '#1a73e8',
  color: '#fff',
  fontWeight: 500,
  cursor: disabled ? 'not-allowed' : 'pointer',
  fontSize: 12,
});

const secondaryBtnStyle: React.CSSProperties = {
  padding: '6px 10px',
  borderRadius: 6,
  border: '1px solid #dadce0',
  background: '#fff',
  cursor: 'pointer',
  fontSize: 12,
};

const miniBtnStyle: React.CSSProperties = {
  padding: '3px 8px',
  borderRadius: 5,
  border: '1px solid #dadce0',
  background: '#fff',
  cursor: 'pointer',
  fontSize: 11,
};

const tabBtnStyle = (active: boolean): React.CSSProperties => ({
  flex: 1,
  padding: '6px 6px',
  borderRadius: 6,
  border: active ? '1px solid #1a73e8' : '1px solid #dadce0',
  background: active ? '#e8f0fe' : '#fff',
  color: active ? '#1a73e8' : '#3c4043',
  fontWeight: 600,
  fontSize: 12,
  cursor: 'pointer',
});

const errorBoxStyle: React.CSSProperties = {
  marginTop: 8,
  padding: 8,
  borderRadius: 6,
  background: '#fce8e6',
  color: '#c5221f',
  fontSize: 12,
};

const okBoxStyle: React.CSSProperties = {
  marginTop: 8,
  padding: 8,
  borderRadius: 6,
  background: '#e6f4ea',
  color: '#137333',
  fontSize: 12,
};
