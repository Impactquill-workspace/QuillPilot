import React, { useState } from 'react';
import {
  dashboardApi,
  getApiBase,
  type CampaignSummary,
  type ContactListDetailResponse,
  type ContactListSummary,
  type EmailTemplateSummary,
  type FollowupStep,
  type OverviewData,
  type SendingProfile,
  type SuppressionEntry,
} from '../api';

export const panelStyle: React.CSSProperties = {
  padding: 16,
  borderRadius: 10,
  border: '1px solid #e0e0e0',
  background: '#fff',
};
export const thStyle: React.CSSProperties = {
  padding: '10px 10px',
  fontWeight: 600,
  color: '#0b2239',
  whiteSpace: 'nowrap',
};
export const tdStyle: React.CSSProperties = { padding: '9px 10px', verticalAlign: 'middle' };
export const inputStyle: React.CSSProperties = {
  padding: 7,
  borderRadius: 6,
  border: '1px solid #dadce0',
  fontSize: 13,
  boxSizing: 'border-box',
};
export const h2Style: React.CSSProperties = { margin: '0 0 12px', fontSize: 16 };
export const btnPrimary: React.CSSProperties = {
  padding: '8px 14px',
  borderRadius: 6,
  border: 'none',
  background: '#1a73e8',
  color: '#fff',
  cursor: 'pointer',
  fontWeight: 600,
};
export const btnSecondary: React.CSSProperties = {
  padding: '8px 12px',
  borderRadius: 6,
  border: '1px solid #dadce0',
  background: '#fff',
  cursor: 'pointer',
  fontSize: 13,
};

interface TrackingPanelProps {
  overview: OverviewData;
  onSyncMailbox: () => Promise<void>;
  onSaved: (msg: string) => void;
}

