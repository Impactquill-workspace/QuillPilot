import React, { useState } from 'react';
import type {
  CampaignSummary,
  ContactListSummary,
  EmailTemplateSummary,
  FollowupStep,
  OverviewData,
  SendingProfile,
  SuppressionEntry,
} from '../api';
import {
  AutoFollowupsPanel,
  btnSecondary,
  EmailListsPanel,
  ProvidersPanel,
  SuppressionCategoryPanel,
  TemplatesPanel,
  TrackingPanel,
} from './SettingsPanels';

export type DashboardTab =
  | 'all'
  | 'current'
  | 'previous'
  | 'tracking'
  | 'providers'
  | 'unsubscribes'
  | 'bounces'
  | 'lists'
  | 'templates'
  | 'followups'
  | 'privacy';

type DrawerSectionKey =
  | 'tracking'
  | 'providers'
  | 'unsubscribes'
  | 'bounces'
  | 'lists'
  | 'templates'
  | 'followups'
  | 'privacy';

interface SettingsMenuItem {
  key: DrawerSectionKey;
  label: string;
  icon: React.ReactNode;
}

const SETTINGS_MENU_ITEMS: SettingsMenuItem[] = [
  {
    key: 'tracking',
    label: 'Tracking',
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#202124" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M2 12l5 5L17 7" />
        <path d="M9 12l5 5 8-10" />
      </svg>
    ),
  },
  {
    key: 'providers',
    label: 'SMTP Servers',
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="#202124">
        <ellipse cx="12" cy="6" rx="8" ry="3" />
        <path d="M4 9.5v3c0 1.66 3.58 3 8 3s8-1.34 8-3v-3c-1.72 1.21-4.69 1.85-8 1.85s-6.28-.64-8-1.85zm0 5.5v3c0 1.66 3.58 3 8 3s8-1.34 8-3v-3c-1.72 1.21-4.69 1.85-8 1.85s-6.28-.64-8-1.85z" />
      </svg>
    ),
  },
  {
    key: 'unsubscribes',
    label: 'Unsubscribes',
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#202124" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
        <circle cx="8.5" cy="7" r="4" />
        <line x1="17" y1="8" x2="22" y2="13" />
        <line x1="22" y1="8" x2="17" y2="13" />
      </svg>
    ),
  },
  {
    key: 'bounces',
    label: 'Bounces',
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="#202124">
        <path d="M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3zm3.5 12.09L14.09 15.5 12 13.41 9.91 15.5 8.5 14.09 10.59 12 8.5 9.91 9.91 8.5 12 10.59 14.09 8.5 15.5 9.91 13.41 12l2.09 2.09z" />
      </svg>
    ),
  },
  {
    key: 'lists',
    label: 'Email Lists',
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#202124" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="8" cy="8" r="3.5" fill="#202124" stroke="none" />
        <path d="M2 19c0-2.8 2.7-4.5 6-4.5s6 1.7 6 4.5" fill="#202124" stroke="none" />
        <line x1="16" y1="8" x2="22" y2="8" />
        <line x1="16" y1="13" x2="22" y2="13" />
        <line x1="16" y1="18" x2="22" y2="18" />
      </svg>
    ),
  },
  {
    key: 'templates',
    label: 'Templates',
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#202124" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <line x1="7" y1="9" x2="17" y2="9" />
        <line x1="7" y1="13" x2="17" y2="13" />
        <line x1="7" y1="17" x2="13" y2="17" />
      </svg>
    ),
  },
  {
    key: 'followups',
    label: 'Auto Follow-ups',
    icon: (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="#202124">
        <path d="M14 9V5l7 7-7 7v-4.1c-5 0-8.5 1.6-11 5.1 1-5 4-10 11-11z" />
      </svg>
    ),
  },
  {
    key: 'privacy',
    label: 'Privacy & Account',
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#202124" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <rect x="5" y="11" width="14" height="10" rx="2" />
        <path d="M8 11V7a4 4 0 0 1 8 0v4" />
      </svg>
    ),
  },
];

