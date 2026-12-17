import {
  getAnalyticsOverview,
  getAuthState,
  getCampaignDetail,
  getCampaignReport,
  getContactListDetail,
  getExtensionSettings,
  importCsvContacts,
  importGoogleSheet,
  inspectGoogleSheet,
  listCampaigns,
  listContactLists,
  logoutExtension,
  performCampaignAction,
  startGoogleOAuth,
  syncMailbox,
} from '../shared/api';
import type { CampaignActionType, CampaignSummary, ContactListSummary } from '../shared/types';
import {
  buildAliasAddress,
  openComposeWithAttachment,
  type AttachedListPayload,
} from './gmail-ui';
import {
  attachSettingsDrawerHandlers,
  buildDrawerMarkup,
  GMAIL_SETTINGS_DRAWER_CSS,
} from './gmail-settings-drawer';

export type ListSelectedCallback = (payload: AttachedListPayload) => void;

const MODAL_ID = 'quillpilot-global-modal-host';

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function createModalContainer(
  title: string | null,
  options: { width?: string } = {}
): {
  host: HTMLElement;
  body: HTMLElement;
  close: () => void;
} {
  document.getElementById(MODAL_ID)?.remove();

  const host = document.createElement('div');
  host.id = MODAL_ID;
  host.style.position = 'fixed';
  host.style.inset = '0';
  host.style.zIndex = '999999';

  const shadow = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = `
    .backdrop {
      position: fixed;
      inset: 0;
      background: rgba(32, 33, 36, 0.48);
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: 'Google Sans', Roboto, Arial, sans-serif;
    }
    .dialog {
      width: ${options.width ?? '540px'};
      max-width: 94vw;
      max-height: 88vh;
      background: #ffffff;
      border-radius: 10px;
      box-shadow: 0 12px 40px rgba(0, 0, 0, 0.28);
      display: flex;
      flex-direction: column;
      overflow: hidden;
      color: #202124;
      position: relative;
    }
    .header {
      padding: 14px 20px;
      border-bottom: 1px solid #e8eaed;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 16px;
      font-weight: 600;
    }
    .close-btn {
      border: none;
      background: transparent;
      font-size: 22px;
      line-height: 1;
      color: #5f6368;
      cursor: pointer;
    }
    .close-btn.floating {
      position: absolute;
      top: 10px;
      right: 14px;
    }
    .body {
      padding: 20px;
      overflow-y: auto;
      font-size: 13px;
    }
    .center-card {
      text-align: center;
      padding: 14px 10px;
    }
    .qp-brand {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 16px;
    }
    .qp-logo {
      width: 44px;
      height: 44px;
      border-radius: 10px;
      background: #d93025;
      color: #ffffff;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 22px;
      box-shadow: 0 3px 10px rgba(217, 48, 37, 0.35);
    }
    .qp-word {
      font-size: 28px;
      font-weight: 700;
      color: #c5221f;
      letter-spacing: -0.4px;
    }
    .google-btn {
      display: inline-flex;
      align-items: center;
      gap: 12px;
      border: none;
      border-radius: 4px;
      background: #4285f4;
      color: #ffffff;
      padding: 3px 16px 3px 3px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      box-shadow: 0 2px 6px rgba(66, 133, 244, 0.35);
    }
    .google-btn:hover { background: #3367d6; }
    .google-btn .g-badge {
      width: 34px;
      height: 34px;
      border-radius: 3px;
      background: #ffffff;
      color: #4285f4;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 17px;
    }
    .sheet-title {
      text-align: center;
      font-size: 20px;
      font-weight: 500;
      margin: 4px 0 18px;
    }
    .picker-row {
      display: flex;
      align-items: center;
      gap: 8px;
      border: 1px solid #dadce0;
      border-radius: 6px;
      padding: 6px 10px;
      margin-bottom: 10px;
      background: #ffffff;
    }
    .picker-row input,
    .picker-row select {
      flex: 1;
      border: none;
      outline: none;
      font-size: 13px;
      background: transparent;
      color: #202124;
    }
    .pill-date {
      background: #e8def8;
      color: #4a148c;
      font-size: 11px;
      font-weight: 600;
      padding: 3px 8px;
      border-radius: 4px;
      white-space: nowrap;
    }
    .pill-rows {
      background: #ceead6;
      color: #0d652d;
      font-size: 11px;
      font-weight: 600;
      padding: 3px 8px;
      border-radius: 4px;
      white-space: nowrap;
    }
    .optional-toggle {
      display: flex;
      justify-content: flex-end;
      margin: 8px 0 14px;
      font-size: 13px;
      font-weight: 600;
      color: #202124;
    }
    .optional-toggle button {
      border: none;
      background: transparent;
      font-weight: 600;
      font-size: 13px;
      cursor: pointer;
      color: #202124;
    }
    .optional-panel {
      border: 1px solid #e8eaed;
      border-radius: 8px;
      background: #fafafa;
      padding: 12px;
      margin-bottom: 14px;
    }
    .optional-panel.hidden { display: none; }
    .connect-cta-wrap {
      text-align: center;
      margin: 14px 0 8px;
    }
    .connect-cta {
      border: none;
      border-radius: 6px;
      background: #c5221f;
      color: #ffffff;
      font-size: 14px;
      font-weight: 700;
      letter-spacing: 0.4px;
      padding: 12px 24px;
      cursor: pointer;
      box-shadow: 0 2px 8px rgba(197, 34, 31, 0.35);
    }
    .connect-cta:hover { background: #b31412; }
    .connect-cta:disabled { background: #e67c73; cursor: not-allowed; }
    .section {
      margin-bottom: 14px;
      padding: 12px;
      border: 1px solid #e8eaed;
      border-radius: 8px;
      background: #fafafa;
    }
    .section-title {
      font-weight: 600;
      margin-bottom: 8px;
      font-size: 13px;
    }
    .input {
      width: 100%;
      padding: 7px 10px;
      margin-bottom: 8px;
      border: 1px solid #dadce0;
      border-radius: 6px;
      font-size: 13px;
      box-sizing: border-box;
      font-family: inherit;
    }
    .row {
      display: flex;
      gap: 8px;
      align-items: center;
      flex-wrap: wrap;
    }
    .btn {
      padding: 6px 12px;
      border-radius: 5px;
      border: 1px solid #dadce0;
      background: #ffffff;
      color: #3c4043;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
    }
    .btn:hover { background: #f8f9fa; }
    .btn.primary { border: none; background: #c5221f; color: #ffffff; }
    .btn.blue { border: none; background: #1a73e8; color: #ffffff; }
    .btn.green { border: none; background: #188038; color: #ffffff; }
    .list-item {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 8px 10px;
      border: 1px solid #e0e0e0;
      border-radius: 6px;
      background: #ffffff;
      margin-bottom: 6px;
    }
    .dash-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 12px 48px 12px 20px;
      border-bottom: 1px solid #e8eaed;
      background: #ffffff;
    }
    .dash-hdr-icon {
      width: 34px;
      height: 34px;
      border-radius: 6px;
      border: 1px solid #dadce0;
      background: #ffffff;
      color: #5f6368;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
    }
    .dash-hdr-icon:hover {
      background: #f1f3f4;
      color: #202124;
    }
    ${GMAIL_SETTINGS_DRAWER_CSS}
    .dash-tabs {
      display: flex;
      gap: 20px;
      border-bottom: 1px solid #e8eaed;
      margin-bottom: 12px;
    }
    .dash-tab {
      border: none;
      background: transparent;
      padding: 8px 4px;
      font-size: 13px;
      font-weight: 600;
      color: #5f6368;
      cursor: pointer;
      border-bottom: 2px solid transparent;
    }
    .dash-tab.active {
      color: #1a73e8;
      border-bottom-color: #1a73e8;
    }
    .dash-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 12px;
    }
    .dash-table th {
      text-align: left;
      padding: 8px 6px;
      border-bottom: 1px solid #dadce0;
      color: #0b2239;
      font-weight: 600;
      white-space: nowrap;
    }
    .dash-table td {
      padding: 8px 6px;
      border-bottom: 1px solid #f1f3f4;
      vertical-align: middle;
    }
    .dash-act {
      border: none;
      background: #1a73e8;
      color: #ffffff;
      border-radius: 4px;
      padding: 4px 7px;
      font-size: 11px;
      cursor: pointer;
    }
    .dash-act.warn { background: #c5221f; }
    .status { font-size: 12px; margin-top: 8px; }
    .status.ok { color: #137333; font-weight: 500; }
    .status.err { color: #c5221f; font-weight: 500; }
  `;

  const backdrop = document.createElement('div');
  backdrop.className = 'backdrop';

  const dialog = document.createElement('div');
  dialog.className = 'dialog';

  const close = () => host.remove();

  if (title !== null) {
    const hdr = document.createElement('div');
    hdr.className = 'header';
    const titleSpan = document.createElement('span');
    titleSpan.textContent = title;
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'close-btn';
    closeBtn.textContent = '×';
    closeBtn.addEventListener('click', close);
    hdr.append(titleSpan, closeBtn);
    dialog.appendChild(hdr);
  } else {
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'close-btn floating';
    closeBtn.textContent = '×';
    closeBtn.addEventListener('click', close);
    dialog.appendChild(closeBtn);
  }

  const body = document.createElement('div');
  body.className = 'body';
  dialog.appendChild(body);
  backdrop.appendChild(dialog);

  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) close();
  });

  shadow.append(style, backdrop);
  document.body.appendChild(host);
  return { host, body, close };
}