export const TrackingPanel: React.FC<TrackingPanelProps> = ({
  overview,
  onSyncMailbox,
  onSaved,
}) => {
  const [publicUrlInput, setPublicUrlInput] = useState(
    overview.public_base_url || 'http://localhost:8000'
  );
  const [apiBaseInput, setApiBaseInput] = useState(getApiBase());
  const [defaultOpens, setDefaultOpens] = useState(
    () => localStorage.getItem('quillpilot_default_track_opens') !== 'false'
  );
  const [defaultClicks, setDefaultClicks] = useState(
    () => localStorage.getItem('quillpilot_default_track_clicks') !== 'false'
  );
  const [probeStatus, setProbeStatus] = useState<string | null>(null);
  const [probeOk, setProbeOk] = useState<boolean | null>(null);

  const handleSaveTrackingPrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedApi = apiBaseInput.trim().replace(/\/+$/, '') || 'http://localhost:8000';
    localStorage.setItem('quillpilot_api_base', cleanedApi);
    localStorage.setItem('quillpilot_default_track_opens', String(defaultOpens));
    localStorage.setItem('quillpilot_default_track_clicks', String(defaultClicks));

    try {
      const check = await dashboardApi.configureTrackingUrl(publicUrlInput.trim() || undefined);
      setProbeOk(check.reachable);
      setProbeStatus(
        check.reachable
          ? `Reachable (HTTP ${check.status_code ?? 200}) — live Gmail opens & clicks enabled!`
          : `Unreachable (${check.error_detail || 'Tunnel offline'}) — start cloudflared/ngrok and test again.`
      );
      onSaved(
        check.reachable
          ? `Tracking URL saved & verified: ${check.public_base_url}`
          : `Tracking URL saved (${check.public_base_url}), but tunnel is unreachable.`
      );
    } catch (err) {
      setProbeOk(false);
      setProbeStatus(err instanceof Error ? err.message : 'Failed to test tracking URL');
    }
  };

  return (
    <section style={panelStyle}>
      <h2 style={h2Style}>Tracking Settings</h2>
      <div
        style={{
          padding: 12,
          borderRadius: 8,
          background: overview.is_local_tracking_url ? '#fef7e0' : '#e6f4ea',
          border: `1px solid ${overview.is_local_tracking_url ? '#fbbc04' : '#34a853'}`,
          fontSize: 13,
          marginBottom: 14,
        }}
      >
        <div>
          <strong>Active Public Tracking Base URL:</strong>{' '}
          <code>{overview.public_base_url || 'http://localhost:8000'}</code>
        </div>
        <div style={{ marginTop: 4, color: '#3c4043', fontSize: 12 }}>
          {overview.is_local_tracking_url
            ? 'Localhost detected — paste your active Cloudflare Tunnel (cloudflared) / ngrok HTTPS URL below and click Save & Test.'
            : 'Public HTTPS tracking URL configured — click Save & Test below to verify your tunnel is live before sending.'}
        </div>
      </div>

      {probeStatus && (
        <div
          style={{
            padding: 10,
            borderRadius: 6,
            marginBottom: 12,
            fontSize: 12,
            background: probeOk ? '#e6f4ea' : '#fce8e6',
            color: probeOk ? '#137333' : '#c5221f',
          }}
        >
          {probeStatus}
        </div>
      )}

      <form onSubmit={(e) => void handleSaveTrackingPrefs(e)} style={{ display: 'grid', gap: 10, maxWidth: 520 }}>
        <label style={{ fontSize: 13 }}>
          <div style={{ fontWeight: 600, marginBottom: 4 }}>Public Tracking URL (Tunnel / Custom Domain)</div>
          <input
            type="url"
            value={publicUrlInput}
            onChange={(e) => setPublicUrlInput(e.target.value)}
            placeholder="https://your-tunnel.trycloudflare.com"
            style={{ ...inputStyle, width: '100%' }}
          />
        </label>

        <label style={{ fontSize: 13 }}>
          <div style={{ fontWeight: 600, marginBottom: 4 }}>Dashboard Backend API Base URL</div>
          <input
            type="url"
            value={apiBaseInput}
            onChange={(e) => setApiBaseInput(e.target.value)}
            style={{ ...inputStyle, width: '100%' }}
          />
        </label>

        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
          <input
            type="checkbox"
            checked={defaultOpens}
            onChange={(e) => setDefaultOpens(e.target.checked)}
          />
          <span>Track Opens by default (1x1 transparent tracking pixel)</span>
        </label>

        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
          <input
            type="checkbox"
            checked={defaultClicks}
            onChange={(e) => setDefaultClicks(e.target.checked)}
          />
          <span>Track Clicks by default (link &amp; bare-URL click redirect tracking)</span>
        </label>

        <div style={{ display: 'flex', gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
          <button type="submit" style={btnPrimary}>Save &amp; Test Tracking URL</button>
          <button type="button" onClick={() => void onSyncMailbox()} style={btnSecondary}>
            Sync Replies &amp; Bounces Now
          </button>
        </div>
      </form>
      <p style={{ fontSize: 12, color: '#5f6368', marginTop: 14 }}>{overview.tracking_disclaimer}</p>
    </section>
  );
};

interface SuppressionPanelProps {
  title: string;
  mode: 'unsubscribe' | 'bounce';
  entries: SuppressionEntry[];
  onRefresh: () => Promise<void>;
  onSyncMailbox?: () => Promise<void>;
  onError: (msg: string) => void;
  onStatus: (msg: string) => void;
}

export const SuppressionCategoryPanel: React.FC<SuppressionPanelProps> = ({
  title,
  mode,
  entries,
  onRefresh,
  onSyncMailbox,
  onError,
  onStatus,
}) => {
  const [emailInput, setEmailInput] = useState('');
  const filtered = entries.filter((item) =>
    mode === 'bounce'
      ? item.reason === 'bounce'
      : item.reason === 'unsubscribe' || item.reason === 'manual'
  );

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!emailInput.trim()) return;
    try {
      await dashboardApi.addSuppression(emailInput.trim(), mode);
      setEmailInput('');
      await onRefresh();
      onStatus(`${emailInput.trim()} added to ${mode} list.`);
    } catch (err) {
      onError(err instanceof Error ? err.message : `Failed to add ${mode}`);
    }
  };

  return (
    <section style={panelStyle}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
        <h2 style={{ ...h2Style, margin: 0 }}>{title} ({filtered.length})</h2>
        {mode === 'bounce' && onSyncMailbox && (
          <button type="button" onClick={() => void onSyncMailbox()} style={btnSecondary}>
            Scan Gmail for Bounces
          </button>
        )}
      </div>
      <form onSubmit={(e) => void handleAdd(e)} style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
        <input
          type="email"
          required
          placeholder={mode === 'bounce' ? 'Add bounced email address...' : 'Unsubscribe / suppress email address...'}
          value={emailInput}
          onChange={(e) => setEmailInput(e.target.value)}
          style={{ ...inputStyle, flex: 1 }}
        />
        <button type="submit" style={btnPrimary}>
          {mode === 'bounce' ? 'Add Bounce' : 'Add Unsubscribe'}
        </button>
      </form>
      {filtered.length === 0 ? (
        <div style={{ fontSize: 13, color: '#5f6368', padding: '12px 0' }}>
          No {mode === 'bounce' ? 'bounced' : 'unsubscribed'} addresses recorded yet.
        </div>
      ) : (
        filtered.map((item) => (
          <div
            key={item.id}
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              fontSize: 13,
              padding: '8px 0',
              borderBottom: '1px solid #f1f3f4',
            }}
          >
            <span>
              <strong>{item.email}</strong>{' '}
              <span style={{ color: '#5f6368' }}>
                ({item.reason} &bull; {item.source} &bull; {new Date(item.created_at).toLocaleDateString()})
              </span>
            </span>
            <button
              type="button"
              onClick={() =>
                void dashboardApi
                  .deleteSuppression(item.id)
                  .then(onRefresh)
                  .catch((err) => onError(err instanceof Error ? err.message : 'Delete failed'))
              }
              style={{ ...btnSecondary, color: '#c5221f', padding: '4px 10px' }}
            >
              Remove
            </button>
          </div>
        ))
      )}
    </section>
  );
};

