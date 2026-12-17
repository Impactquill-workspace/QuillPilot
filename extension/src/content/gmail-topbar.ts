import { getAuthState, getExtensionSettings, logoutExtension } from '../shared/api';
import {
  openBuildListModal,
  openConnectGoogleModal,
  openConnectListModal,
  openReportsModal,
} from './gmail-modals';
import { showGmailSnackbar } from './gmail-ui';

const TOPBAR_HOST_ID = 'quillpilot-topbar-host';
const PROMPT_DISMISSED_KEY = 'quillpilotConnectPromptDismissed';

let checkedInitialAuthPrompt = false;

async function maybeShowInitialConnectPrompt(): Promise<void> {
  if (checkedInitialAuthPrompt) return;
  checkedInitialAuthPrompt = true;

  const stored = await chrome.storage.local.get({ [PROMPT_DISMISSED_KEY]: false });
  if (stored[PROMPT_DISMISSED_KEY]) return;

  const auth = await getAuthState();
  const isConnected = auth.ok && (auth.data?.googleAccounts ?? []).some((a) => a.is_connected);
  if (!isConnected) {
    void openConnectGoogleModal({
      onDismiss: () => {
        void chrome.storage.local.set({ [PROMPT_DISMISSED_KEY]: true });
      },
    });
  }
}

/**
 * Inject QuillPilot's 3 signature top-bar icons next to Gmail's search bar:
 * 1. Google Sheets spreadsheet icon
 * 2. Build Email List / Follow-ups (@ envelope) icon
 * 3. QuillPilot Dashboard / Campaign Reports (chart) icon
 */