/**
 * Centered QuillPilot Google OAuth modal.
 */
export async function openConnectGoogleModal(
  options: { onConnected?: () => void; onDismiss?: () => void } = {}
): Promise<void> {
  const { body, close } = createModalContainer(null, { width: '480px' });

  const renderPrompt = () => {
    body.innerHTML = `
      <div class="center-card">
        <div class="qp-brand">
          <span class="qp-logo">Q</span>
          <span class="qp-word">QuillPilot</span>
        </div>
        <div style="font-size:18px;font-weight:500;margin-bottom:20px;line-height:1.4;">
          You must connect your Google account<br/>for this to work.
        </div>
        <button type="button" class="google-btn" data-role="google-signin">
          <span class="g-badge">G</span>
          <span>Sign up with Google</span>
        </button>
        <div style="margin-top:14px;">
          <button type="button" class="btn" data-role="not-now" style="border:none;color:#5f6368;">Maybe later</button>
        </div>
        <div class="status" data-role="status"></div>
      </div>
    `;

    const signBtn = body.querySelector<HTMLButtonElement>('[data-role="google-signin"]')!;
    const laterBtn = body.querySelector<HTMLButtonElement>('[data-role="not-now"]')!;
    const statusEl = body.querySelector<HTMLElement>('[data-role="status"]')!;

    laterBtn.addEventListener('click', () => {
      options.onDismiss?.();
      close();
    });

    signBtn.addEventListener('click', async () => {
      signBtn.disabled = true;
      statusEl.textContent = 'Finish choosing your Google account & clicking Allow in the popup tab...';
      statusEl.className = 'status';
      const res = await startGoogleOAuth(true);
      signBtn.disabled = false;
      if (res.ok) {
        body.innerHTML = `
          <div class="center-card">
            <div class="qp-brand">
              <span class="qp-logo">Q</span>
              <span class="qp-word">QuillPilot</span>
            </div>
            <div style="font-size:19px;font-weight:600;color:#137333;margin-bottom:10px;">
              You're all set!
            </div>
            <p style="color:#5f6368;margin:0 0 18px;">
              Your Gmail, Google Sheets, and Drafts permissions are connected. Click the Sheets icon near Search or open Compose to launch your campaign.
            </p>
            <button type="button" class="connect-cta" data-role="done">GET STARTED</button>
          </div>
        `;
        body.querySelector<HTMLButtonElement>('[data-role="done"]')!.addEventListener('click', () => {
          close();
          options.onConnected?.();
        });
      } else {
        statusEl.textContent = res.error ?? 'Connection failed';
        statusEl.className = 'status err';
      }
    });
  };

  renderPrompt();
}

