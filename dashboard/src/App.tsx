import React, { useEffect, useState } from 'react';
import {
  consumeInitialViewFromUrl,
  consumeTokenFromUrlHash,
  dashboardApi,
  getSessionToken,
  setSessionToken,
  type CampaignRecipientDetail,
  type CampaignReport,
  type CampaignSummary,
  type ContactListSummary,
  type EmailTemplateSummary,
  type FollowupStep,
  type OverviewData,
  type SendingProfile,
  type SuppressionEntry,
  type UserProfile,
} from './api';
import { SettingsDrawer, type DashboardTab } from './components/SettingsDrawer';
import {
  AutoFollowupsPanel,
  btnPrimary,
  btnSecondary,
  EmailListsPanel,
  h2Style,
  inputStyle,
  panelStyle,
  ProvidersPanel,
  SuppressionCategoryPanel,
  tdStyle,
  TemplatesPanel,
  thStyle,
  TrackingPanel,
} from './components/SettingsPanels';

const SETTINGS_VIEWS: DashboardTab[] = [
  'tracking',
  'providers',
  'unsubscribes',
  'bounces',
  'lists',
  'templates',
  'followups',
  'privacy',
];

export const App: React.FC = () => {
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>('');
  const [report, setReport] = useState<CampaignReport | null>(null);
  const [recipients, setRecipients] = useState<CampaignRecipientDetail[]>([]);
  const [followups, setFollowups] = useState<FollowupStep[]>([]);
  const [suppression, setSuppression] = useState<SuppressionEntry[]>([]);
  const [providers, setProviders] = useState<SendingProfile[]>([]);
  const [contactLists, setContactLists] = useState<ContactListSummary[]>([]);
  const [templates, setTemplates] = useState<EmailTemplateSummary[]>([]);

  const [activeTab, setActiveTab] = useState<DashboardTab>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [filterOpen, setFilterOpen] = useState(false);

  const [settingsDrawerOpen, setSettingsDrawerOpen] = useState(false);
  const [appsMenuOpen, setAppsMenuOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const [newFollowupDelay, setNewFollowupDelay] = useState(48);
  const [newFollowupBody, setNewFollowupBody] = useState(
    '<p>Hi {first_name|there}, just following up on my previous note.</p>'
  );

  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleLogout = () => {
    setSessionToken(null);
    setProfile(null);
    setOverview(null);
    setCampaigns([]);
    setSelectedCampaignId('');
    setReport(null);
    setRecipients([]);
    setFollowups([]);
    setSettingsDrawerOpen(false);
    setAppsMenuOpen(false);
    setHelpOpen(false);
    setStatusMessage('Logged out.');
    setErrorMessage(null);
  };

  const loadAll = async () => {
    if (!getSessionToken()) {
      setProfile(null);
      return;
    }
    try {
      setErrorMessage(null);
      const [me, ov, camps, supp, provs, lists, tpls] = await Promise.all([
        dashboardApi.getProfile(),
        dashboardApi.getOverview(),
        dashboardApi.listCampaigns(),
        dashboardApi.listSuppression(),
        dashboardApi.listProviders(),
        dashboardApi.listContactLists(),
        dashboardApi.listTemplates(),
      ]);
      setProfile(me);
      setOverview(ov);
      setCampaigns(camps);
      setSuppression(supp);
      setProviders(provs);
      setContactLists(lists);
      setTemplates(tpls);
      if (camps.length > 0 && !selectedCampaignId) {
        setSelectedCampaignId(camps[0].id);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load dashboard';
      if (msg.includes('401') || msg.toLowerCase().includes('expired')) {
        setSessionToken(null);
        setProfile(null);
      }
      setErrorMessage(msg);
    }
  };

  const loadSelectedCampaign = async (cid: string) => {
    if (!cid || !getSessionToken()) {
      setReport(null);
      setRecipients([]);
      setFollowups([]);
      return;
    }
    try {
      const [rep, detail, fups] = await Promise.all([
        dashboardApi.getCampaignReport(cid),
        dashboardApi.getCampaignDetail(cid),
        dashboardApi.listFollowups(cid),
      ]);
      setReport(rep);
      setRecipients(detail.recipients);
      setFollowups(fups);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Report load failed');
    }
  };

  useEffect(() => {
    const initialView = consumeInitialViewFromUrl();
    consumeTokenFromUrlHash();
    if (initialView === 'settings') {
      setSettingsDrawerOpen(true);
    } else if (
      initialView &&
      (['all', 'current', 'previous', ...SETTINGS_VIEWS] as string[]).includes(initialView)
    ) {
      setActiveTab(initialView as DashboardTab);
    }
    void loadAll();
  }, []);

  useEffect(() => {
    void loadSelectedCampaign(selectedCampaignId);
  }, [selectedCampaignId]);

  useEffect(() => {
    if (!profile) return;
    const timer = window.setInterval(() => {
      void loadAll();
      if (selectedCampaignId) {
        void loadSelectedCampaign(selectedCampaignId);
      }
    }, 15000);
    return () => window.clearInterval(timer);
  }, [Boolean(profile), selectedCampaignId]);

  const handleSignIn = async () => {
    try {
      setErrorMessage(null);
      setStatusMessage('Opening Google consent window...');
      const { login_id, auth_url } = await dashboardApi.initGoogleAuth();
      window.open(auth_url, '_blank', 'noopener');

      for (let i = 0; i < 80; i += 1) {
        await new Promise((r) => setTimeout(r, 1500));
        const poll = await dashboardApi.pollGoogleAuth(login_id);
        if (poll.status === 'completed' && poll.access_token) {
          setSessionToken(poll.access_token);
          setStatusMessage('Signed in!');
          await loadAll();
          return;
        }
        if (poll.status === 'failed' || poll.status === 'expired') {
          throw new Error(poll.error_message || `OAuth ${poll.status}`);
        }
      }
      throw new Error('Sign-in timed out');
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Sign-in failed');
    }
  };

  const handleSyncMailbox = async () => {
    try {
      setErrorMessage(null);
      const res = await dashboardApi.syncMailbox();
      setStatusMessage(
        `Synced: ${res.replies_matched} replies, ${res.bounces_matched} bounces, ${res.followups_cancelled} follow-ups stopped.`
      );
      await loadAll();
      if (selectedCampaignId) {
        await loadSelectedCampaign(selectedCampaignId);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Sync failed');
    }
  };

  const handleCampaignAction = async (
    cid: string,
    action: 'start' | 'pause' | 'resume' | 'cancel' | 'retry-failed'
  ) => {
    try {
      setErrorMessage(null);
      await dashboardApi.campaignAction(cid, action);
      setStatusMessage(`Campaign ${action} requested.`);
      await loadAll();
      if (selectedCampaignId === cid) {
        await loadSelectedCampaign(cid);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : `Failed to ${action} campaign`);
    }
  };

  const handleAddFollowup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCampaignId) return;
    try {
      setErrorMessage(null);
      const nextStep = followups.length + 1;
      await dashboardApi.addFollowup(selectedCampaignId, {
        step_number: nextStep,
        delay_hours: newFollowupDelay,
        html_body_template: newFollowupBody,
      });
      setFollowups(await dashboardApi.listFollowups(selectedCampaignId));
      setStatusMessage(`Follow-up step ${nextStep} added.`);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to add follow-up');
    }
  };

  const handleExportData = async () => {
    try {
      const exported = await dashboardApi.exportData();
      const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'quillpilot-export.json';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Export failed');
    }
  };

  const handleDeleteAccount = async () => {
    if (!window.confirm('Permanently delete your account, tokens, contacts, and campaigns?')) {
      return;
    }
    try {
      await dashboardApi.deleteAccount();
      handleLogout();
      setStatusMessage('Account permanently deleted.');
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Account deletion failed');
    }
  };

  const formatMetric = (count: number, total: number) => {
    const pct = total > 0 ? Math.round((count / total) * 100) : 0;
    return `${count} (${pct}%)`;
  };

  const filteredCampaigns = campaigns.filter((c) => {
    if (activeTab === 'current' && !['running', 'paused', 'scheduled', 'draft'].includes(c.status)) {
      return false;
    }
    if (activeTab === 'previous' && !['completed', 'cancelled', 'failed'].includes(c.status)) {
      return false;
    }
    if (statusFilter !== 'all' && c.status !== statusFilter) {
      return false;
    }
    const q = searchQuery.trim().toLowerCase();
    if (
      q &&
      !c.name.toLowerCase().includes(q) &&
      !(c.subject_template || '').toLowerCase().includes(q) &&
      !c.id.toLowerCase().includes(q)
    ) {
      return false;
    }
    return true;
  });

  const isCampaignTab = activeTab === 'all' || activeTab === 'current' || activeTab === 'previous';
  const unsubCount = suppression.filter(
    (s) => s.reason === 'unsubscribe' || s.reason === 'manual'
  ).length;
  const bounceCount = suppression.filter((s) => s.reason === 'bounce').length;

  return (
    <div style={{ minHeight: '100vh', position: 'relative', background: '#f4f6f9', fontFamily: "'Google Sans', system-ui, sans-serif", color: '#202124' }}>
      <SettingsDrawer
        open={settingsDrawerOpen}
        overview={overview}
        campaigns={campaigns}
        selectedCampaignId={selectedCampaignId}
        followups={followups}
        suppression={suppression}
        providers={providers}
        contactLists={contactLists}
        templates={templates}
        onClose={() => setSettingsDrawerOpen(false)}
        onSelectCampaign={setSelectedCampaignId}
        onRefreshFollowups={async (id) => setFollowups(await dashboardApi.listFollowups(id))}
        onRefreshSuppression={async () => setSuppression(await dashboardApi.listSuppression())}
        onRefreshProviders={async () => setProviders(await dashboardApi.listProviders())}
        onRefreshLists={async () => setContactLists(await dashboardApi.listContactLists())}
        onRefreshTemplates={async () => setTemplates(await dashboardApi.listTemplates())}
        onSyncMailbox={handleSyncMailbox}
        onExportData={handleExportData}
        onDeleteAccount={handleDeleteAccount}
        onSelectTab={(tab) => setActiveTab(tab)}
        onStatus={(msg) => setStatusMessage(msg)}
        onError={(msg) => setErrorMessage(msg)}
        onLogout={handleLogout}
      />

      <header style={{ background: '#ffffff', borderBottom: '1px solid #e0e0e0', padding: '0 20px', height: 60, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <button
            type="button"
            onClick={() => setActiveTab('all')}
            style={{ display: 'flex', alignItems: 'center', gap: 10, border: 'none', background: 'transparent', cursor: 'pointer', padding: 0, textAlign: 'left' }}
            title="QuillPilot Dashboard Home"
          >
            <span style={{ width: 34, height: 34, borderRadius: 8, background: '#d93025', color: '#fff', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800, fontSize: 18 }}>
              Q
            </span>
            <div>
              <div style={{ fontWeight: 700, fontSize: 18, color: '#c5221f', lineHeight: 1.1 }}>QuillPilot</div>
              <div style={{ fontSize: 11, color: '#5f6368' }}>Campaign &amp; Engagement Dashboard</div>
            </div>
          </button>

          {profile && SETTINGS_VIEWS.includes(activeTab) && (
            <button
              type="button"
              onClick={() => setActiveTab('all')}
              style={{ ...btnSecondary, padding: '5px 10px', fontSize: 12 }}
            >
              &larr; Back to Dashboard
            </button>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', height: '100%' }}>
          {profile ? (
            <>
              <div style={{ display: 'flex', gap: 8, marginRight: 14 }}>
                <button type="button" onClick={() => void handleSyncMailbox()} style={{ ...btnSecondary, padding: '6px 10px', fontSize: 12 }}>
                  Sync Replies &amp; Bounces
                </button>
                <button
                  type="button"
                  onClick={() => {
                    void loadAll();
                    if (selectedCampaignId) void loadSelectedCampaign(selectedCampaignId);
                  }}
                  style={{ ...btnSecondary, padding: '6px 10px', fontSize: 12 }}
                >
                  Refresh
                </button>
              </div>

              <span style={{ fontSize: 13, color: '#5f6368', paddingRight: 16, borderRight: '1px solid #eceff1', height: '100%', display: 'inline-flex', alignItems: 'center' }}>
                {profile.user.email}
              </span>

              <div style={{ position: 'relative', height: '100%', display: 'flex', alignItems: 'center' }}>
                <button
                  type="button"
                  title="Help & Tracking Setup"
                  aria-label="Help"
                  onClick={() => {
                    setHelpOpen((v) => !v);
                    setAppsMenuOpen(false);
                  }}
                  style={headerIconCellStyle}
                >
                  <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#80868b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="10" />
                    <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
                    <line x1="12" y1="17" x2="12.01" y2="17" />
                  </svg>
                </button>
                {helpOpen && (
                  <div style={popoverStyle}>
                    <div style={{ fontWeight: 700, marginBottom: 6 }}>QuillPilot Help &amp; Tracking Tips</div>
                    <div style={{ fontSize: 12, color: '#5f6368', lineHeight: 1.5 }}>
                      <p style={{ margin: '0 0 6px' }}><strong>Dashboard:</strong> Inspect opens, clicks, replies, bounces, and recipient timelines.</p>
                      <p style={{ margin: '0 0 6px' }}><strong>Settings (Gear):</strong> Configure Tracking, SMTP/SES Servers, Unsubscribes, Bounces, Email Lists, Templates, and Auto Follow-ups.</p>
                      <p style={{ margin: 0 }}><strong>Live Gmail Opens:</strong> Ensure <code>PUBLIC_BASE_URL</code> in <code>.env</code> points to an HTTPS tunnel so Google&apos;s image proxy reaches your server.</p>
                    </div>
                  </div>
                )}
              </div>

              <div style={{ position: 'relative', height: '100%', display: 'flex', alignItems: 'center' }}>
                <button
                  type="button"
                  title="Quick Menu (Dashboard & Tools)"
                  aria-label="Dashboard Menu"
                  onClick={() => {
                    setAppsMenuOpen((v) => !v);
                    setHelpOpen(false);
                  }}
                  style={headerIconCellStyle}
                >
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="#80868b">
                    <rect x="3" y="3" width="4" height="4" rx="1" />
                    <rect x="10" y="3" width="4" height="4" rx="1" />
                    <rect x="17" y="3" width="4" height="4" rx="1" />
                    <rect x="3" y="10" width="4" height="4" rx="1" />
                    <rect x="10" y="10" width="4" height="4" rx="1" />
                    <rect x="17" y="10" width="4" height="4" rx="1" />
                    <rect x="3" y="17" width="4" height="4" rx="1" />
                    <rect x="10" y="17" width="4" height="4" rx="1" />
                    <rect x="17" y="17" width="4" height="4" rx="1" />
                  </svg>
                </button>
                {appsMenuOpen && (
                  <div style={{ ...popoverStyle, width: 220 }}>
                    <div style={{ fontWeight: 700, fontSize: 12, color: '#5f6368', marginBottom: 6 }}>
                      QUICK NAVIGATION
                    </div>
                    {(
                      [
                        ['all', 'Dashboard (Campaigns)'],
                        ['tracking', 'Tracking'],
                        ['providers', 'SMTP Servers'],
                        ['unsubscribes', 'Unsubscribes'],
                        ['bounces', 'Bounces'],
                        ['lists', 'Email Lists'],
                        ['templates', 'Templates'],
                        ['followups', 'Auto Follow-ups'],
                        ['privacy', 'Privacy & Account'],
                      ] as const
                    ).map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => {
                          setActiveTab(k);
                          setAppsMenuOpen(false);
                        }}
                        style={{
                          width: '100%',
                          textAlign: 'left',
                          border: 'none',
                          background: activeTab === k ? '#eef4fe' : 'transparent',
                          color: activeTab === k ? '#1a73e8' : '#202124',
                          padding: '7px 8px',
                          borderRadius: 5,
                          fontSize: 13,
                          fontWeight: activeTab === k ? 600 : 500,
                          cursor: 'pointer',
                        }}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <button
                type="button"
                title="Settings"
                aria-label="Settings"
                onClick={() => {
                  setSettingsDrawerOpen(true);
                  setAppsMenuOpen(false);
                  setHelpOpen(false);
                }}
                style={headerIconCellStyle}
              >
                <svg width="19" height="19" viewBox="0 0 24 24" fill="#80868b">
                  <path d="M19.14 12.94c.04-.31.06-.63.06-.94s-.02-.63-.06-.94l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.6-.22l-2.39.96a7.04 7.04 0 0 0-1.63-.94l-.36-2.54a.48.48 0 0 0-.48-.41h-3.84a.48.48 0 0 0-.48.41l-.36 2.54c-.58.23-1.13.54-1.63.94l-2.39-.96a.5.5 0 0 0-.6.22L2.71 8.84a.5.5 0 0 0 .12.64l2.03 1.58c-.04.31-.06.63-.06.94s.02.63.06.94L2.83 14.52a.5.5 0 0 0-.12.64l1.92 3.32a.5.5 0 0 0 .6.22l2.39-.96c.5.4 1.05.71 1.63.94l.36 2.54a.48.48 0 0 0 .48.41h3.84a.48.48 0 0 0 .48-.41l.36-2.54c.58-.23 1.13-.54 1.63-.94l2.39.96a.5.5 0 0 0 .6-.22l1.92-3.32a.5.5 0 0 0-.12-.64l-2.03-1.58zM12 15.6A3.6 3.6 0 1 1 12 8.4a3.6 3.6 0 0 1 0 7.2z" />
                </svg>
              </button>

              <button
                type="button"
                title="Log out"
                aria-label="Log out"
                onClick={handleLogout}
                style={{ ...headerIconCellStyle, borderRight: 'none' }}
              >
                <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#80868b" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M18.36 6.64a9 9 0 1 1-12.73 0" />
                  <line x1="12" y1="2" x2="12" y2="12" />
                </svg>
              </button>
            </>
          ) : (
            <button type="button" onClick={() => void handleSignIn()} style={btnPrimary}>
              Sign up with Google
            </button>
          )}
        </div>
      </header>

      <main style={{ maxWidth: 1200, margin: '20px auto', padding: '0 18px' }}>
        {statusMessage && <div style={bannerOk}>{statusMessage}</div>}
        {errorMessage && <div style={bannerErr}>{errorMessage}</div>}

        {!profile && (
          <div style={{ ...panelStyle, textAlign: 'center', padding: 48 }}>
            <h2 style={{ marginTop: 0 }}>Connect your Google account</h2>
            <p style={{ color: '#5f6368', marginBottom: 20 }}>
              Open this page from Gmail&apos;s Dashboard button or sign in with Google to inspect campaign opens, clicks, replies, and bounces.
            </p>
            <button type="button" onClick={() => void handleSignIn()} style={btnPrimary}>
              Sign up with Google
            </button>
          </div>
        )}

        {profile && overview && (
          <>
            {overview.is_local_tracking_url && (
              <div style={bannerWarn}>
                <strong>Local Tracking Notice ({overview.public_base_url}):</strong> Gmail loads open-tracking pixels from Google&apos;s cloud image proxy, which cannot reach <code>localhost</code>. Set a public HTTPS tunnel (<code>ngrok</code> / Cloudflare Tunnel) in <code>PUBLIC_BASE_URL</code> inside <code>.env</code> for live Gmail Opens; same-machine link clicks work normally.
              </div>
            )}

            <section style={{ display: 'grid', gridTemplateColumns: 'repeat(6, 1fr)', gap: 10, marginBottom: 16 }}>
              <MetricCard label="Campaigns" value={overview.total_campaigns} />
              <MetricCard label="Sent" value={overview.total_sent} />
              <MetricCard label="Opens (Est.)" value={overview.estimated_opens} />
              <MetricCard label="Clicks (Est.)" value={overview.estimated_clicks} />
              <MetricCard label="Replies" value={overview.total_replies} />
              <MetricCard label="Bounces / Unsubs" value={`${overview.total_bounces} / ${overview.total_unsubscribes}`} />
            </section>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #dadce0', marginBottom: 14, flexWrap: 'wrap', gap: 10 }}>
              <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
                {(
                  [
                    ['all', `All Campaigns (${campaigns.length})`],
                    ['current', 'Current Campaigns'],
                    ['previous', 'Previous Campaigns'],
                    ['unsubscribes', `Unsubscribes (${unsubCount})`],
                    ['bounces', `Bounces (${bounceCount})`],
                    ['lists', `Email Lists (${contactLists.length})`],
                    ['templates', `Templates (${templates.length})`],
                    ['providers', `SMTP Servers (${providers.length})`],
                  ] as const
                ).map(([tabKey, label]) => (
                  <button
                    key={tabKey}
                    type="button"
                    onClick={() => setActiveTab(tabKey)}
                    style={{
                      border: 'none',
                      background: 'transparent',
                      padding: '10px 4px',
                      fontSize: 13,
                      fontWeight: 600,
                      cursor: 'pointer',
                      color: activeTab === tabKey ? '#1a73e8' : '#5f6368',
                      borderBottom: activeTab === tabKey ? '2px solid #1a73e8' : '2px solid transparent',
                    }}
                  >
                    {label}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => setSettingsDrawerOpen(true)}
                  style={{
                    border: 'none',
                    background: 'transparent',
                    padding: '10px 4px',
                    fontSize: 13,
                    fontWeight: 600,
                    cursor: 'pointer',
                    color: '#48366d',
                  }}
                >
                  All Settings &rsaquo;
                </button>
              </div>

              {isCampaignTab && (
                <div style={{ position: 'relative', display: 'flex', alignItems: 'center', marginBottom: 6 }}>
                  <input
                    type="search"
                    placeholder="Search Campaigns..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    style={{ ...inputStyle, width: 250, paddingRight: 32 }}
                  />
                  <button
                    type="button"
                    title="Filter campaigns by status"
                    onClick={() => setFilterOpen((v) => !v)}
                    style={{
                      position: 'absolute',
                      right: 6,
                      border: 'none',
                      background: 'transparent',
                      cursor: 'pointer',
                      color: statusFilter !== 'all' ? '#1a73e8' : '#5f6368',
                      padding: 2,
                      display: 'inline-flex',
                    }}
                  >
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <line x1="4" y1="6" x2="20" y2="6" />
                      <line x1="7" y1="12" x2="17" y2="12" />
                      <line x1="10" y1="18" x2="14" y2="18" />
                    </svg>
                  </button>
                  {filterOpen && (
                    <div style={{ ...popoverStyle, top: 38, right: 0, width: 170 }}>
                      <div style={{ fontSize: 11, fontWeight: 700, color: '#5f6368', marginBottom: 4 }}>STATUS FILTER</div>
                      {['all', 'running', 'scheduled', 'paused', 'draft', 'completed', 'cancelled'].map((st) => (
                        <button
                          key={st}
                          type="button"
                          onClick={() => {
                            setStatusFilter(st);
                            setFilterOpen(false);
                          }}
                          style={{
                            width: '100%',
                            textAlign: 'left',
                            border: 'none',
                            background: statusFilter === st ? '#eef4fe' : 'transparent',
                            color: statusFilter === st ? '#1a73e8' : '#202124',
                            padding: '5px 8px',
                            borderRadius: 4,
                            fontSize: 12,
                            cursor: 'pointer',
                            textTransform: 'capitalize',
                          }}
                        >
                          {st}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {isCampaignTab && (
              <>
                <section style={{ ...panelStyle, padding: 0, overflowX: 'auto', marginBottom: 18 }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                    <thead>
                      <tr style={{ background: '#f8f9fa', borderBottom: '1px solid #dadce0', textAlign: 'left' }}>
                        <th style={thStyle}>ID</th>
                        <th style={thStyle}>Campaign</th>
                        <th style={thStyle}>Recipients</th>
                        <th style={thStyle}>Sent</th>
                        <th style={thStyle}>Opens</th>
                        <th style={thStyle}>Clicks</th>
                        <th style={thStyle}>Replies</th>
                        <th style={thStyle}>Bounces</th>
                        <th style={thStyle}>Unsubs</th>
                        <th style={thStyle}>Mode</th>
                        <th style={thStyle}>Status</th>
                        <th style={thStyle}>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredCampaigns.length === 0 ? (
                        <tr>
                          <td colSpan={12} style={{ padding: 18, color: '#5f6368', textAlign: 'center' }}>
                            No campaigns match this filter.
                          </td>
                        </tr>
                      ) : (
                        filteredCampaigns.map((camp) => {
                          const sentBase = Math.max(camp.stats.sent, camp.stats.total_recipients);
                          const selected = camp.id === selectedCampaignId;
                          const hasDistinctSubject =
                            Boolean(camp.subject_template) &&
                            camp.subject_template !== camp.name;
                          return (
                            <tr
                              key={camp.id}
                              onClick={() => setSelectedCampaignId(camp.id)}
                              style={{
                                borderBottom: '1px solid #f1f3f4',
                                background: selected ? '#eef4fe' : '#ffffff',
                                cursor: 'pointer',
                              }}
                            >
                              <td style={tdStyle}>{camp.id.slice(0, 8)}</td>
                              <td style={tdStyle}>
                                <div style={{ fontWeight: 600, color: '#1a73e8' }}>{camp.name}</div>
                                {hasDistinctSubject && (
                                  <div style={{ fontSize: 11, color: '#5f6368' }}>
                                    Subject: {camp.subject_template}
                                  </div>
                                )}
                              </td>
                              <td style={tdStyle}>{camp.stats.total_recipients}</td>
                              <td style={tdStyle}>{camp.stats.sent}</td>
                              <td style={tdStyle}>{formatMetric(camp.stats.unique_opens ?? 0, sentBase)}</td>
                              <td style={tdStyle}>{formatMetric(camp.stats.unique_clicks ?? 0, sentBase)}</td>
                              <td style={tdStyle}>{formatMetric(camp.stats.replies ?? 0, sentBase)}</td>
                              <td style={tdStyle}>{camp.stats.bounces ?? 0}</td>
                              <td style={tdStyle}>{camp.stats.unsubscribes ?? 0}</td>
                              <td style={tdStyle}>{camp.action_mode === 'drafts' ? 'Drafts' : camp.provider_type.toUpperCase()}</td>
                              <td style={tdStyle}>{camp.status.toUpperCase()}</td>
                              <td style={tdStyle} onClick={(e) => e.stopPropagation()}>
                                <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                                  {(camp.status === 'draft' || camp.status === 'scheduled') && (
                                    <button type="button" style={miniBtn} onClick={() => void handleCampaignAction(camp.id, 'start')}>Start</button>
                                  )}
                                  {camp.status === 'running' && (
                                    <button type="button" style={miniBtn} onClick={() => void handleCampaignAction(camp.id, 'pause')}>Pause</button>
                                  )}
                                  {camp.status === 'paused' && (
                                    <button type="button" style={miniBtn} onClick={() => void handleCampaignAction(camp.id, 'resume')}>Resume</button>
                                  )}
                                  {['running', 'paused', 'scheduled'].includes(camp.status) && (
                                    <button type="button" style={{ ...miniBtn, background: '#c5221f' }} onClick={() => void handleCampaignAction(camp.id, 'cancel')}>Cancel</button>
                                  )}
                                  {camp.stats.failed > 0 && camp.status !== 'cancelled' && (
                                    <button type="button" style={miniBtn} onClick={() => void handleCampaignAction(camp.id, 'retry-failed')}>Retry</button>
                                  )}
                                </div>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </section>

                {report && (
                  <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1fr', gap: 16 }}>
                    <section style={panelStyle}>
                      <h2 style={h2Style}>Recipient Engagement — {report.campaign_name}</h2>
                      <div style={{ fontSize: 12, color: '#5f6368', marginBottom: 10 }}>
                        Unique Opens: <strong>{report.estimated_unique_opens}</strong> ({report.estimated_total_opens} total) &bull;
                        Unique Clicks: <strong>{report.estimated_unique_clicks}</strong> ({report.estimated_total_clicks} total) &bull;
                        Replies: <strong>{report.replies}</strong> &bull; Bounces: <strong>{report.bounces}</strong> &bull; Unsubs: <strong>{report.unsubscribes}</strong>
                      </div>
                      <div style={{ overflowX: 'auto' }}>
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                          <thead>
                            <tr style={{ borderBottom: '1px solid #dadce0', textAlign: 'left' }}>
                              <th style={thStyle}>Recipient</th>
                              <th style={thStyle}>Status</th>
                              <th style={thStyle}>Opens</th>
                              <th style={thStyle}>Clicks</th>
                              <th style={thStyle}>Replied</th>
                              <th style={thStyle}>Bounced</th>
                              <th style={thStyle}>Unsub</th>
                            </tr>
                          </thead>
                          <tbody>
                            {recipients.map((rec) => (
                              <tr key={rec.id} style={{ borderBottom: '1px solid #f1f3f4' }}>
                                <td style={tdStyle}>{rec.email}</td>
                                <td style={tdStyle}>
                                  <div>{rec.status}</div>
                                  {rec.last_error && (
                                    <div style={{ fontSize: 10, color: '#c5221f', marginTop: 2 }}>
                                      {rec.last_error}
                                    </div>
                                  )}
                                </td>
                                <td style={tdStyle}>{rec.open_count}</td>
                                <td style={tdStyle}>{rec.click_count}</td>
                                <td style={tdStyle}>{rec.replied_at ? 1 : 0}</td>
                                <td style={tdStyle}>{rec.bounced_at ? 1 : 0}</td>
                                <td style={tdStyle}>{rec.unsubscribed_at ? 1 : 0}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>

                    <section style={panelStyle}>
                      <h2 style={h2Style}>Recent Events &amp; Follow-ups</h2>
                      <div style={{ maxHeight: 190, overflowY: 'auto', marginBottom: 14 }}>
                        {report.recent_events.length === 0 ? (
                          <div style={{ fontSize: 12, color: '#5f6368' }}>No events recorded yet.</div>
                        ) : (
                          report.recent_events.map((ev) => (
                            <div key={ev.id} style={{ fontSize: 12, padding: '6px 0', borderBottom: '1px solid #f1f3f4' }}>
                              <strong>{ev.event_type.toUpperCase()}</strong> — {ev.email}
                              {typeof ev.event_metadata?.url === 'string' && (
                                <span style={{ color: '#1a73e8' }}> ({ev.event_metadata.url})</span>
                              )}
                              <div style={{ fontSize: 11, color: '#5f6368' }}>
                                {new Date(ev.occurred_at).toLocaleString()}
                              </div>
                            </div>
                          ))
                        )}
                      </div>

                      <h3 style={{ fontSize: 14, marginBottom: 6 }}>Follow-up Sequence ({followups.length})</h3>
                      {followups.map((step) => (
                        <div key={step.id} style={{ fontSize: 12, padding: 6, background: '#f8f9fa', borderRadius: 6, marginBottom: 6 }}>
                          Step {step.step_number} — after {step.delay_hours}h
                        </div>
                      ))}
                      <form onSubmit={(e) => void handleAddFollowup(e)} style={{ display: 'flex', gap: 6, marginTop: 8 }}>
                        <input
                          type="number"
                          min={0}
                          value={newFollowupDelay}
                          onChange={(e) => setNewFollowupDelay(Number(e.target.value))}
                          style={{ ...inputStyle, width: 70 }}
                          title="Delay hours"
                        />
                        <input
                          type="text"
                          value={newFollowupBody}
                          onChange={(e) => setNewFollowupBody(e.target.value)}
                          style={{ ...inputStyle, flex: 1 }}
                        />
                        <button type="submit" style={btnPrimary}>Add</button>
                      </form>
                    </section>
                  </div>
                )}
              </>
            )}

            {activeTab === 'tracking' && (
              <TrackingPanel
                overview={overview}
                onSyncMailbox={handleSyncMailbox}
                onSaved={(msg) => {
                  setErrorMessage(null);
                  setStatusMessage(msg);
                  void loadAll();
                }}
              />
            )}

            {activeTab === 'providers' && (
              <ProvidersPanel
                providers={providers}
                onRefresh={async () => setProviders(await dashboardApi.listProviders())}
                onError={setErrorMessage}
                onStatus={setStatusMessage}
              />
            )}

            {activeTab === 'unsubscribes' && (
              <SuppressionCategoryPanel
                title="Unsubscribes & Manual Suppressions"
                mode="unsubscribe"
                entries={suppression}
                onRefresh={async () => setSuppression(await dashboardApi.listSuppression())}
                onError={setErrorMessage}
                onStatus={setStatusMessage}
              />
            )}

            {activeTab === 'bounces' && (
              <SuppressionCategoryPanel
                title="Bounces"
                mode="bounce"
                entries={suppression}
                onRefresh={async () => setSuppression(await dashboardApi.listSuppression())}
                onSyncMailbox={handleSyncMailbox}
                onError={setErrorMessage}
                onStatus={setStatusMessage}
              />
            )}

            {activeTab === 'lists' && (
              <EmailListsPanel
                lists={contactLists}
                onRefresh={async () => setContactLists(await dashboardApi.listContactLists())}
                onError={setErrorMessage}
                onStatus={setStatusMessage}
              />
            )}

            {activeTab === 'templates' && (
              <TemplatesPanel
                templates={templates}
                onRefresh={async () => setTemplates(await dashboardApi.listTemplates())}
                onError={setErrorMessage}
                onStatus={setStatusMessage}
              />
            )}

            {activeTab === 'followups' && (
              <AutoFollowupsPanel
                campaigns={campaigns}
                selectedCampaignId={selectedCampaignId}
                followups={followups}
                onSelectCampaign={setSelectedCampaignId}
                onRefreshFollowups={async (id) => setFollowups(await dashboardApi.listFollowups(id))}
                onError={setErrorMessage}
                onStatus={setStatusMessage}
              />
            )}

            {activeTab === 'privacy' && (
              <section style={panelStyle}>
                <h2 style={h2Style}>Privacy, Data Export &amp; Account Deletion</h2>
                <p style={{ fontSize: 13, color: '#5f6368' }}>{overview.tracking_disclaimer}</p>
                <div style={{ display: 'flex', gap: 10 }}>
                  <button type="button" onClick={() => void handleExportData()} style={btnSecondary}>
                    Export My Data (JSON)
                  </button>
                  <button type="button" onClick={() => void handleDeleteAccount()} style={{ ...btnSecondary, color: '#c5221f' }}>
                    Delete Account &amp; Revoke Tokens
                  </button>
                </div>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
};

const MetricCard: React.FC<{ label: string; value: string | number }> = ({ label, value }) => (
  <div style={{ padding: 12, borderRadius: 8, border: '1px solid #e0e0e0', background: '#fff' }}>
    <div style={{ fontSize: 11, color: '#5f6368', fontWeight: 500 }}>{label}</div>
    <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>{value}</div>
  </div>
);

const headerIconCellStyle: React.CSSProperties = {
  height: '100%',
  width: 52,
  border: 'none',
  borderRight: '1px solid #eceff1',
  background: 'transparent',
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
};

const popoverStyle: React.CSSProperties = {
  position: 'absolute',
  top: 56,
  right: 4,
  width: 280,
  background: '#ffffff',
  border: '1px solid #dadce0',
  borderRadius: 8,
  boxShadow: '0 8px 24px rgba(0,0,0,0.16)',
  padding: 12,
  zIndex: 500,
};

const miniBtn: React.CSSProperties = {
  border: 'none',
  background: '#1a73e8',
  color: '#fff',
  borderRadius: 4,
  padding: '4px 8px',
  fontSize: 11,
  cursor: 'pointer',
};
const bannerOk: React.CSSProperties = {
  padding: 10,
  borderRadius: 8,
  background: '#e6f4ea',
  color: '#137333',
  marginBottom: 12,
  fontSize: 13,
};
const bannerErr: React.CSSProperties = {
  padding: 10,
  borderRadius: 8,
  background: '#fce8e6',
  color: '#c5221f',
  marginBottom: 12,
  fontSize: 13,
};
const bannerWarn: React.CSSProperties = {
  padding: 10,
  borderRadius: 8,
  background: '#fef7e0',
  border: '1px solid #fbbc04',
  color: '#5f4300',
  marginBottom: 14,
  fontSize: 12,
  lineHeight: 1.45,
};