export function ensureGmailTopbar(): void {
  if (document.getElementById(TOPBAR_HOST_ID)) {
    return;
  }

  const host = document.createElement('div');
  host.id = TOPBAR_HOST_ID;

  const shadow = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = `
    .bar {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      margin: 0 8px;
      font-family: 'Google Sans', Roboto, Arial, sans-serif;
    }
    .icon-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 34px;
      height: 34px;
      padding: 0;
      border-radius: 6px;
      cursor: pointer;
      border: 1px solid #dadce0;
      background: #f1f3f4;
      transition: background 0.15s ease, box-shadow 0.15s ease;
    }
    .icon-btn:hover {
      background: #e8eaed;
      box-shadow: 0 1px 3px rgba(0,0,0,0.14);
    }
    .icon-btn svg {
      width: 20px;
      height: 20px;
      display: block;
    }
    .dash-wrap {
      position: relative;
      display: inline-flex;
      align-items: center;
    }
    .dash-split-main {
      border-top-right-radius: 0;
      border-bottom-right-radius: 0;
    }
    .dash-split-caret {
      width: 18px;
      height: 34px;
      padding: 0;
      border: 1px solid #dadce0;
      border-left: none;
      border-radius: 0 6px 6px 0;
      background: #f1f3f4;
      color: #5f6368;
      font-size: 10px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }
    .dash-split-caret:hover {
      background: #e8eaed;
      color: #202124;
    }
    .dash-menu {
      position: absolute;
      top: 38px;
      right: 0;
      min-width: 175px;
      background: #ffffff;
      border: 1px solid #dadce0;
      border-radius: 8px;
      box-shadow: 0 6px 20px rgba(0,0,0,0.18);
      padding: 6px;
      display: none;
      flex-direction: column;
      gap: 2px;
      z-index: 10000;
    }
    .dash-menu.open {
      display: flex;
    }
    .dash-menu-item {
      border: none;
      background: transparent;
      text-align: left;
      padding: 8px 10px;
      border-radius: 5px;
      font-size: 13px;
      color: #202124;
      cursor: pointer;
      font-family: inherit;
    }
    .dash-menu-item:hover {
      background: #f1f3f4;
    }
    .dash-menu-item.danger {
      color: #c5221f;
    }
  `;

  const bar = document.createElement('div');
  bar.className = 'bar';
  bar.innerHTML = `
    <button type="button" class="icon-btn" data-role="sheets" title="Connect to a Google Sheet (QuillPilot)">
      <svg viewBox="0 0 24 24" fill="none" stroke="#1f1f1f" stroke-width="1.6">
        <rect x="4" y="3" width="16" height="18" rx="2" fill="#ffffff" stroke="#188038"/>
        <line x1="4" y1="9" x2="20" y2="9" stroke="#188038"/>
        <line x1="4" y1="14" x2="20" y2="14" stroke="#188038"/>
        <line x1="10" y1="9" x2="10" y2="21" stroke="#188038"/>
      </svg>
    </button>
    <button type="button" class="icon-btn" data-role="build-list" title="Build Email List from Search / Paste Emails (QuillPilot)">
      <svg viewBox="0 0 24 24" fill="none" stroke="#3c4043" stroke-width="1.6">
        <rect x="3" y="5" width="18" height="14" rx="2" fill="#ffffff"/>
        <path d="M3 7l9 6 9-6"/>
        <circle cx="17" cy="15" r="4.2" fill="#ffffff" stroke="#d93025"/>
        <text x="15.1" y="17.2" font-size="6.5" font-weight="700" fill="#d93025" stroke="none">@</text>
      </svg>
    </button>
    <div class="dash-wrap">
      <button type="button" class="icon-btn dash-split-main" data-role="reports" title="QuillPilot Dashboard &amp; Campaign Reports">
        <svg viewBox="0 0 24 24" fill="none">
          <rect x="3" y="4" width="18" height="16" rx="2" fill="#ffffff" stroke="#3c4043" stroke-width="1.6"/>
          <rect x="3" y="4" width="18" height="4" rx="1" fill="#4285f4"/>
          <rect x="6" y="13" width="3" height="5" fill="#1a73e8"/>
          <rect x="10.5" y="10" width="3" height="8" fill="#188038"/>
          <rect x="15" y="11.5" width="3" height="6.5" fill="#d93025"/>
        </svg>
      </button>
      <button type="button" class="dash-split-caret" data-role="dash-caret" title="Dashboard, Settings &amp; Log out">&#9662;</button>
      <div class="dash-menu" data-role="dash-menu">
        <button type="button" class="dash-menu-item" data-act="modal">Dashboard</button>
        <button type="button" class="dash-menu-item" data-act="web">Web Dashboard</button>
        <button type="button" class="dash-menu-item" data-act="settings">Settings</button>
        <button type="button" class="dash-menu-item danger" data-act="logout">Log out</button>
      </div>
    </div>
  `;

  const dashMenu = bar.querySelector<HTMLElement>('[data-role="dash-menu"]')!;
  const dashCaret = bar.querySelector<HTMLButtonElement>('[data-role="dash-caret"]')!;

  const openWebView = async (view?: string) => {
    const [auth, settingsRes] = await Promise.all([getAuthState(), getExtensionSettings()]);
    const token = auth.ok ? auth.data?.sessionToken ?? '' : '';
    const base =
      settingsRes.ok && settingsRes.data
        ? settingsRes.data.backendUrl.replace(':8000', ':5173')
        : 'http://localhost:5173';
    const path = view ? `/?view=${encodeURIComponent(view)}` : '/';
    const url = token ? `${base}${path}#token=${encodeURIComponent(token)}` : `${base}${path}`;
    window.open(url, '_blank', 'noopener');
  };

  bar.querySelector<HTMLButtonElement>('[data-role="sheets"]')!.addEventListener('click', () => {
    dashMenu.classList.remove('open');
    void openConnectListModal();
  });
  bar.querySelector<HTMLButtonElement>('[data-role="build-list"]')!.addEventListener('click', () => {
    dashMenu.classList.remove('open');
    void openBuildListModal();
  });
  bar.querySelector<HTMLButtonElement>('[data-role="reports"]')!.addEventListener('click', () => {
    dashMenu.classList.remove('open');
    void openReportsModal();
  });
  dashCaret.addEventListener('click', (e) => {
    e.stopPropagation();
    dashMenu.classList.toggle('open');
  });
  document.addEventListener('click', () => dashMenu.classList.remove('open'));

  dashMenu.querySelector<HTMLButtonElement>('[data-act="modal"]')!.addEventListener('click', () => {
    dashMenu.classList.remove('open');
    void openReportsModal();
  });
  dashMenu.querySelector<HTMLButtonElement>('[data-act="web"]')!.addEventListener('click', () => {
    dashMenu.classList.remove('open');
    void openWebView();
  });
  dashMenu.querySelector<HTMLButtonElement>('[data-act="settings"]')!.addEventListener('click', () => {
    dashMenu.classList.remove('open');
    void openReportsModal({ openSettings: true });
  });
  dashMenu.querySelector<HTMLButtonElement>('[data-act="logout"]')!.addEventListener('click', async () => {
    dashMenu.classList.remove('open');
    await logoutExtension();
    showGmailSnackbar(['Logged out from QuillPilot.'], { autoHideMs: 3500 });
  });

  shadow.append(style, bar);

  const searchForm = document.querySelector<HTMLElement>('header form[role="search"]');
  if (searchForm?.parentElement) {
    searchForm.parentElement.style.display = 'flex';
    searchForm.parentElement.style.alignItems = 'center';
    searchForm.insertAdjacentElement('afterend', host);
  } else {
    host.style.position = 'fixed';
    host.style.top = '12px';
    host.style.right = '220px';
    host.style.zIndex = '9998';
    document.body.appendChild(host);
  }

  void maybeShowInitialConnectPrompt();
}