async function ensureConnected(reopenFn: () => void): Promise<boolean> {
  const auth = await getAuthState();
  const connected = auth.ok && (auth.data?.googleAccounts ?? []).some((a) => a.is_connected);
  if (connected) return true;

  await openConnectGoogleModal({ onConnected: reopenFn });
  return false;
}

async function resolveListAttachment(list: ContactListSummary): Promise<AttachedListPayload> {
  const detail = await getContactListDetail(list.id);
  const fields =
    detail.ok && detail.data && Array.isArray(detail.data.available_fields) && detail.data.available_fields.length > 0
      ? detail.data.available_fields
      : ['email', 'first_name', 'last_name', 'company'];
  const recipientEmails =
    detail.ok && detail.data && Array.isArray(detail.data.contacts)
      ? detail.data.contacts.map((c) => c.email)
      : [];
  return {
    list,
    fields,
    recipientEmails,
    aliasAddress: buildAliasAddress(list),
  };
}

/**
 * Quickstart Step 2 modal (`Choose a Google Sheet below.` + `CONNECT TO SPREADSHEET`).
 * Automatically opens Gmail Compose and sets the TO field alias + collapses blue Send.
 */
export async function openConnectListModal(onSelected?: ListSelectedCallback): Promise<void> {
  const ready = await ensureConnected(() => void openConnectListModal(onSelected));
  if (!ready) return;

  const { body, close } = createModalContainer(null, { width: '530px' });

  body.innerHTML = `
    <div class="sheet-title">Choose a Google Sheet below.</div>

    <div class="picker-row">
      <input type="text" placeholder="Paste Google Sheet URL or Spreadsheet ID..." data-role="sheet-url" />
      <button type="button" class="btn" data-role="load-tabs" style="padding:4px 8px;">Load Tabs</button>
      <span class="pill-date" data-role="date-pill">${new Date().toLocaleDateString()}</span>
    </div>

    <div class="picker-row">
      <select data-role="sheet-tab">
        <option value="">Sheet1 (optional tab or auto-detect)</option>
      </select>
      <span class="pill-rows" data-role="rows-pill">Google Sheet</span>
    </div>

    <div class="optional-toggle">
      <button type="button" data-role="toggle-opt">Optional Settings &amp; Saved Lists ▾</button>
    </div>

    <div class="optional-panel hidden" data-role="optional-panel">
      <div class="section-title">Or Import CSV File</div>
      <div class="row" style="margin-bottom:10px;">
        <input class="input" style="flex:1;margin:0;" type="text" placeholder="Optional list name" data-role="csv-name" />
        <input type="file" accept=".csv,text/csv" data-role="csv-file" />
      </div>
      <div class="section-title">Or Connect an Already-Imported List</div>
      <div data-role="existing-lists">Loading saved lists...</div>
    </div>

    <div class="connect-cta-wrap">
      <button type="button" class="connect-cta" data-role="connect-sheet">CONNECT TO SPREADSHEET</button>
    </div>
    <div class="status" data-role="status" style="text-align:center;"></div>
  `;

  const sheetUrlEl = body.querySelector<HTMLInputElement>('[data-role="sheet-url"]')!;
  const sheetTabEl = body.querySelector<HTMLSelectElement>('[data-role="sheet-tab"]')!;
  const loadTabsBtn = body.querySelector<HTMLButtonElement>('[data-role="load-tabs"]')!;
  const rowsPillEl = body.querySelector<HTMLElement>('[data-role="rows-pill"]')!;
  const toggleOptBtn = body.querySelector<HTMLButtonElement>('[data-role="toggle-opt"]')!;
  const optionalPanel = body.querySelector<HTMLElement>('[data-role="optional-panel"]')!;
  const connectSheetBtn = body.querySelector<HTMLButtonElement>('[data-role="connect-sheet"]')!;
  const csvNameEl = body.querySelector<HTMLInputElement>('[data-role="csv-name"]')!;
  const csvFileEl = body.querySelector<HTMLInputElement>('[data-role="csv-file"]')!;
  const existingListsEl = body.querySelector<HTMLElement>('[data-role="existing-lists"]')!;
  const statusEl = body.querySelector<HTMLElement>('[data-role="status"]')!;

  const setStatus = (msg: string, ok = true) => {
    statusEl.textContent = msg;
    statusEl.className = ok ? 'status ok' : 'status err';
  };

  const attachAndClose = async (list: ContactListSummary) => {
    setStatus('Loading recipient fields and opening Gmail Compose...');
    const payload = await resolveListAttachment(list);
    close();
    if (onSelected) {
      onSelected(payload);
    } else {
      openComposeWithAttachment(payload);
    }
  };

  toggleOptBtn.addEventListener('click', () => {
    const isHidden = optionalPanel.classList.toggle('hidden');
    toggleOptBtn.textContent = isHidden
      ? 'Optional Settings & Saved Lists ▾'
      : 'Optional Settings & Saved Lists ▴';
  });

  const renderExistingLists = async () => {
    const res = await listContactLists();
    if (!res.ok || !res.data) {
      existingListsEl.textContent = res.error ?? 'Failed to load lists.';
      return;
    }
    if (res.data.length === 0) {
      existingListsEl.textContent = 'No lists imported yet.';
      return;
    }
    existingListsEl.innerHTML = '';
    for (const list of res.data) {
      const row = document.createElement('div');
      row.className = 'list-item';

      const info = document.createElement('div');
      const strong = document.createElement('strong');
      strong.textContent = list.name;
      const meta = document.createElement('div');
      meta.style.fontSize = '11px';
      meta.style.color = '#5f6368';
      meta.textContent = `${list.contact_count} recipients • ${list.source_type}`;
      info.append(strong, meta);

      const useBtn = document.createElement('button');
      useBtn.type = 'button';
      useBtn.className = 'btn blue';
      useBtn.textContent = 'Connect';
      useBtn.addEventListener('click', () => void attachAndClose(list));

      row.append(info, useBtn);
      existingListsEl.appendChild(row);
    }
  };

  loadTabsBtn.addEventListener('click', async () => {
    const url = sheetUrlEl.value.trim();
    if (!url) {
      setStatus('Paste a Google Sheet URL or ID first.', false);
      return;
    }
    setStatus('Loading spreadsheet tabs...');
    const res = await inspectGoogleSheet(url, sheetTabEl.value || undefined);
    if (!res.ok || !res.data) {
      setStatus(res.error ?? 'Failed to inspect sheet', false);
      return;
    }
    sheetTabEl.innerHTML = '';
    for (const tab of res.data.sheets) {
      const opt = document.createElement('option');
      opt.value = tab.title;
      opt.textContent = tab.title;
      sheetTabEl.appendChild(opt);
    }
    sheetTabEl.value = res.data.selected_sheet;
    rowsPillEl.textContent = `${res.data.headers.length} columns`;
    setStatus(`Loaded "${res.data.title}" — ${res.data.headers.join(', ')}`);
  });

  connectSheetBtn.addEventListener('click', async () => {
    const url = sheetUrlEl.value.trim();
    if (!url) {
      optionalPanel.classList.remove('hidden');
      toggleOptBtn.textContent = 'Optional Settings & Saved Lists ▴';
      setStatus('Paste a Google Sheet URL above, or choose a CSV / saved list below.', false);
      return;
    }
    connectSheetBtn.disabled = true;
    setStatus('Connecting Google Sheet & importing recipients...');
    try {
      const res = await importGoogleSheet(url, sheetTabEl.value || undefined);
      if (!res.ok || !res.data) {
        setStatus(res.error ?? 'Google Sheet import failed. Check that backend (port 8000) is running.', false);
        return;
      }
      await attachAndClose(res.data.contact_list);
    } catch (err) {
      setStatus(err instanceof Error ? err.message : 'Unexpected error connecting sheet.', false);
    } finally {
      connectSheetBtn.disabled = false;
    }
  });

  csvFileEl.addEventListener('change', async () => {
    const file = csvFileEl.files?.[0];
    if (!file) return;
    setStatus('Importing CSV...');
    const text = await file.text();
    const res = await importCsvContacts(file.name, text, csvNameEl.value.trim() || undefined);
    if (!res.ok || !res.data) {
      setStatus(res.error ?? 'CSV import failed', false);
      return;
    }
    await attachAndClose(res.data.contact_list);
  });

  await renderExistingLists();
}