interface EmailListsPanelProps {
  lists: ContactListSummary[];
  onRefresh: () => Promise<void>;
  onError: (msg: string) => void;
  onStatus: (msg: string) => void;
}

export const EmailListsPanel: React.FC<EmailListsPanelProps> = ({
  lists,
  onRefresh,
  onError,
  onStatus,
}) => {
  const [newListName, setNewListName] = useState('');
  const [pasteEmails, setPasteEmails] = useState('');
  const [selectedList, setSelectedList] = useState<ContactListDetailResponse | null>(null);

  const handleCreateOrImport = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = newListName.trim();
    if (!name) return;
    try {
      const lines = pasteEmails
        .split(/[\n,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      if (lines.length > 0) {
        const csvText = ['email', ...lines].join('\n');
        const res = await dashboardApi.importCsvContacts(`${name}.csv`, csvText, name);
        onStatus(`Created list "${res.contact_list.name}" with ${res.imported_count} contact(s).`);
      } else {
        const created = await dashboardApi.createContactList(name);
        onStatus(`Created empty list "${created.name}".`);
      }
      setNewListName('');
      setPasteEmails('');
      await onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to create email list');
    }
  };

  const handleInspect = async (listId: string) => {
    try {
      setSelectedList(await dashboardApi.getContactListDetail(listId));
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to load list details');
    }
  };

  return (
    <div style={{ display: 'grid', gridTemplateColumns: selectedList ? '1.1fr 1fr' : '1fr', gap: 16 }}>
      <section style={panelStyle}>
        <h2 style={h2Style}>Email Lists ({lists.length})</h2>
        <form onSubmit={(e) => void handleCreateOrImport(e)} style={{ display: 'grid', gap: 8, marginBottom: 16 }}>
          <input
            required
            placeholder="New email list name (e.g. Q4 Leads)"
            value={newListName}
            onChange={(e) => setNewListName(e.target.value)}
            style={inputStyle}
          />
          <textarea
            rows={3}
            placeholder="Optional: paste email addresses separated by newline or comma..."
            value={pasteEmails}
            onChange={(e) => setPasteEmails(e.target.value)}
            style={{ ...inputStyle, fontFamily: 'inherit' }}
          />
          <button type="submit" style={{ ...btnPrimary, width: 'fit-content' }}>Create Email List</button>
        </form>

        {lists.length === 0 ? (
          <div style={{ fontSize: 13, color: '#5f6368' }}>No email lists yet. Connect a Google Sheet or create one above.</div>
        ) : (
          lists.map((lst) => (
            <div
              key={lst.id}
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: '10px 0',
                borderBottom: '1px solid #f1f3f4',
                fontSize: 13,
              }}
            >
              <div>
                <strong>{lst.name}</strong>
                <div style={{ fontSize: 11, color: '#5f6368' }}>
                  {lst.contact_count} contact(s) &bull; {lst.source_type} &bull;{' '}
                  {new Date(lst.created_at).toLocaleDateString()}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                <button type="button" onClick={() => void handleInspect(lst.id)} style={{ ...btnSecondary, padding: '4px 10px' }}>
                  View
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void dashboardApi
                      .deleteContactList(lst.id)
                      .then(() => {
                        if (selectedList?.contact_list.id === lst.id) setSelectedList(null);
                        return onRefresh();
                      })
                      .catch((err) => onError(err instanceof Error ? err.message : 'Delete failed'))
                  }
                  style={{ ...btnSecondary, color: '#c5221f', padding: '4px 10px' }}
                >
                  Delete
                </button>
              </div>
            </div>
          ))
        )}
      </section>

      {selectedList && (
        <section style={panelStyle}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <h2 style={{ ...h2Style, margin: 0 }}>
              {selectedList.contact_list.name} ({selectedList.total_contacts})
            </h2>
            <button type="button" onClick={() => setSelectedList(null)} style={{ ...btnSecondary, padding: '4px 10px' }}>
              Close
            </button>
          </div>
          <div style={{ fontSize: 11, color: '#5f6368', marginBottom: 8 }}>
            Merge fields: {selectedList.available_fields.map((f) => `{${f}}`).join(', ')}
          </div>
          <div style={{ maxHeight: 360, overflowY: 'auto' }}>
            {selectedList.contacts.map((c) => (
              <div key={c.id} style={{ fontSize: 12, padding: '6px 0', borderBottom: '1px solid #f1f3f4' }}>
                <strong>{c.email}</strong>
                {(c.first_name || c.last_name || c.company) && (
                  <span style={{ color: '#5f6368' }}>
                    {' '}— {[c.first_name, c.last_name, c.company].filter(Boolean).join(' • ')}
                  </span>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};

interface TemplatesPanelProps {
  templates: EmailTemplateSummary[];
  onRefresh: () => Promise<void>;
  onError: (msg: string) => void;
  onStatus: (msg: string) => void;
}

export const TemplatesPanel: React.FC<TemplatesPanelProps> = ({
  templates,
  onRefresh,
  onError,
  onStatus,
}) => {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [tplName, setTplName] = useState('');
  const [tplSubject, setTplSubject] = useState('');
  const [tplBody, setTplBody] = useState('');

  const resetForm = () => {
    setEditingId(null);
    setTplName('');
    setTplSubject('');
    setTplBody('');
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      if (editingId) {
        await dashboardApi.updateTemplate(editingId, {
          name: tplName.trim(),
          subject_template: tplSubject,
          html_body_template: tplBody,
        });
        onStatus('Template updated.');
      } else {
        await dashboardApi.createTemplate({
          name: tplName.trim(),
          subject_template: tplSubject,
          html_body_template: tplBody,
        });
        onStatus('Template saved.');
      }
      resetForm();
      await onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to save template');
    }
  };

  return (
    <section style={panelStyle}>
      <h2 style={h2Style}>Email Templates ({templates.length})</h2>
      <form onSubmit={(e) => void handleSave(e)} style={{ display: 'grid', gap: 8, maxWidth: 620, marginBottom: 18 }}>
        <input
          required
          placeholder="Template name (e.g. Cold Intro v1)"
          value={tplName}
          onChange={(e) => setTplName(e.target.value)}
          style={inputStyle}
        />
        <input
          required
          placeholder="Subject template (e.g. Quick question, {first_name|there})"
          value={tplSubject}
          onChange={(e) => setTplSubject(e.target.value)}
          style={inputStyle}
        />
        <textarea
          required
          rows={5}
          placeholder="<p>Hi {first_name|there}, ...</p>"
          value={tplBody}
          onChange={(e) => setTplBody(e.target.value)}
          style={{ ...inputStyle, fontFamily: 'monospace' }}
        />
        <div style={{ display: 'flex', gap: 8 }}>
          <button type="submit" style={btnPrimary}>{editingId ? 'Update Template' : 'Save Template'}</button>
          {editingId && (
            <button type="button" onClick={resetForm} style={btnSecondary}>Cancel Edit</button>
          )}
        </div>
      </form>

      {templates.length === 0 ? (
        <div style={{ fontSize: 13, color: '#5f6368' }}>No saved templates yet.</div>
      ) : (
        templates.map((tpl) => (
          <div
            key={tpl.id}
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              padding: '10px 0',
              borderBottom: '1px solid #f1f3f4',
              fontSize: 13,
            }}
          >
            <div>
              <strong>{tpl.name}</strong>
              <div style={{ fontSize: 12, color: '#5f6368' }}>Subject: {tpl.subject_template}</div>
              {tpl.variables.length > 0 && (
                <div style={{ fontSize: 11, color: '#1a73e8' }}>Variables: {tpl.variables.join(', ')}</div>
              )}
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                type="button"
                onClick={() => {
                  setEditingId(tpl.id);
                  setTplName(tpl.name);
                  setTplSubject(tpl.subject_template);
                  setTplBody(tpl.html_body_template);
                }}
                style={{ ...btnSecondary, padding: '4px 10px' }}
              >
                Edit
              </button>
              <button
                type="button"
                onClick={() =>
                  void dashboardApi
                    .deleteTemplate(tpl.id)
                    .then(onRefresh)
                    .catch((err) => onError(err instanceof Error ? err.message : 'Delete failed'))
                }
                style={{ ...btnSecondary, color: '#c5221f', padding: '4px 10px' }}
              >
                Delete
              </button>
            </div>
          </div>
        ))
      )}
    </section>
  );
};

interface AutoFollowupsPanelProps {
  campaigns: CampaignSummary[];
  selectedCampaignId: string;
  followups: FollowupStep[];
  onSelectCampaign: (id: string) => void;
  onRefreshFollowups: (id: string) => Promise<void>;
  onError: (msg: string) => void;
  onStatus: (msg: string) => void;
}

export const AutoFollowupsPanel: React.FC<AutoFollowupsPanelProps> = ({
  campaigns,
  selectedCampaignId,
  followups,
  onSelectCampaign,
  onRefreshFollowups,
  onError,
  onStatus,
}) => {
  const [delayHours, setDelayHours] = useState(48);
  const [subjectTpl, setSubjectTpl] = useState('');
  const [bodyTpl, setBodyTpl] = useState('<p>Hi {first_name|there}, just checking back on my note.</p>');
  const [stopOnOpen, setStopOnOpen] = useState(false);
  const [stopOnClick, setStopOnClick] = useState(false);
  const [sendToEveryone, setSendToEveryone] = useState(false);
  const [newThread, setNewThread] = useState(false);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCampaignId) return;
    try {
      const nextStep = followups.length + 1;
      await dashboardApi.addFollowup(selectedCampaignId, {
        step_number: nextStep,
        delay_hours: delayHours,
        subject_template: subjectTpl.trim() || undefined,
        html_body_template: bodyTpl,
        stop_on_reply: true,
        stop_on_open: stopOnOpen,
        stop_on_click: stopOnClick,
        send_to_everyone: sendToEveryone,
        new_thread: newThread,
      });
      setSubjectTpl('');
      await onRefreshFollowups(selectedCampaignId);
      onStatus(`Follow-up stage ${nextStep} added.`);
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to add follow-up');
    }
  };

  return (
    <section style={panelStyle}>
      <h2 style={h2Style}>Auto Follow-ups</h2>
      <div style={{ marginBottom: 14, maxWidth: 460 }}>
        <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>Select Campaign</div>
        <select
          value={selectedCampaignId}
          onChange={(e) => onSelectCampaign(e.target.value)}
          style={{ ...inputStyle, width: '100%' }}
        >
          {campaigns.length === 0 ? (
            <option value="">No campaigns available</option>
          ) : (
            campaigns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.status})
              </option>
            ))
          )}
        </select>
      </div>

      {followups.length === 0 ? (
        <div style={{ fontSize: 13, color: '#5f6368', marginBottom: 14 }}>
          No follow-up stages configured for this campaign yet.
        </div>
      ) : (
        <div style={{ display: 'grid', gap: 8, marginBottom: 16 }}>
          {followups.map((step) => (
            <div key={step.id} style={{ padding: 10, borderRadius: 6, background: '#f8f9fa', border: '1px solid #e8eaed', fontSize: 13 }}>
              <div>
                <strong>Stage {step.step_number}</strong> &bull; After {step.delay_hours}h
                {step.new_thread ? ' • New thread' : ' • Same thread'}
                {step.send_to_everyone ? ' • Send to everyone' : ' • Skip replies'}
                {step.stop_on_open ? ' • Stop on open' : ''}
                {step.stop_on_click ? ' • Stop on click' : ''}
              </div>
              {step.subject_template && (
                <div style={{ fontSize: 12, color: '#5f6368', marginTop: 2 }}>
                  Subject: {step.subject_template}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {selectedCampaignId && (
        <form onSubmit={(e) => void handleAdd(e)} style={{ display: 'grid', gap: 8, maxWidth: 580, borderTop: '1px solid #e8eaed', paddingTop: 14 }}>
          <div style={{ fontWeight: 600, fontSize: 13 }}>Add Follow-up Stage</div>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              type="number"
              min={0}
              value={delayHours}
              onChange={(e) => setDelayHours(Number(e.target.value))}
              style={{ ...inputStyle, width: 110 }}
              placeholder="Delay hours"
            />
            <input
              type="text"
              value={subjectTpl}
              onChange={(e) => setSubjectTpl(e.target.value)}
              placeholder="Optional override subject (for new thread)"
              style={{ ...inputStyle, flex: 1 }}
            />
          </div>
          <textarea
            rows={3}
            value={bodyTpl}
            onChange={(e) => setBodyTpl(e.target.value)}
            style={inputStyle}
          />
          <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', fontSize: 12 }}>
            <label><input type="checkbox" checked={stopOnOpen} onChange={(e) => setStopOnOpen(e.target.checked)} /> Stop on Open</label>
            <label><input type="checkbox" checked={stopOnClick} onChange={(e) => setStopOnClick(e.target.checked)} /> Stop on Click</label>
            <label><input type="checkbox" checked={sendToEveryone} onChange={(e) => setSendToEveryone(e.target.checked)} /> Send to Everyone</label>
            <label><input type="checkbox" checked={newThread} onChange={(e) => setNewThread(e.target.checked)} /> Send as New Thread</label>
          </div>
          <button type="submit" style={{ ...btnPrimary, width: 'fit-content' }}>Add Follow-up Stage</button>
        </form>
      )}
    </section>
  );
};

interface ProvidersPanelProps {
  providers: SendingProfile[];
  onRefresh: () => Promise<void>;
  onError: (msg: string) => void;
  onStatus: (msg: string) => void;
}

export const ProvidersPanel: React.FC<ProvidersPanelProps> = ({
  providers,
  onRefresh,
  onError,
  onStatus,
}) => {
  const [providerKind, setProviderKind] = useState<'smtp' | 'ses'>('smtp');
  const [name, setName] = useState('');
  const [sender, setSender] = useState('');
  const [host, setHost] = useState('');
  const [port, setPort] = useState(587);
  const [user, setUser] = useState('');
  const [pass, setPass] = useState('');
  const [sesRegion, setSesRegion] = useState('us-east-1');
  const [sesKeyId, setSesKeyId] = useState('');
  const [sesSecret, setSesSecret] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      if (providerKind === 'smtp') {
        await dashboardApi.createSmtpProvider({
          name,
          sender_email: sender,
          host,
          port,
          username: user,
          password: pass,
        });
      } else {
        await dashboardApi.createSesProvider({
          name,
          sender_email: sender,
          region: sesRegion,
          access_key_id: sesKeyId,
          secret_access_key: sesSecret,
        });
      }
      setName('');
      setSender('');
      setHost('');
      setUser('');
      setPass('');
      setSesKeyId('');
      setSesSecret('');
      await onRefresh();
      onStatus(`${providerKind.toUpperCase()} server profile saved.`);
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to save provider profile');
    }
  };

  return (
    <section style={panelStyle}>
      <h2 style={h2Style}>SMTP Servers &amp; Amazon SES ({providers.length})</h2>
      <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
        <button
          type="button"
          onClick={() => setProviderKind('smtp')}
          style={providerKind === 'smtp' ? btnPrimary : btnSecondary}
        >
          Add SMTP Server
        </button>
        <button
          type="button"
          onClick={() => setProviderKind('ses')}
          style={providerKind === 'ses' ? btnPrimary : btnSecondary}
        >
          Add Amazon SES
        </button>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} style={{ display: 'grid', gap: 8, maxWidth: 520, marginBottom: 16 }}>
        <input required placeholder="Profile name" value={name} onChange={(e) => setName(e.target.value)} style={inputStyle} />
        <input required type="email" placeholder="Sender email" value={sender} onChange={(e) => setSender(e.target.value)} style={inputStyle} />
        {providerKind === 'smtp' ? (
          <>
            <div style={{ display: 'flex', gap: 8 }}>
              <input required placeholder="SMTP host" value={host} onChange={(e) => setHost(e.target.value)} style={{ ...inputStyle, flex: 2 }} />
              <input required type="number" placeholder="Port" value={port} onChange={(e) => setPort(Number(e.target.value))} style={{ ...inputStyle, flex: 1 }} />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <input placeholder="Username" value={user} onChange={(e) => setUser(e.target.value)} style={{ ...inputStyle, flex: 1 }} />
              <input type="password" placeholder="Password" value={pass} onChange={(e) => setPass(e.target.value)} style={{ ...inputStyle, flex: 1 }} />
            </div>
          </>
        ) : (
          <>
            <input required placeholder="AWS Region (e.g. us-east-1)" value={sesRegion} onChange={(e) => setSesRegion(e.target.value)} style={inputStyle} />
            <input required minLength={10} placeholder="AWS Access Key ID" value={sesKeyId} onChange={(e) => setSesKeyId(e.target.value)} style={inputStyle} />
            <input required minLength={10} type="password" placeholder="AWS Secret Access Key" value={sesSecret} onChange={(e) => setSesSecret(e.target.value)} style={inputStyle} />
          </>
        )}
        <button type="submit" style={{ ...btnPrimary, width: 'fit-content' }}>
          Save {providerKind.toUpperCase()} Server
        </button>
      </form>

      {providers.map((prof) => (
        <div
          key={prof.id}
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            fontSize: 13,
            padding: '8px 0',
            borderBottom: '1px solid #f1f3f4',
          }}
        >
          <span>
            <strong>{prof.name}</strong> ({prof.provider_type.toUpperCase()} &bull; {prof.sender_email})
          </span>
          <button
            type="button"
            onClick={() =>
              void dashboardApi
                .deleteProvider(prof.id)
                .then(onRefresh)
                .catch((err) => onError(err instanceof Error ? err.message : 'Delete failed'))
            }
            style={{ ...btnSecondary, color: '#c5221f', padding: '4px 10px' }}
          >
            Delete
          </button>
        </div>
      ))}
    </section>
  );
};