interface SettingsDrawerProps {
  open: boolean;
  overview: OverviewData | null;
  campaigns: CampaignSummary[];
  selectedCampaignId: string;
  followups: FollowupStep[];
  suppression: SuppressionEntry[];
  providers: SendingProfile[];
  contactLists: ContactListSummary[];
  templates: EmailTemplateSummary[];
  onClose: () => void;
  onSelectCampaign: (id: string) => void;
  onRefreshFollowups: (id: string) => Promise<void>;
  onRefreshSuppression: () => Promise<void>;
  onRefreshProviders: () => Promise<void>;
  onRefreshLists: () => Promise<void>;
  onRefreshTemplates: () => Promise<void>;
  onSyncMailbox: () => Promise<void>;
  onExportData: () => Promise<void>;
  onDeleteAccount: () => Promise<void>;
  onSelectTab: (tab: DashboardTab) => void;
  onStatus: (msg: string) => void;
  onError: (msg: string) => void;
  onLogout: () => void;
}

export const SettingsDrawer: React.FC<SettingsDrawerProps> = ({
  open,
  overview,
  campaigns,
  selectedCampaignId,
  followups,
  suppression,
  providers,
  contactLists,
  templates,
  onClose,
  onSelectCampaign,
  onRefreshFollowups,
  onRefreshSuppression,
  onRefreshProviders,
  onRefreshLists,
  onRefreshTemplates,
  onSyncMailbox,
  onExportData,
  onDeleteAccount,
  onSelectTab,
  onStatus,
  onError,
  onLogout,
}) => {
  const [expandedKey, setExpandedKey] = useState<DrawerSectionKey | null>(null);

  if (!open) return null;

  const renderExpanded = (key: DrawerSectionKey) => {
    if (key === 'tracking' && overview) {
      return (
        <TrackingPanel
          overview={overview}
          onSyncMailbox={onSyncMailbox}
          onSaved={onStatus}
        />
      );
    }
    if (key === 'providers') {
      return (
        <ProvidersPanel
          providers={providers}
          onRefresh={onRefreshProviders}
          onError={onError}
          onStatus={onStatus}
        />
      );
    }
    if (key === 'unsubscribes') {
      return (
        <SuppressionCategoryPanel
          title="Unsubscribes"
          mode="unsubscribe"
          entries={suppression}
          onRefresh={onRefreshSuppression}
          onError={onError}
          onStatus={onStatus}
        />
      );
    }
    if (key === 'bounces') {
      return (
        <SuppressionCategoryPanel
          title="Bounces"
          mode="bounce"
          entries={suppression}
          onRefresh={onRefreshSuppression}
          onSyncMailbox={onSyncMailbox}
          onError={onError}
          onStatus={onStatus}
        />
      );
    }
    if (key === 'lists') {
      return (
        <EmailListsPanel
          lists={contactLists}
          onRefresh={onRefreshLists}
          onError={onError}
          onStatus={onStatus}
        />
      );
    }
    if (key === 'templates') {
      return (
        <TemplatesPanel
          templates={templates}
          onRefresh={onRefreshTemplates}
          onError={onError}
          onStatus={onStatus}
        />
      );
    }
    if (key === 'followups') {
      return (
        <AutoFollowupsPanel
          campaigns={campaigns}
          selectedCampaignId={selectedCampaignId}
          followups={followups}
          onSelectCampaign={onSelectCampaign}
          onRefreshFollowups={onRefreshFollowups}
          onError={onError}
          onStatus={onStatus}
        />
      );
    }
    if (key === 'privacy' && overview) {
      return (
        <div style={{ padding: 12, fontSize: 12 }}>
          <p style={{ marginTop: 0, color: '#5f6368' }}>{overview.tracking_disclaimer}</p>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" onClick={() => void onExportData()} style={btnSecondary}>
              Export My Data (JSON)
            </button>
            <button
              type="button"
              onClick={() => void onDeleteAccount()}
              style={{ ...btnSecondary, color: '#c5221f' }}
            >
              Delete Account
            </button>
          </div>
        </div>
      );
    }
    return null;
  };

  return (
    <div
      role="dialog"
      aria-label="QuillPilot Settings"
      onClick={onClose}
      style={{
        position: 'absolute',
        inset: 0,
        background: 'rgba(15, 17, 26, 0.35)',
        zIndex: 1000,
        display: 'flex',
      }}
    >
      <aside
        onClick={(e) => e.stopPropagation()}
        style={{
          width: expandedKey ? 440 : 330,
          maxWidth: '92vw',
          height: '100%',
          background: '#48366d',
          color: '#ffffff',
          display: 'flex',
          flexDirection: 'column',
          boxShadow: '6px 0 24px rgba(0, 0, 0, 0.28)',
          transition: 'width 0.15s ease',
        }}
      >
        <div
          style={{
            padding: '18px 18px 14px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
          }}
        >
          <h2 style={{ margin: 0, fontSize: 30, fontWeight: 800, letterSpacing: '-0.5px' }}>
            Settings
          </h2>
          <button
            type="button"
            title="Close Settings"
            aria-label="Close Settings"
            onClick={onClose}
            style={{
              width: 36,
              height: 36,
              borderRadius: '50%',
              border: 'none',
              background: '#ffffff',
              color: '#48366d',
              fontSize: 22,
              fontWeight: 800,
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              lineHeight: 1,
            }}
          >
            &times;
          </button>
        </div>

        <div
          style={{
            flex: 1,
            overflowY: 'auto',
            padding: '4px 14px 18px',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          {SETTINGS_MENU_ITEMS.map((item) => {
            const isExpanded = expandedKey === item.key;
            return (
              <div
                key={item.key}
                style={{
                  borderRadius: 6,
                  background: '#ffffff',
                  color: '#202124',
                  boxShadow: '0 2px 6px rgba(0, 0, 0, 0.14)',
                  overflow: 'hidden',
                }}
              >
                <button
                  type="button"
                  onClick={() => setExpandedKey((prev) => (prev === item.key ? null : item.key))}
                  style={{
                    width: '100%',
                    border: 'none',
                    background: '#ffffff',
                    color: '#202124',
                    padding: '14px 16px',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    fontSize: 15,
                    fontWeight: 600,
                    cursor: 'pointer',
                    textAlign: 'left',
                  }}
                >
                  <span>{item.label}</span>
                  <span style={{ display: 'inline-flex', alignItems: 'center' }}>{item.icon}</span>
                </button>
                {isExpanded && (
                  <div
                    style={{
                      borderTop: '1px solid #eceff1',
                      background: '#fafafa',
                      padding: 8,
                    }}
                  >
                    {renderExpanded(item.key)}
                  </div>
                )}
              </div>
            );
          })}

          <div style={{ marginTop: 'auto', paddingTop: 10, display: 'flex', gap: 8 }}>
            <button
              type="button"
              onClick={() => {
                onSelectTab('all');
                onClose();
              }}
              style={{
                flex: 1,
                border: '1px solid rgba(255,255,255,0.35)',
                borderRadius: 6,
                background: 'rgba(255,255,255,0.12)',
                color: '#ffffff',
                padding: '10px 12px',
                fontSize: 13,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              Dashboard
            </button>
            <button
              type="button"
              onClick={() => {
                onClose();
                onLogout();
              }}
              style={{
                flex: 1,
                border: 'none',
                borderRadius: 6,
                background: '#d93025',
                color: '#ffffff',
                padding: '10px 12px',
                fontSize: 13,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              Log out
            </button>
          </div>
        </div>
      </aside>
    </div>
  );
};