/**
 * Top-bar `@` Envelope modal: Build Email List from visible Gmail emails or quick paste.
 */
export async function openBuildListModal(onSelected?: ListSelectedCallback): Promise<void> {
  const ready = await ensureConnected(() => void openBuildListModal(onSelected));
  if (!ready) return;

  const { body, close } = createModalContainer('Build Email List (Search / Paste Emails)', {
    width: '540px',
  });

  // Extract visible emails from Gmail inbox/search DOM for instant QuillPilot search-to-list flow.
  const emailRegex = /[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/g;
  const foundSet = new Set<string>();
  document.querySelectorAll<HTMLElement>('[email], [data-hovercard-id*="@"]').forEach((el) => {
    const candidate = (el.getAttribute('email') || el.getAttribute('data-hovercard-id') || '').trim();
    if (candidate && !candidate.endsWith('@quillpilot.local')) foundSet.add(candidate.toLowerCase());
  });
  const bodyMatches = document.body.innerText.slice(0, 30000).match(emailRegex) ?? [];
  for (const m of bodyMatches) {
    const lower = m.toLowerCase();
    if (!lower.endsWith('@quillpilot.local') && foundSet.size < 100) foundSet.add(lower);
  }
  const initialEmails = Array.from(foundSet);

  body.innerHTML = `
    <div class="section">
      <div class="section-title">Emails Extracted from Current Gmail View (${initialEmails.length}) or Paste Your Own</div>
      <input class="input" type="text" value="Gmail Extracted List (${new Date().toLocaleDateString()})" data-role="list-name" />
      <textarea class="input" rows="7" placeholder="One email per line or comma-separated..." data-role="emails-box">${escapeHtml(initialEmails.join('\n'))}</textarea>
      <div class="row" style="justify-content:space-between;">
        <span style="font-size:11px;color:#5f6368;">Creates a list and opens Gmail Compose with TO alias.</span>
        <button type="button" class="connect-cta" style="padding:9px 16px;font-size:12px;" data-role="build-btn">BUILD LIST &amp; COMPOSE</button>
      </div>
    </div>
    <div class="status" data-role="status"></div>
  `;

  const listNameEl = body.querySelector<HTMLInputElement>('[data-role="list-name"]')!;
  const emailsBoxEl = body.querySelector<HTMLTextAreaElement>('[data-role="emails-box"]')!;
  const buildBtn = body.querySelector<HTMLButtonElement>('[data-role="build-btn"]')!;
  const statusEl = body.querySelector<HTMLElement>('[data-role="status"]')!;

  buildBtn.addEventListener('click', async () => {
    const parsed = Array.from(
      new Set(
        (emailsBoxEl.value.match(emailRegex) ?? []).map((e) => e.trim().toLowerCase())
      )
    );
    if (parsed.length === 0) {
      statusEl.textContent = 'No valid email addresses found.';
      statusEl.className = 'status err';
      return;
    }

    buildBtn.disabled = true;
    statusEl.textContent = `Creating list with ${parsed.length} emails...`;
    statusEl.className = 'status';

    const csvText = ['email', ...parsed].join('\n');
    const res = await importCsvContacts(
      'gmail-search-list.csv',
      csvText,
      listNameEl.value.trim() || undefined
    );
    buildBtn.disabled = false;

    if (!res.ok || !res.data) {
      statusEl.textContent = res.error ?? 'Failed to build list';
      statusEl.className = 'status err';
      return;
    }

    const payload = await resolveListAttachment(res.data.contact_list);
    close();
    if (onSelected) {
      onSelected(payload);
    } else {
      openComposeWithAttachment(payload);
    }
  });
}

/**
 * Dashboard & Campaign Reports Modal matching QuillPilot Dashboard.
 */
export async function openReportsModal(
  options: { openSettings?: boolean } = {}
): Promise<void> {
  const ready = await ensureConnected(() => void openReportsModal(options));
  if (!ready) return;

  const { body, close } = createModalContainer(null, { width: '1040px' });
  const auth = await getAuthState();
  const userEmail = auth.ok ? auth.data?.user?.email ?? '' : '';
  const sessionToken = auth.ok ? auth.data?.sessionToken ?? '' : '';
  const settingsRes = await getExtensionSettings();
  const dashBaseUrl =
    settingsRes.ok && settingsRes.data
      ? settingsRes.data.backendUrl.replace(':8000', ':5173')
      : 'http://localhost:5173';
  const buildDashUrl = () =>
    sessionToken
      ? `${dashBaseUrl}/#token=${encodeURIComponent(sessionToken)}`
      : `${dashBaseUrl}/`;

  body.style.padding = '0';
  body.innerHTML = `
    ${buildDrawerMarkup()}

    <div class="dash-top">
      <div class="qp-brand" style="margin:0;">
        <span class="qp-logo" style="width:32px;height:32px;font-size:16px;border-radius:7px;">Q</span>
        <span class="qp-word" style="font-size:20px;">QuillPilot</span>
      </div>
      <div class="row" style="gap:8px;">
        <span style="color:#5f6368;font-size:13px;">${escapeHtml(userEmail)}</span>
        <button type="button" class="btn" data-role="sync">Sync Replies &amp; Bounces</button>
        <button type="button" class="btn" data-role="refresh">Refresh</button>
        <button type="button" class="btn blue" data-role="open-web">Dashboard</button>
        <button type="button" class="dash-hdr-icon" data-role="open-settings" title="Settings">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor"><path d="M19.14 12.94c.04-.31.06-.63.06-.94s-.02-.63-.06-.94l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.6-.22l-2.39.96a7.04 7.04 0 0 0-1.63-.94l-.36-2.54a.48.48 0 0 0-.48-.41h-3.84a.48.48 0 0 0-.48.41l-.36 2.54c-.58.23-1.13.54-1.63.94l-2.39-.96a.5.5 0 0 0-.6.22L2.71 8.84a.5.5 0 0 0 .12.64l2.03 1.58c-.04.31-.06.63-.06.94s.02.63.06.94L2.83 14.52a.5.5 0 0 0-.12.64l1.92 3.32a.5.5 0 0 0 .6.22l2.39-.96c.5.4 1.05.71 1.63.94l.36 2.54a.48.48 0 0 0 .48.41h3.84a.48.48 0 0 0 .48-.41l.36-2.54c.58-.23 1.13-.54 1.63-.94l2.39.96a.5.5 0 0 0 .6-.22l1.92-3.32a.5.5 0 0 0-.12-.64l-2.03-1.58zM12 15.6A3.6 3.6 0 1 1 12 8.4a3.6 3.6 0 0 1 0 7.2z"/></svg>
        </button>
        <button type="button" class="dash-hdr-icon" data-role="logout" title="Log out">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/></svg>
        </button>
      </div>
    </div>

    <div style="padding:16px 20px;">
      <div data-role="tracking-tip" style="display:none;margin-bottom:10px;padding:8px 12px;border-radius:6px;background:#fef7e0;border:1px solid #fbbc04;color:#5f4300;font-size:12px;"></div>
      <div class="row" style="justify-content:space-between;margin-bottom:10px;">
        <div class="dash-tabs" style="margin:0;border:none;">
          <button type="button" class="dash-tab active" data-tab="all">All Campaigns</button>
          <button type="button" class="dash-tab" data-tab="current">Current</button>
          <button type="button" class="dash-tab" data-tab="previous">Previous</button>
        </div>
        <input class="input" style="width:240px;margin:0;" type="search" placeholder="Search Campaigns..." data-role="search" />
      </div>

      <div data-role="summary-line" style="font-size:12px;color:#5f6368;margin-bottom:10px;"></div>
      <div style="overflow-x:auto;">
        <table class="dash-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Campaign</th>
              <th>Recipients</th>
              <th>Sent</th>
              <th>Opens</th>
              <th>Clicks</th>
              <th>Replies</th>
              <th>Bounces</th>
              <th>Unsubs</th>
              <th>Mode</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody data-role="tbody">
            <tr><td colspan="12">Loading campaigns...</td></tr>
          </tbody>
        </table>
      </div>
      <div data-role="drilldown" style="display:none;margin-top:14px;padding:12px;border:1px solid #dadce0;border-radius:8px;background:#f8f9fa;"></div>
      <div class="status" data-role="status"></div>
    </div>
  `;

  const tbodyEl = body.querySelector<HTMLElement>('[data-role="tbody"]')!;
  const trackingTipEl = body.querySelector<HTMLElement>('[data-role="tracking-tip"]')!;
  const summaryLineEl = body.querySelector<HTMLElement>('[data-role="summary-line"]')!;
  const drilldownEl = body.querySelector<HTMLElement>('[data-role="drilldown"]')!;
  const searchEl = body.querySelector<HTMLInputElement>('[data-role="search"]')!;
  const syncBtn = body.querySelector<HTMLButtonElement>('[data-role="sync"]')!;
  const refreshBtn = body.querySelector<HTMLButtonElement>('[data-role="refresh"]')!;
  const openWebBtn = body.querySelector<HTMLButtonElement>('[data-role="open-web"]')!;
  const openSettingsBtn = body.querySelector<HTMLButtonElement>('[data-role="open-settings"]')!;
  const logoutBtn = body.querySelector<HTMLButtonElement>('[data-role="logout"]')!;
  const statusEl = body.querySelector<HTMLElement>('[data-role="status"]')!;
  const tabBtns = Array.from(body.querySelectorAll<HTMLButtonElement>('.dash-tab'));

  let activeTab: 'current' | 'previous' | 'all' = 'all';
  let allCampaigns: CampaignSummary[] = [];

  const doLogout = async () => {
    await logoutExtension();
    close();
    void openConnectGoogleModal();
  };

  openWebBtn.addEventListener('click', () => {
    window.open(buildDashUrl(), '_blank', 'noopener');
  });
  logoutBtn.addEventListener('click', () => void doLogout());

  const formatMetric = (count: number, total: number) => {
    const pct = total > 0 ? Math.round((count / total) * 100) : 0;
    return `${count} (${pct}%)`;
  };

  const openCampaignDrilldown = async (camp: CampaignSummary) => {
    drilldownEl.style.display = 'block';
    drilldownEl.textContent = `Loading report & recipients for "${camp.name}"...`;

    const [repRes, detRes] = await Promise.all([
      getCampaignReport(camp.id),
      getCampaignDetail(camp.id),
    ]);

    if (!repRes.ok || !repRes.data || !detRes.ok || !detRes.data) {
      drilldownEl.textContent = repRes.error ?? detRes.error ?? 'Failed to load campaign details.';
      return;
    }

    const rep = repRes.data;
    const recipients = detRes.data.recipients;
    const events = rep.recent_events ?? [];

    drilldownEl.innerHTML = '';
    const hdr = document.createElement('div');
    hdr.className = 'row';
    hdr.style.justifyContent = 'space-between';
    hdr.style.marginBottom = '8px';

    const hTitle = document.createElement('strong');
    hTitle.textContent = `${rep.campaign_name} — Opens: ${rep.estimated_unique_opens} (${rep.estimated_total_opens} total) • Clicks: ${rep.estimated_unique_clicks} (${rep.estimated_total_clicks} total) • Replies: ${rep.replies} • Bounces: ${rep.bounces} • Unsubs: ${rep.unsubscribes}`;
    const closeDrill = document.createElement('button');
    closeDrill.type = 'button';
    closeDrill.className = 'btn';
    closeDrill.textContent = 'Hide Details';
    closeDrill.addEventListener('click', () => {
      drilldownEl.style.display = 'none';
    });
    hdr.append(hTitle, closeDrill);
    drilldownEl.appendChild(hdr);

    const recTable = document.createElement('table');
    recTable.className = 'dash-table';
    recTable.style.background = '#ffffff';
    recTable.innerHTML = `
      <thead>
        <tr>
          <th>Recipient</th>
          <th>Status</th>
          <th>Opens</th>
          <th>Clicks</th>
          <th>Replied</th>
          <th>Bounced</th>
          <th>Unsubscribed</th>
        </tr>
      </thead>
      <tbody></tbody>
    `;
    const recBody = recTable.querySelector('tbody')!;
    for (const r of recipients) {
      const tr = document.createElement('tr');
      const tdEmail = document.createElement('td');
      tdEmail.textContent = r.email;
      const tdStatus = document.createElement('td');
      tdStatus.textContent = r.status;
      if (r.last_error) {
        const errDiv = document.createElement('div');
        errDiv.style.fontSize = '10px';
        errDiv.style.color = '#c5221f';
        errDiv.textContent = r.last_error;
        tdStatus.appendChild(errDiv);
      }
      tr.append(tdEmail, tdStatus);
      const restCells = [
        String(r.open_count),
        String(r.click_count),
        r.replied_at ? '1' : '0',
        r.bounced_at ? '1' : '0',
        r.unsubscribed_at ? '1' : '0',
      ];
      for (const textVal of restCells) {
        const td = document.createElement('td');
        td.textContent = textVal;
        tr.appendChild(td);
      }
      recBody.appendChild(tr);
    }
    drilldownEl.appendChild(recTable);

    if (events.length > 0) {
      const evHdr = document.createElement('div');
      evHdr.style.margin = '10px 0 4px';
      evHdr.style.fontWeight = '600';
      evHdr.textContent = `Recent Tracking Events (${events.length})`;
      drilldownEl.appendChild(evHdr);
      for (const ev of events.slice(0, 10)) {
        const line = document.createElement('div');
        line.style.fontSize = '11px';
        line.style.color = '#3c4043';
        const extraUrl =
          typeof ev.event_metadata?.url === 'string' ? ` → ${ev.event_metadata.url}` : '';
        line.textContent = `${ev.event_type.toUpperCase()} — ${ev.email}${extraUrl} (${new Date(ev.occurred_at).toLocaleString()})`;
        drilldownEl.appendChild(line);
      }
    }
  };

  const renderTable = () => {
    const query = searchEl.value.trim().toLowerCase();
    const filtered = allCampaigns.filter((c) => {
      if (activeTab === 'current' && !['running', 'paused', 'scheduled', 'draft'].includes(c.status)) {
        return false;
      }
      if (activeTab === 'previous' && !['completed', 'cancelled', 'failed'].includes(c.status)) {
        return false;
      }
      if (query && !c.name.toLowerCase().includes(query) && !c.id.toLowerCase().includes(query)) {
        return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      tbodyEl.innerHTML = '<tr><td colspan="12" style="color:#5f6368;">No campaigns match this filter.</td></tr>';
      return;
    }

    tbodyEl.innerHTML = '';
    for (const camp of filtered) {
      const tr = document.createElement('tr');
      const sentBase = Math.max(camp.stats.sent, camp.stats.total_recipients);
      const shortId = camp.id.slice(0, 8);
      const tdId = document.createElement('td');
      tdId.textContent = shortId;

      const tdName = document.createElement('td');
      const nameLink = document.createElement('button');
      nameLink.type = 'button';
      nameLink.style.border = 'none';
      nameLink.style.background = 'transparent';
      nameLink.style.padding = '0';
      nameLink.style.color = '#1a73e8';
      nameLink.style.fontWeight = '600';
      nameLink.style.cursor = 'pointer';
      nameLink.style.textAlign = 'left';
      nameLink.textContent = camp.name;
      nameLink.addEventListener('click', () => void openCampaignDrilldown(camp));
      tdName.appendChild(nameLink);

      const tdRec = document.createElement('td');
      tdRec.textContent = String(camp.stats.total_recipients);

      const tdSent = document.createElement('td');
      tdSent.textContent = String(camp.stats.sent);

      const tdOpens = document.createElement('td');
      tdOpens.textContent = formatMetric(camp.stats.unique_opens ?? 0, sentBase);

      const tdClicks = document.createElement('td');
      tdClicks.textContent = formatMetric(camp.stats.unique_clicks ?? 0, sentBase);

      const tdReplies = document.createElement('td');
      tdReplies.textContent = formatMetric(camp.stats.replies ?? 0, sentBase);

      const tdBounces = document.createElement('td');
      tdBounces.textContent = String(camp.stats.bounces ?? 0);

      const tdUnsubs = document.createElement('td');
      tdUnsubs.textContent = String(camp.stats.unsubscribes ?? 0);

      const tdMode = document.createElement('td');
      tdMode.textContent = camp.action_mode === 'drafts' ? 'Drafts' : camp.provider_type.toUpperCase();

      const tdStatus = document.createElement('td');
      tdStatus.textContent = camp.status.toUpperCase();

      const tdAct = document.createElement('td');
      const rowActions = document.createElement('div');
      rowActions.className = 'row';

      const viewBtn = document.createElement('button');
      viewBtn.type = 'button';
      viewBtn.className = 'dash-act';
      viewBtn.textContent = 'View';
      viewBtn.addEventListener('click', () => void openCampaignDrilldown(camp));
      rowActions.appendChild(viewBtn);

      const addBtn = (label: string, action: CampaignActionType, warn = false) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = warn ? 'dash-act warn' : 'dash-act';
        b.textContent = label;
        b.addEventListener('click', async () => {
          const actRes = await performCampaignAction(camp.id, action);
          statusEl.textContent = actRes.ok ? (actRes.data?.message ?? 'Updated') : (actRes.error ?? 'Failed');
          statusEl.className = actRes.ok ? 'status ok' : 'status err';
          await loadReports();
        });
        rowActions.appendChild(b);
      };

      if (camp.status === 'draft' || camp.status === 'scheduled') addBtn('Start', 'start');
      if (camp.status === 'running') addBtn('Pause', 'pause');
      if (camp.status === 'paused') addBtn('Resume', 'resume');
      if (['running', 'paused', 'scheduled'].includes(camp.status)) addBtn('Cancel', 'cancel', true);
      if (camp.stats.failed > 0 && camp.status !== 'cancelled') addBtn('Retry', 'retry-failed');

      tdAct.appendChild(rowActions);
      tr.append(
        tdId,
        tdName,
        tdRec,
        tdSent,
        tdOpens,
        tdClicks,
        tdReplies,
        tdBounces,
        tdUnsubs,
        tdMode,
        tdStatus,
        tdAct
      );
      tbodyEl.appendChild(tr);
    }
  };

  const loadReports = async () => {
    const [ovRes, campRes] = await Promise.all([getAnalyticsOverview(), listCampaigns()]);

    if (ovRes.ok && ovRes.data) {
      const ov = ovRes.data;
      summaryLineEl.textContent =
        `Overview — Sent: ${ov.total_sent} • Opens: ${ov.estimated_opens} • Clicks: ${ov.estimated_clicks} • Replies: ${ov.total_replies} • Bounces: ${ov.total_bounces} • Unsubs: ${ov.total_unsubscribes}`;
      if (ov.is_local_tracking_url) {
        trackingTipEl.style.display = 'block';
        trackingTipEl.textContent =
          `Local tracking URL detected (${ov.public_base_url ?? 'http://localhost:8000'}). Gmail's image proxy cannot reach localhost to fire Open pixels — set a public HTTPS URL (ngrok / Cloudflare Tunnel) as PUBLIC_BASE_URL in .env for live Open tracking. Same-machine Click tracking works.`;
      } else {
        trackingTipEl.style.display = 'none';
      }
    }

    if (!campRes.ok || !campRes.data) {
      tbodyEl.innerHTML = `<tr><td colspan="12" style="color:#c5221f;">${escapeHtml(campRes.error ?? 'Failed to load campaigns')}</td></tr>`;
      return;
    }

    allCampaigns = campRes.data;
    renderTable();
  };

  for (const btn of tabBtns) {
    btn.addEventListener('click', () => {
      tabBtns.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      activeTab = (btn.dataset.tab as 'current' | 'previous' | 'all') ?? 'current';
      renderTable();
    });
  }
  searchEl.addEventListener('input', renderTable);

  syncBtn.addEventListener('click', async () => {
    syncBtn.disabled = true;
    statusEl.textContent = 'Syncing Gmail replies and bounces...';
    const res = await syncMailbox();
    syncBtn.disabled = false;
    if (res.ok && res.data) {
      statusEl.textContent = `Synced: ${res.data.replies_matched} replies, ${res.data.bounces_matched} bounces, ${res.data.followups_cancelled} follow-ups stopped.`;
      statusEl.className = 'status ok';
      await loadReports();
    } else {
      statusEl.textContent = res.error ?? 'Sync failed';
      statusEl.className = 'status err';
    }
  });

  refreshBtn.addEventListener('click', () => void loadReports());
  const drawerControls = attachSettingsDrawerHandlers(body, {
    getCampaigns: () => allCampaigns,
    onDataChanged: loadReports,
    onLogout: doLogout,
  });
  openSettingsBtn.addEventListener('click', drawerControls.openDrawer);
  if (options.openSettings) {
    drawerControls.openDrawer();
  }
  await loadReports();

  const livePollTimer = window.setInterval(() => {
    if (!body.isConnected) {
      window.clearInterval(livePollTimer);
      return;
    }
    void loadReports();
  }, 15000);
}
