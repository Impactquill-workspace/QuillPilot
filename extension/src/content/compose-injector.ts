import {
  analyzeTemplate,
  createCampaign,
  createSmtpProvider,
  getAnalyticsOverview,
  getAuthState,
  importCsvContacts,
  linkGoogleSender,
  listCampaigns,
  listSavedTemplates,
  listSendingProfiles,
  previewMailMerge,
  sendTestEmail,
  startGoogleOAuth,
} from '../shared/api';
import type {
  CampaignSummary,
  ContactListSummary,
  EmailTemplateSummary,
  FollowupStepInput,
  GoogleAccountSummary,
  SendingProfileSummary,
} from '../shared/types';
import { openConnectGoogleModal, openConnectListModal } from './gmail-modals';
import {
  ATTACH_EVENT_NAME,
  consumePendingListAttachment,
  setGmailToInput,
  setNativeSendCollapsed,
  showGmailSnackbar,
  triggerDownloadCsv,
  type AttachedListPayload,
} from './gmail-ui';

const HOST_ATTR = 'data-quillpilot-injected';
const SETTINGS_PREFS_KEY = 'quillpilotLastComposeSettings';

interface ComposeSnapshot {
  toEmails: string[];
  toRaw: string;
  subject: string;
  htmlBody: string;
  textBody: string;
}

interface FollowupDraft {
  enabled: boolean;
  delayValue: number;
  delayUnit: 'days' | 'hours';
  condition: 'no_reply' | 'no_open' | 'no_click' | 'everyone';
  formatMode: 'plain' | 'rich';
  threadMode: 'same' | 'new';
  subject: string;
  htmlBody: string;
}

interface SavedComposePrefs {
  trackOpens?: boolean;
  trackClicks?: boolean;
  actionMode?: 'send' | 'drafts';
  minGapMinutes?: string;
  sendAsReplies?: boolean;
  verifyEmails?: boolean;
  replyTo?: string;
}

function getBodyElement(composeDialog: HTMLElement): HTMLElement | null {
  return composeDialog.querySelector<HTMLElement>(
    '[g_editable="true"], [role="textbox"][contenteditable="true"]'
  );
}

function setSubjectValue(composeDialog: HTMLElement, subject: string): void {
  const subjectInput = composeDialog.querySelector<HTMLInputElement>('input[name="subjectbox"]');
  if (!subjectInput) return;
  subjectInput.value = subject;
  subjectInput.dispatchEvent(new Event('input', { bubbles: true }));
}

function setBodyHtml(composeDialog: HTMLElement, htmlContent: string): void {
  const bodyEl = getBodyElement(composeDialog);
  if (!bodyEl) return;
  bodyEl.innerHTML = htmlContent;
  bodyEl.dispatchEvent(new Event('input', { bubbles: true }));
}

function readComposeFields(composeDialog: HTMLElement): ComposeSnapshot {
  const emailChips = Array.from(composeDialog.querySelectorAll<HTMLElement>('[email]'))
    .map((el) => (el.getAttribute('email') ?? '').trim())
    .filter((e) => e && !e.endsWith('@quillpilot.local'));

  const toInput =
    composeDialog.querySelector<HTMLInputElement>('input[aria-label*="To"]') ??
    composeDialog.querySelector<HTMLInputElement>('input[peoplekit-id]') ??
    composeDialog.querySelector<HTMLTextAreaElement>('textarea[name="to"]');

  const typedRaw = toInput?.value?.trim() ?? '';
  const emailMatches = (typedRaw.match(/[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/g) ?? []).filter(
    (e) => !e.endsWith('@quillpilot.local')
  );

  const uniqueEmails = Array.from(new Set([...emailChips, ...emailMatches].map((e) => e.toLowerCase())));
  const subjectInput = composeDialog.querySelector<HTMLInputElement>('input[name="subjectbox"]');
  const bodyEl = getBodyElement(composeDialog);

  return {
    toEmails: uniqueEmails,
    toRaw: uniqueEmails[0] ?? typedRaw,
    subject: subjectInput?.value?.trim() ?? '',
    htmlBody: bodyEl?.innerHTML?.trim() ?? '',
    textBody: bodyEl?.innerText?.trim() ?? '',
  };
}

function insertContentAtBody(
  composeDialog: HTMLElement,
  content: string,
  options: { replaceTrailingBrace?: boolean; asHtml?: boolean } = {}
): void {
  const bodyEl = getBodyElement(composeDialog);
  if (!bodyEl) return;
  bodyEl.focus();

  const makeNode = () => {
    if (options.asHtml) {
      const span = document.createElement('span');
      span.innerHTML = content;
      return span;
    }
    return document.createTextNode(content);
  };

  const sel = window.getSelection();
  if (sel && sel.rangeCount > 0 && bodyEl.contains(sel.anchorNode)) {
    const range = sel.getRangeAt(0);
    if (
      options.replaceTrailingBrace &&
      range.startContainer.nodeType === Node.TEXT_NODE &&
      range.startOffset > 0
    ) {
      const textNode = range.startContainer as Text;
      const before = textNode.data.slice(0, range.startOffset);
      if (before.endsWith('{')) {
        range.setStart(textNode, range.startOffset - 1);
        range.deleteContents();
      }
    }
    const inserted = makeNode();
    range.insertNode(inserted);
    range.setStartAfter(inserted);
    range.collapse(true);
    sel.removeAllRanges();
    sel.addRange(range);
    bodyEl.dispatchEvent(new Event('input', { bubbles: true }));
    return;
  }

  bodyEl.appendChild(makeNode());
  bodyEl.dispatchEvent(new Event('input', { bubbles: true }));
}

function getCaretClientRect(composeDialog: HTMLElement): DOMRect | null {
  const bodyEl = getBodyElement(composeDialog);
  const sel = window.getSelection();
  if (!bodyEl || !sel || sel.rangeCount === 0 || !bodyEl.contains(sel.anchorNode)) {
    return null;
  }
  const range = sel.getRangeAt(0).cloneRange();
  range.collapse(true);
  const rects = range.getClientRects();
  if (rects.length > 0 && (rects[0].top > 0 || rects[0].left > 0)) {
    return rects[0];
  }
  const bodyRect = bodyEl.getBoundingClientRect();
  return new DOMRect(bodyRect.left + 20, bodyRect.top + 36, 1, 18);
}

function resolveScheduledIso(preset: string, customLocal: string): string | undefined {
  const now = new Date();
  if (preset === 'now') return undefined;
  if (preset === '1h') return new Date(now.getTime() + 3600_000).toISOString();
  if (preset === '3h') return new Date(now.getTime() + 3 * 3600_000).toISOString();
  if (preset === 'tomorrow9') {
    const t = new Date(now);
    t.setDate(t.getDate() + 1);
    t.setHours(9, 0, 0, 0);
    return t.toISOString();
  }
  if (preset === 'custom' && customLocal) {
    return new Date(customLocal).toISOString();
  }
  return undefined;
}

function parseMinGapMinutes(raw: string): { min: number; max: number } {
  const num = Number(raw);
  if (!Number.isFinite(num) || num <= 0) {
    return { min: 0, max: 0 };
  }
  const clampedMins = Math.min(1440, num);
  const seconds = Math.round(clampedMins * 60);
  return { min: seconds, max: seconds };
}

/**
 * Inject QuillPilot Compose UI & complete Red Button Settings Box.
 */
export function injectComposeControls(composeDialog: HTMLElement): void {
  if (composeDialog.hasAttribute(HOST_ATTR)) {
    return;
  }

  const sendRow =
    composeDialog.querySelector<HTMLElement>('tr.btC') ??
    composeDialog.querySelector<HTMLElement>('[role="toolbar"]')?.parentElement;

  if (!sendRow) {
    return;
  }

  composeDialog.setAttribute(HOST_ATTR, 'true');

  let attachedList: ContactListSummary | null = null;
  let attachedEmails: string[] = [];
  let availableFields: string[] = ['email', 'first_name', 'last_name', 'company'];
  let activeAccountId: string | undefined;
  let connectedAccounts: GoogleAccountSummary[] = [];
  let pastCampaigns: CampaignSummary[] = [];
  let savedTemplates: EmailTemplateSummary[] = [];
  let sendingProfiles: SendingProfileSummary[] = [];
  const testEmails: string[] = [];
  let testActionMode: 'send' | 'draft' = 'send';
  let sendAllStagesOnTest = false;

  const followups: FollowupDraft[] = [
    {
      enabled: false,
      delayValue: 3,
      delayUnit: 'days',
      condition: 'no_reply',
      formatMode: 'plain',
      threadMode: 'same',
      subject: '',
      htmlBody: 'Just checking in again!',
    },
  ];

  // ---------------------------------------------------------------------------
  // 1. Subtle green Google Sheets icon right next to Gmail's To field
  // ---------------------------------------------------------------------------
  const toSheetHost = document.createElement('span');
  toSheetHost.style.display = 'inline-flex';
  toSheetHost.style.alignItems = 'center';
  toSheetHost.style.marginLeft = '6px';
  const toSheetShadow = toSheetHost.attachShadow({ mode: 'open' });
  toSheetShadow.innerHTML = `
    <style>
      .to-sheet-btn {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        border: 1px solid #ceead6;
        background: #f6fbf7;
        color: #137333;
        border-radius: 4px;
        padding: 2px 7px;
        font-family: Roboto, Arial, sans-serif;
        font-size: 11px;
        font-weight: 600;
        cursor: pointer;
      }
      .to-sheet-btn:hover { background: #e6f4ea; border-color: #188038; }
      .to-sheet-btn svg { width: 13px; height: 13px; display: block; }
    </style>
    <button type="button" class="to-sheet-btn" data-role="to-sheet-btn" title="Connect Google Sheet or List (QuillPilot)">
      <svg viewBox="0 0 24 24" fill="none" stroke="#188038" stroke-width="2">
        <rect x="4" y="3" width="16" height="18" rx="2" fill="#ffffff"/>
        <line x1="4" y1="9" x2="20" y2="9"/>
        <line x1="4" y1="14" x2="20" y2="14"/>
        <line x1="10" y1="9" x2="10" y2="21"/>
      </svg>
      <span data-role="to-sheet-label">Sheets</span>
    </button>
  `;
  const toSheetBtn = toSheetShadow.querySelector<HTMLButtonElement>('[data-role="to-sheet-btn"]')!;
  const toSheetLabelEl = toSheetShadow.querySelector<HTMLElement>('[data-role="to-sheet-label"]')!;

  const toInputAnchor =
    composeDialog.querySelector<HTMLElement>('input[aria-label*="To"]') ??
    composeDialog.querySelector<HTMLElement>('input[peoplekit-id]');
  const toRowWrap = toInputAnchor?.closest('tr, div[name="to"], div');
  if (toRowWrap?.parentElement) {
    toRowWrap.appendChild(toSheetHost);
  }

  // ---------------------------------------------------------------------------
  // 2. Floating Caret-Positioned `{` Merge Tag Menu
  // ---------------------------------------------------------------------------
  const tagHost = document.createElement('div');
  tagHost.style.position = 'fixed';
  tagHost.style.zIndex = '999997';
  tagHost.style.display = 'none';
  const tagShadow = tagHost.attachShadow({ mode: 'open' });
  tagShadow.innerHTML = `
    <style>
      .menu {
        min-width: 185px;
        max-width: 240px;
        max-height: 240px;
        overflow-y: auto;
        background: #ffffff;
        border: 1px solid #dadce0;
        border-radius: 6px;
        box-shadow: 0 6px 20px rgba(0,0,0,0.2);
        padding: 4px 0;
        font-family: Roboto, Arial, sans-serif;
        font-size: 13px;
      }
      .item {
        display: block;
        width: 100%;
        text-align: left;
        border: none;
        background: transparent;
        padding: 7px 14px;
        cursor: pointer;
        color: #202124;
        font-size: 13px;
      }
      .item:hover { background: #e8f0fe; color: #1967d2; }
      .help-foot {
        border-top: 1px solid #f1f3f4;
        padding: 6px 14px;
        font-size: 11px;
        color: #1a73e8;
        text-align: right;
      }
    </style>
    <div class="menu" data-role="menu"></div>
  `;
  const tagMenuListEl = tagShadow.querySelector<HTMLElement>('[data-role="menu"]')!;
  document.body.appendChild(tagHost);

  const hideTagMenu = () => {
    tagHost.style.display = 'none';
  };

  // ---------------------------------------------------------------------------
  // 3. Red `QuillPilot | ▾` Split Button + Full QuillPilot Settings Box
  // ---------------------------------------------------------------------------
  const host = document.createElement('div');
  host.style.position = 'relative';
  host.style.display = 'inline-flex';
  host.style.alignItems = 'center';
  host.style.marginLeft = '6px';
  host.style.marginRight = '6px';

  const shadow = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = `
    .split-wrap {
      display: inline-flex;
      align-items: stretch;
      height: 36px;
      border-radius: 4px;
      overflow: hidden;
      box-shadow: 0 1px 3px rgba(197, 34, 31, 0.35);
      font-family: 'Google Sans', Roboto, Arial, sans-serif;
    }
    .qp-send {
      border: none;
      background: #c5221f;
      color: #ffffff;
      padding: 0 14px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
    }
    .qp-send:hover { background: #b31412; }
    .qp-send:disabled { background: #e67c73; cursor: not-allowed; }
    .qp-arrow {
      border: none;
      border-left: 1px solid rgba(255,255,255,0.3);
      background: #c5221f;
      color: #ffffff;
      padding: 0 8px;
      font-size: 11px;
      cursor: pointer;
    }
    .qp-arrow:hover { background: #b31412; }

    .settings-box {
      position: absolute;
      bottom: 42px;
      left: 0;
      width: 440px;
      max-height: 540px;
      overflow-y: auto;
      background: #ffffff;
      border: 1px solid #dadce0;
      border-radius: 6px;
      box-shadow: 0 12px 34px rgba(0, 0, 0, 0.3);
      z-index: 99999;
      font-family: Roboto, Arial, sans-serif;
      color: #202124;
      font-size: 12px;
      box-sizing: border-box;
    }
    .settings-box.hidden { display: none; }

    .purple-bar {
      background: #3b1261;
      padding: 10px 10px 8px;
      position: relative;
    }
    .purple-tools {
      display: flex;
      gap: 6px;
      margin-top: 12px;
    }
    .top-close {
      position: absolute;
      top: 4px;
      right: 8px;
      border: none;
      background: transparent;
      color: #e8def8;
      font-size: 16px;
      cursor: pointer;
    }
    .tool-btn {
      flex: 1;
      border: none;
      border-radius: 4px;
      color: #ffffff;
      padding: 7px 6px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .tool-btn.spam { background: #6e52e8; }
    .tool-btn.link { background: #0299c7; }
    .tool-btn.analyzer { background: #0f7e70; }

    .tool-output {
      margin: 8px 12px 0;
      padding: 8px 10px;
      border-radius: 6px;
      border: 1px solid #e0e0e0;
      background: #f8f9fa;
      font-size: 11px;
      line-height: 1.45;
    }
    .tool-output.hidden { display: none; }

    .s-body { padding: 12px; }
    .lbl-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 4px;
      font-weight: 500;
      color: #202124;
    }
    .link-btn {
      border: none;
      background: transparent;
      color: #1a73e8;
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
      padding: 0;
      text-decoration: underline;
    }
    .row {
      display: flex;
      gap: 6px;
      align-items: center;
    }
    .field {
      width: 100%;
      padding: 6px 8px;
      border: 1px solid #dadce0;
      border-radius: 4px;
      font-size: 12px;
      box-sizing: border-box;
      font-family: inherit;
      background: #ffffff;
      color: #202124;
    }
    .chips-box {
      flex: 1;
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      align-items: center;
      border: 1px solid #dadce0;
      border-radius: 4px;
      padding: 4px 6px;
      min-height: 32px;
      background: #ffffff;
      box-sizing: border-box;
    }
    .chip-pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      background: #ede7f6;
      color: #3b1261;
      border-radius: 12px;
      padding: 2px 8px;
      font-size: 11px;
      font-weight: 500;
    }
    .chip-pill button {
      border: none;
      background: transparent;
      color: #3b1261;
      font-weight: 700;
      cursor: pointer;
      padding: 0;
      font-size: 12px;
      line-height: 1;
    }
    .chips-input {
      border: none;
      outline: none;
      flex: 1;
      min-width: 110px;
      font-size: 12px;
      font-family: inherit;
    }
    .purple-split {
      position: relative;
      display: inline-flex;
      flex-shrink: 0;
    }
    .purple-btn {
      border: none;
      background: #6e52e8;
      color: #ffffff;
      padding: 8px 12px;
      font-size: 12px;
      font-weight: 600;
      border-radius: 4px 0 0 4px;
      cursor: pointer;
    }
    .purple-btn:disabled { background: #b1a3f2; cursor: not-allowed; }
    .purple-caret {
      border: none;
      border-left: 1px solid rgba(255,255,255,0.3);
      background: #6e52e8;
      color: #ffffff;
      padding: 0 7px;
      border-radius: 0 4px 4px 0;
      cursor: pointer;
      font-size: 10px;
    }
    .test-menu {
      position: absolute;
      top: 34px;
      right: 0;
      width: 180px;
      background: #ffffff;
      border: 1px solid #dadce0;
      border-radius: 4px;
      box-shadow: 0 4px 14px rgba(0,0,0,0.22);
      padding: 8px 10px;
      z-index: 120;
      font-size: 12px;
      display: grid;
      gap: 6px;
    }
    .test-menu.hidden { display: none; }
    .btn {
      padding: 5px 10px;
      border-radius: 4px;
      border: 1px solid #dadce0;
      background: #ffffff;
      color: #3c4043;
      font-size: 12px;
      cursor: pointer;
      white-space: nowrap;
    }
    .btn:hover { background: #f8f9fa; }
    .btn.blue { border: none; background: #1a73e8; color: #ffffff; }

    .track-action-grid {
      display: grid;
      grid-template-columns: 1fr 1.25fr;
      gap: 10px;
      margin: 12px 0;
      padding-bottom: 10px;
      border-bottom: 1px solid #e8eaed;
    }
    .check-row {
      display: flex;
      gap: 10px;
      align-items: center;
      margin-top: 6px;
      accent-color: #6e52e8;
      flex-wrap: wrap;
    }

    .acc-btn {
      width: 100%;
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 8px 10px;
      margin-top: 6px;
      border: 1px solid #dadce0;
      border-radius: 5px;
      background: #ffffff;
      cursor: pointer;
      font-size: 12px;
      font-weight: 600;
      color: #202124;
    }
    .acc-btn:hover { background: #f8f9fa; }
    .acc-badge {
      background: #3c4043;
      color: #ffffff;
      border-radius: 4px;
      padding: 2px 7px;
      font-size: 11px;
    }
    .acc-panel {
      border: 1px solid #e8eaed;
      border-top: none;
      border-radius: 0 0 5px 5px;
      padding: 10px;
      background: #fafafa;
      display: grid;
      gap: 8px;
    }
    .acc-panel.hidden { display: none; }
    .adv-row {
      display: grid;
      grid-template-columns: 92px 1fr;
      gap: 8px;
      align-items: start;
      accent-color: #6e52e8;
    }
    .adv-lbl { font-weight: 500; padding-top: 3px; color: #202124; }
    .sub-box {
      border: 1px solid #dadce0;
      border-radius: 4px;
      background: #ffffff;
      padding: 8px;
      margin-top: 4px;
      display: grid;
      gap: 6px;
    }
    .sub-box.hidden { display: none; }
    .day-pill {
      border: 1px solid #dadce0;
      border-radius: 4px;
      background: #ffffff;
      padding: 2px 6px;
      font-size: 11px;
      cursor: pointer;
    }
    .day-pill.on { background: #6e52e8; color: #ffffff; border-color: #6e52e8; }

    .inline-status {
      font-size: 11px;
      color: #5f6368;
      margin-left: 6px;
      max-width: 190px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .inline-status.ok { color: #137333; font-weight: 500; }
    .inline-status.err { color: #c5221f; font-weight: 500; }
  `;

  const wrapper = document.createElement('div');
  wrapper.innerHTML = `
    <div style="display:inline-flex;align-items:center;">
      <div class="split-wrap">
        <button type="button" class="qp-send" data-role="qp-send" title="Send campaign with QuillPilot">QuillPilot</button>
        <button type="button" class="qp-arrow" data-role="qp-arrow" title="QuillPilot Settings">▾</button>
      </div>
      <span class="inline-status" data-role="inline-status"></span>
    </div>

    <div class="settings-box hidden" data-role="settings-box">
      <div class="purple-bar">
        <button type="button" class="top-close" data-role="close-settings" title="Close">×</button>
        <div class="purple-tools">
          <button type="button" class="tool-btn spam" data-role="tool-spam">Spam Solver</button>
          <button type="button" class="tool-btn link" data-role="tool-link">Link Checker</button>
          <button type="button" class="tool-btn analyzer" data-role="tool-analyzer">Email Analyzer</button>
        </div>
      </div>

      <div class="tool-output hidden" data-role="tool-output"></div>

      <div class="s-body">
        <div class="lbl-row"><span>Send Test Email:</span></div>
        <div class="row" style="margin-bottom:10px;align-items:flex-start;">
          <div class="chips-box" data-role="test-chips-box">
            <input class="chips-input" type="text" placeholder="test@example.com" data-role="test-to" />
          </div>
          <div class="purple-split">
            <button type="button" class="purple-btn" data-role="send-test">Send Test</button>
            <button type="button" class="purple-caret" data-role="test-caret" title="Test Options">▾</button>
            <div class="test-menu hidden" data-role="test-menu">
              <label style="display:flex;align-items:center;gap:6px;cursor:pointer;">
                <input type="radio" name="qp-test-mode" value="send" checked data-role="test-mode-send" />
                <span>Send email</span>
              </label>
              <label style="display:flex;align-items:center;gap:6px;cursor:pointer;">
                <input type="radio" name="qp-test-mode" value="draft" data-role="test-mode-draft" />
                <span>Create Draft</span>
              </label>
              <hr style="border:none;border-top:1px solid #e8eaed;margin:2px 0;" />
              <label style="display:flex;align-items:center;gap:6px;cursor:pointer;">
                <input type="checkbox" data-role="test-all-stages" />
                <span>Send all stages</span>
              </label>
            </div>
          </div>
        </div>

        <div class="lbl-row">
          <span>Templates:</span>
          <button type="button" class="link-btn" data-role="toggle-html">HTML</button>
        </div>
        <select class="field" style="margin-bottom:8px;" data-role="template-select">
          <option value="">Select Past Email</option>
        </select>

        <div class="tool-output hidden" style="margin:0 0 10px;" data-role="html-editor-box">
          <div style="font-weight:600;margin-bottom:4px;">Edit Raw HTML Source</div>
          <textarea class="field" rows="5" data-role="html-source"></textarea>
          <div class="row" style="justify-content:flex-end;margin-top:6px;">
            <button type="button" class="btn" data-role="cancel-html">Cancel</button>
            <button type="button" class="btn blue" data-role="apply-html">Apply HTML</button>
          </div>
        </div>

        <div class="lbl-row"><span>Personalize:</span></div>
        <div class="row" style="margin-bottom:4px;">
          <select class="field" style="flex:1;" data-role="var-select"></select>
          <button type="button" class="btn" data-role="insert-unsub" title="Insert Unsubscribe Link placeholder">Unsubscribe Link</button>
          <button type="button" class="btn" data-role="copy-unsub" title="Copy {unsubscribe_url} or selected tag">Copy</button>
        </div>

        <div class="track-action-grid">
          <div>
            <div style="font-weight:500;">Track:</div>
            <div class="check-row">
              <label><input type="checkbox" checked data-role="track-opens" /> Opens</label>
              <label><input type="checkbox" checked data-role="track-clicks" /> Clicks</label>
            </div>
          </div>
          <div>
            <div style="font-weight:500;">Action:</div>
            <div class="check-row">
              <label><input type="radio" checked data-role="mode-send" /> Send emails</label>
              <label><input type="radio" data-role="mode-drafts" /> Create Drafts</label>
            </div>
          </div>
        </div>

        <div class="row" style="margin-bottom:8px;display:none;" data-role="server-row">
          <span style="font-weight:500;">Sending Server:</span>
          <select class="field" style="flex:1;" data-role="provider-select">
            <option value="gmail">Gmail API</option>
          </select>
        </div>

        <div style="font-weight:600;margin-bottom:4px;">Settings:</div>

        <button type="button" class="acc-btn" data-role="acc-btn-followup">
          <span class="acc-badge">Auto Follow-up</span>
          <span data-role="acc-ind-followup">◂</span>
        </button>
        <div class="acc-panel hidden" data-role="acc-panel-followup">
          <div data-role="followup-list"></div>
          <div class="row" style="justify-content:flex-end;">
            <button type="button" class="btn" data-role="add-followup">+ Add Stage</button>
          </div>
        </div>

        <button type="button" class="acc-btn" data-role="acc-btn-schedule">
          <span class="acc-badge">Schedule</span>
          <span data-role="acc-ind-schedule">◂</span>
        </button>
        <div class="acc-panel hidden" data-role="acc-panel-schedule">
          <div class="adv-row">
            <div class="adv-lbl">Time:</div>
            <div>
              <select class="field" data-role="time-preset">
                <option value="now">Now</option>
                <option value="1h">In 1 hour</option>
                <option value="3h">In 3 hours</option>
                <option value="tomorrow9">Tomorrow 9:00 AM</option>
                <option value="custom">Custom date &amp; time...</option>
              </select>
              <input class="field" style="margin-top:4px;display:none;" type="datetime-local" data-role="schedule-at" />
              <div style="margin-top:6px;display:grid;gap:4px;">
                <label><input type="checkbox" data-role="skip-holidays" /> Skip holidays</label>
                <label><input type="checkbox" data-role="specific-days-chk" /> Choose specific days</label>
              </div>
              <div class="row hidden" style="margin-top:4px;flex-wrap:wrap;" data-role="days-row">
                <button type="button" class="day-pill on" data-day="1">Mon</button>
                <button type="button" class="day-pill on" data-day="2">Tue</button>
                <button type="button" class="day-pill on" data-day="3">Wed</button>
                <button type="button" class="day-pill on" data-day="4">Thu</button>
                <button type="button" class="day-pill on" data-day="5">Fri</button>
                <button type="button" class="day-pill" data-day="6">Sat</button>
                <button type="button" class="day-pill" data-day="0">Sun</button>
              </div>
            </div>
          </div>

          <hr style="border:none;border-top:1px solid #e8eaed;margin:2px 0;" />

          <div class="adv-row">
            <div class="adv-lbl">Speed:</div>
            <div style="display:grid;gap:5px;">
              <div>
                <div style="font-size:11px;color:#5f6368;margin-bottom:3px;display:flex;align-items:center;gap:4px;">
                  <span>Minimum time gap (min)</span>
                  <span title="Minimum wait in minutes between emails (decimals allowed, e.g. 0.5 = 30s, 8 = 8 min, 0 = instant)" style="cursor:help;font-size:11px;">&#9432;</span>
                </div>
                <input class="field" type="number" min="0" max="1440" step="any" value="0" placeholder="8" data-role="min-gap-minutes" />
              </div>
              <div style="font-size:10.5px;color:#5f6368;" data-role="min-gap-hint">No wait between emails (0 min). e.g. 8 = 8 min, 0.5 = 30s</div>
            </div>
          </div>

          <hr style="border:none;border-top:1px solid #e8eaed;margin:2px 0;" />

          <div class="adv-row">
            <div class="adv-lbl">Repeat:</div>
            <div class="row">
              <label class="row"><input type="checkbox" data-role="repeat-enabled" /> Every</label>
              <input class="field" style="width:52px;" type="number" min="1" value="1" data-role="repeat-every" />
              <select class="field" style="flex:1;" data-role="repeat-unit">
                <option value="day">Day</option>
                <option value="week">Week</option>
                <option value="month">Month</option>
              </select>
            </div>
          </div>
        </div>

        <button type="button" class="acc-btn" data-role="acc-btn-advanced">
          <span class="acc-badge">Advanced</span>
          <span data-role="acc-ind-advanced">◂</span>
        </button>
        <div class="acc-panel hidden" data-role="acc-panel-advanced">
          <div data-role="account-box" style="font-size:11px;color:#5f6368;">Checking account...</div>

          <div class="adv-row">
            <div class="adv-lbl">Send as:</div>
            <div class="check-row" style="margin:0;">
              <label><input type="radio" name="qp-send-as" checked data-role="send-as-new" /> New messages</label>
              <label><input type="radio" name="qp-send-as" data-role="send-as-replies" /> Replies</label>
            </div>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">MultiSend:</div>
            <div>
              <label><input type="checkbox" data-role="multisend-chk" /> Send from multiple accounts</label>
              <div class="sub-box hidden" data-role="multisend-box"></div>
            </div>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">Verify:</div>
            <label><input type="checkbox" data-role="verify-chk" /> Verify emails before sending</label>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">A/B Test:</div>
            <div>
              <label><input type="checkbox" data-role="ab-chk" /> Send different emails to see what works best</label>
              <div class="sub-box hidden" data-role="ab-box">
                <input class="field" type="text" placeholder="Variant B Subject..." data-role="ab-subject-b" />
                <div class="row">
                  <span>Split % for A:</span>
                  <input class="field" style="width:65px;" type="number" min="10" max="90" value="50" data-role="ab-split" />
                </div>
              </div>
            </div>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">Triggers:</div>
            <div>
              <label><input type="checkbox" data-role="trigger-chk" /> Send triggered emails when recipient opens/clicks</label>
              <div class="sub-box hidden" data-role="trigger-box">
                <span style="font-size:11px;color:#5f6368;">Adds immediate conditional stage when recipient opens/clicks (set message below):</span>
                <textarea class="field" rows="2" placeholder="Triggered message..." data-role="trigger-body">Thanks for checking out our link! Let me know if you'd like a quick demo.</textarea>
              </div>
            </div>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">Reply-To:</div>
            <input class="field" type="email" placeholder="Enter a reply-to address" data-role="reply-to" />
          </div>

          <div class="adv-row">
            <div class="adv-lbl">Suppression:</div>
            <div>
              <button type="button" class="link-btn" data-role="toggle-supp">▾ Don't send to...</button>
              <div class="sub-box hidden" data-role="supp-box">
                <div style="font-weight:600;font-size:11px;">Exclude past campaigns:</div>
                <div data-role="supp-campaigns" style="max-height:80px;overflow-y:auto;font-size:11px;"></div>
                <input class="field" type="text" placeholder="Suppress domains/emails (e.g. competitor.com, a@b.com)" data-role="supp-domains" />
                <div class="row">
                  <span>Skip emailed in last</span>
                  <input class="field" style="width:60px;" type="number" min="0" placeholder="0" data-role="supp-days" />
                  <span>days</span>
                </div>
              </div>
            </div>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">Poll:</div>
            <div>
              <button type="button" class="link-btn" data-role="toggle-poll">Simple email poll</button>
              <div class="sub-box hidden" data-role="poll-box">
                <input class="field" type="text" value="Quick question: Are you interested?" data-role="poll-q" />
                <input class="field" type="text" value="Yes,Not right now" placeholder="Comma options" data-role="poll-opts" />
                <button type="button" class="btn blue" data-role="insert-poll">Insert Poll into Email</button>
              </div>
            </div>
          </div>

          <div class="adv-row">
            <div class="adv-lbl">Timer:</div>
            <div>
              <button type="button" class="link-btn" data-role="toggle-timer">Simple countdown timer</button>
              <div class="sub-box hidden" data-role="timer-box">
                <input class="field" type="text" value="Offer ends on" data-role="timer-lbl" />
                <input class="field" type="datetime-local" data-role="timer-dt" />
                <button type="button" class="btn blue" data-role="insert-timer">Insert Countdown Banner</button>
              </div>
            </div>
          </div>

          <div>
            <div style="font-weight:500;margin-bottom:3px;">Preview Text:</div>
            <input class="field" type="text" placeholder="Set optional preview text" data-role="preview-text" />
          </div>

          <div>
            <div style="font-weight:500;margin-bottom:3px;">Friendly Name:</div>
            <input class="field" type="text" placeholder="Choose a friendly campaign name" data-role="campaign-name" />
          </div>
        </div>
      </div>
    </div>
  `;

  // Grab element refs
  const sendCampaignBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="qp-send"]')!;
  const arrowBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="qp-arrow"]')!;
  const inlineStatusEl = wrapper.querySelector<HTMLElement>('[data-role="inline-status"]')!;
  const settingsBox = wrapper.querySelector<HTMLElement>('[data-role="settings-box"]')!;
  const closeSettingsBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="close-settings"]')!;
  const spamToolBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="tool-spam"]')!;
  const linkToolBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="tool-link"]')!;
  const analyzerToolBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="tool-analyzer"]')!;
  const toolOutputEl = wrapper.querySelector<HTMLElement>('[data-role="tool-output"]')!;

  const testChipsBox = wrapper.querySelector<HTMLElement>('[data-role="test-chips-box"]')!;
  const testToEl = wrapper.querySelector<HTMLInputElement>('[data-role="test-to"]')!;
  const sendTestBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="send-test"]')!;
  const testCaretBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="test-caret"]')!;
  const testMenuEl = wrapper.querySelector<HTMLElement>('[data-role="test-menu"]')!;
  const testModeSendEl = wrapper.querySelector<HTMLInputElement>('[data-role="test-mode-send"]')!;
  const testModeDraftEl = wrapper.querySelector<HTMLInputElement>('[data-role="test-mode-draft"]')!;
  const testAllStagesEl = wrapper.querySelector<HTMLInputElement>('[data-role="test-all-stages"]')!;

  const toggleHtmlBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="toggle-html"]')!;
  const templateSelectEl = wrapper.querySelector<HTMLSelectElement>('[data-role="template-select"]')!;
  const htmlEditorBox = wrapper.querySelector<HTMLElement>('[data-role="html-editor-box"]')!;
  const htmlSourceEl = wrapper.querySelector<HTMLTextAreaElement>('[data-role="html-source"]')!;
  const cancelHtmlBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="cancel-html"]')!;
  const applyHtmlBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="apply-html"]')!;

  const varSelectEl = wrapper.querySelector<HTMLSelectElement>('[data-role="var-select"]')!;
  const insertUnsubBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="insert-unsub"]')!;
  const copyUnsubBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="copy-unsub"]')!;

  const trackOpensEl = wrapper.querySelector<HTMLInputElement>('[data-role="track-opens"]')!;
  const trackClicksEl = wrapper.querySelector<HTMLInputElement>('[data-role="track-clicks"]')!;
  const modeSendEl = wrapper.querySelector<HTMLInputElement>('[data-role="mode-send"]')!;
  const modeDraftsEl = wrapper.querySelector<HTMLInputElement>('[data-role="mode-drafts"]')!;
  const serverRowEl = wrapper.querySelector<HTMLElement>('[data-role="server-row"]')!;
  const providerSelectEl = wrapper.querySelector<HTMLSelectElement>('[data-role="provider-select"]')!;

  const addFollowupBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="add-followup"]')!;
  const followupListEl = wrapper.querySelector<HTMLElement>('[data-role="followup-list"]')!;

  const timePresetEl = wrapper.querySelector<HTMLSelectElement>('[data-role="time-preset"]')!;
  const scheduleAtEl = wrapper.querySelector<HTMLInputElement>('[data-role="schedule-at"]')!;
  const skipHolidaysEl = wrapper.querySelector<HTMLInputElement>('[data-role="skip-holidays"]')!;
  const specificDaysChk = wrapper.querySelector<HTMLInputElement>('[data-role="specific-days-chk"]')!;
  const daysRowEl = wrapper.querySelector<HTMLElement>('[data-role="days-row"]')!;
  const dayPillBtns = Array.from(wrapper.querySelectorAll<HTMLButtonElement>('.day-pill'));
  const minGapMinutesEl = wrapper.querySelector<HTMLInputElement>('[data-role="min-gap-minutes"]')!;
  const minGapHintEl = wrapper.querySelector<HTMLElement>('[data-role="min-gap-hint"]')!;
  const repeatEnabledEl = wrapper.querySelector<HTMLInputElement>('[data-role="repeat-enabled"]')!;
  const repeatEveryEl = wrapper.querySelector<HTMLInputElement>('[data-role="repeat-every"]')!;
  const repeatUnitEl = wrapper.querySelector<HTMLSelectElement>('[data-role="repeat-unit"]')!;

  const accountBoxEl = wrapper.querySelector<HTMLElement>('[data-role="account-box"]')!;
  const sendAsNewEl = wrapper.querySelector<HTMLInputElement>('[data-role="send-as-new"]')!;
  const sendAsRepliesEl = wrapper.querySelector<HTMLInputElement>('[data-role="send-as-replies"]')!;
  const multisendChk = wrapper.querySelector<HTMLInputElement>('[data-role="multisend-chk"]')!;
  const multisendBox = wrapper.querySelector<HTMLElement>('[data-role="multisend-box"]')!;
  const verifyChk = wrapper.querySelector<HTMLInputElement>('[data-role="verify-chk"]')!;
  const abChk = wrapper.querySelector<HTMLInputElement>('[data-role="ab-chk"]')!;
  const abBox = wrapper.querySelector<HTMLElement>('[data-role="ab-box"]')!;
  const abSubjectBEl = wrapper.querySelector<HTMLInputElement>('[data-role="ab-subject-b"]')!;
  const abSplitEl = wrapper.querySelector<HTMLInputElement>('[data-role="ab-split"]')!;
  const triggerChk = wrapper.querySelector<HTMLInputElement>('[data-role="trigger-chk"]')!;
  const triggerBox = wrapper.querySelector<HTMLElement>('[data-role="trigger-box"]')!;
  const triggerBodyEl = wrapper.querySelector<HTMLTextAreaElement>('[data-role="trigger-body"]')!;
  const replyToEl = wrapper.querySelector<HTMLInputElement>('[data-role="reply-to"]')!;
  const toggleSuppBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="toggle-supp"]')!;
  const suppBox = wrapper.querySelector<HTMLElement>('[data-role="supp-box"]')!;
  const suppCampaignsEl = wrapper.querySelector<HTMLElement>('[data-role="supp-campaigns"]')!;
  const suppDomainsEl = wrapper.querySelector<HTMLInputElement>('[data-role="supp-domains"]')!;
  const suppDaysEl = wrapper.querySelector<HTMLInputElement>('[data-role="supp-days"]')!;
  const togglePollBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="toggle-poll"]')!;
  const pollBox = wrapper.querySelector<HTMLElement>('[data-role="poll-box"]')!;
  const pollQEl = wrapper.querySelector<HTMLInputElement>('[data-role="poll-q"]')!;
  const pollOptsEl = wrapper.querySelector<HTMLInputElement>('[data-role="poll-opts"]')!;
  const insertPollBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="insert-poll"]')!;
  const toggleTimerBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="toggle-timer"]')!;
  const timerBox = wrapper.querySelector<HTMLElement>('[data-role="timer-box"]')!;
  const timerLblEl = wrapper.querySelector<HTMLInputElement>('[data-role="timer-lbl"]')!;
  const timerDtEl = wrapper.querySelector<HTMLInputElement>('[data-role="timer-dt"]')!;
  const insertTimerBtn = wrapper.querySelector<HTMLButtonElement>('[data-role="insert-timer"]')!;
  const previewTextEl = wrapper.querySelector<HTMLInputElement>('[data-role="preview-text"]')!;
  const campaignNameEl = wrapper.querySelector<HTMLInputElement>('[data-role="campaign-name"]')!;

  const setStatus = (msg: string, kind: 'neutral' | 'ok' | 'err' = 'neutral') => {
    inlineStatusEl.textContent = msg;
    inlineStatusEl.className = kind === 'neutral' ? 'inline-status' : `inline-status ${kind}`;
  };

  // Auto-save & load user's last QuillPilot Settings defaults
  const updateMinGapHint = () => {
    const { min } = parseMinGapMinutes(minGapMinutesEl.value);
    if (min <= 0) {
      minGapHintEl.textContent = 'No wait between emails (0 min). e.g. 8 = 8 min, 0.5 = 30s';
    } else {
      minGapHintEl.textContent = `Minimum ${minGapMinutesEl.value} min (${min}s) wait between each email`;
    }
  };

  const persistPrefs = () => {
    const prefs: SavedComposePrefs = {
      trackOpens: trackOpensEl.checked,
      trackClicks: trackClicksEl.checked,
      actionMode: modeDraftsEl.checked ? 'drafts' : 'send',
      minGapMinutes: minGapMinutesEl.value.trim() || '0',
      sendAsReplies: sendAsRepliesEl.checked,
      verifyEmails: verifyChk.checked,
      replyTo: replyToEl.value.trim(),
    };
    void chrome.storage.local.set({ [SETTINGS_PREFS_KEY]: prefs });
  };

  void chrome.storage.local.get({ [SETTINGS_PREFS_KEY]: {} }, (res) => {
    const p = (res[SETTINGS_PREFS_KEY] ?? {}) as SavedComposePrefs;
    if (typeof p.trackOpens === 'boolean') trackOpensEl.checked = p.trackOpens;
    if (typeof p.trackClicks === 'boolean') trackClicksEl.checked = p.trackClicks;
    if (p.actionMode === 'drafts') {
      modeDraftsEl.checked = true;
      modeSendEl.checked = false;
    }
    if (p.minGapMinutes !== undefined && Number.isFinite(Number(p.minGapMinutes))) {
      minGapMinutesEl.value = p.minGapMinutes;
    }
    updateMinGapHint();
    if (p.sendAsReplies) {
      sendAsRepliesEl.checked = true;
      sendAsNewEl.checked = false;
    }
    if (typeof p.verifyEmails === 'boolean') verifyChk.checked = p.verifyEmails;
    if (p.replyTo) replyToEl.value = p.replyTo;
  });

  [trackOpensEl, trackClicksEl, modeSendEl, modeDraftsEl, sendAsNewEl, sendAsRepliesEl, verifyChk].forEach(
    (el) => el.addEventListener('change', persistPrefs)
  );
  [minGapMinutesEl, replyToEl].forEach((el) => el.addEventListener('blur', persistPrefs));
  minGapMinutesEl.addEventListener('input', updateMinGapHint);
  minGapMinutesEl.addEventListener('change', () => {
    updateMinGapHint();
    persistPrefs();
  });

  // Accordion toggles
  (['followup', 'schedule', 'advanced'] as const).forEach((key) => {
    const btn = wrapper.querySelector<HTMLButtonElement>(`[data-role="acc-btn-${key}"]`)!;
    const panel = wrapper.querySelector<HTMLElement>(`[data-role="acc-panel-${key}"]`)!;
    const ind = wrapper.querySelector<HTMLElement>(`[data-role="acc-ind-${key}"]`)!;
    btn.addEventListener('click', () => {
      const closed = panel.classList.toggle('hidden');
      ind.textContent = closed ? '◂' : '▾';
    });
  });

  modeSendEl.addEventListener('change', () => {
    if (modeSendEl.checked) modeDraftsEl.checked = false;
  });
  modeDraftsEl.addEventListener('change', () => {
    if (modeDraftsEl.checked) modeSendEl.checked = false;
  });

  // Schedule sub-toggles
  timePresetEl.addEventListener('change', () => {
    scheduleAtEl.style.display = timePresetEl.value === 'custom' ? 'block' : 'none';
  });
  specificDaysChk.addEventListener('change', () => {
    daysRowEl.classList.toggle('hidden', !specificDaysChk.checked);
  });
  for (const btn of dayPillBtns) {
    btn.addEventListener('click', () => btn.classList.toggle('on'));
  }

  // Advanced sub-toggles
  multisendChk.addEventListener('change', () => {
    multisendBox.classList.toggle('hidden', !multisendChk.checked);
  });
  abChk.addEventListener('change', () => {
    abBox.classList.toggle('hidden', !abChk.checked);
  });
  triggerChk.addEventListener('change', () => {
    triggerBox.classList.toggle('hidden', !triggerChk.checked);
  });
  toggleSuppBtn.addEventListener('click', () => {
    const h = suppBox.classList.toggle('hidden');
    toggleSuppBtn.textContent = h ? "▾ Don't send to..." : "▴ Don't send to...";
  });
  togglePollBtn.addEventListener('click', () => pollBox.classList.toggle('hidden'));
  toggleTimerBtn.addEventListener('click', () => timerBox.classList.toggle('hidden'));

  insertPollBtn.addEventListener('click', () => {
    const q = pollQEl.value.trim() || 'Quick Poll';
    const opts = pollOptsEl.value
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const linksHtml = opts
      .map(
        (opt) =>
          `<a href="https://example.com/?poll=${encodeURIComponent(opt)}" style="display:inline-block;margin:4px 8px 4px 0;padding:6px 12px;border:1px solid #1a73e8;border-radius:4px;color:#1a73e8;text-decoration:none;font-weight:600;">${opt}</a>`
      )
      .join(' ');
    insertContentAtBody(composeDialog, `<p><strong>${q}</strong></p><p>${linksHtml}</p>`, { asHtml: true });
    setStatus('Inserted poll', 'ok');
  });

  insertTimerBtn.addEventListener('click', () => {
    const lbl = timerLblEl.value.trim() || 'Offer ends on';
    const dtVal = timerDtEl.value ? new Date(timerDtEl.value).toLocaleString() : 'Soon!';
    insertContentAtBody(
      composeDialog,
      `<div style="display:inline-block;padding:8px 14px;background:#3b1261;color:#ffffff;border-radius:6px;font-weight:700;margin:6px 0;">${lbl}: ${dtVal}</div>`,
      { asHtml: true }
    );
    setStatus('Inserted timer', 'ok');
  });

  // Multi-email Send Test chips (`s4_sendtest_opts.png`)
  const renderTestChips = () => {
    testChipsBox.querySelectorAll('.chip-pill').forEach((n) => n.remove());
    for (const email of testEmails) {
      const pill = document.createElement('span');
      pill.className = 'chip-pill';
      pill.textContent = email;
      const xBtn = document.createElement('button');
      xBtn.type = 'button';
      xBtn.textContent = '×';
      xBtn.addEventListener('click', () => {
        const idx = testEmails.indexOf(email);
        if (idx >= 0) testEmails.splice(idx, 1);
        renderTestChips();
      });
      pill.appendChild(xBtn);
      testChipsBox.insertBefore(pill, testToEl);
    }
  };

  const commitTypedTestEmails = () => {
    const raw = testToEl.value.trim();
    if (!raw) return;
    const matches = raw.match(/[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/g) ?? [];
    for (const m of matches) {
      const lower = m.toLowerCase();
      if (!testEmails.includes(lower)) testEmails.push(lower);
    }
    if (matches.length > 0) {
      testToEl.value = '';
      renderTestChips();
    }
  };

  testToEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === ' ') {
      e.preventDefault();
      commitTypedTestEmails();
    } else if (e.key === 'Backspace' && !testToEl.value && testEmails.length > 0) {
      testEmails.pop();
      renderTestChips();
    }
  });
  testToEl.addEventListener('blur', commitTypedTestEmails);

  testCaretBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    testMenuEl.classList.toggle('hidden');
  });
  testModeSendEl.addEventListener('change', () => {
    if (testModeSendEl.checked) testActionMode = 'send';
  });
  testModeDraftEl.addEventListener('change', () => {
    if (testModeDraftEl.checked) testActionMode = 'draft';
  });
  testAllStagesEl.addEventListener('change', () => {
    sendAllStagesOnTest = testAllStagesEl.checked;
  });

  // Follow-ups renderer matching `s1_autofollowup.png`
  const renderFollowups = () => {
    followupListEl.innerHTML = '';
    followups.forEach((step, idx) => {
      const box = document.createElement('div');
      box.style.padding = '8px';
      box.style.border = '1px solid #dadce0';
      box.style.borderRadius = '5px';
      box.style.background = '#ffffff';
      box.style.marginBottom = '8px';
      box.style.display = 'grid';
      box.style.gap = '6px';

      const topRow = document.createElement('div');
      topRow.className = 'row';
      topRow.style.justifyContent = 'space-between';

      const leftGrp = document.createElement('div');
      leftGrp.className = 'row';
      leftGrp.style.flexWrap = 'wrap';
      const enChk = document.createElement('input');
      enChk.type = 'checkbox';
      enChk.checked = step.enabled;
      enChk.style.accentColor = '#6e52e8';
      enChk.addEventListener('change', () => {
        step.enabled = enChk.checked;
      });

      const condSelect = document.createElement('select');
      condSelect.className = 'field';
      condSelect.style.width = '112px';
      condSelect.innerHTML = `
        <option value="no_reply">No Reply</option>
        <option value="no_open">No Open</option>
        <option value="no_click">No Click</option>
        <option value="everyone">Everyone</option>
      `;
      condSelect.value = step.condition;
      condSelect.addEventListener('change', () => {
        step.condition = condSelect.value as FollowupDraft['condition'];
      });

      const delayInput = document.createElement('input');
      delayInput.type = 'number';
      delayInput.min = '0';
      delayInput.value = String(step.delayValue);
      delayInput.className = 'field';
      delayInput.style.width = '54px';
      delayInput.addEventListener('input', () => {
        step.delayValue = Math.max(0, Number(delayInput.value) || 0);
      });

      const unitSelect = document.createElement('select');
      unitSelect.className = 'field';
      unitSelect.style.width = '68px';
      unitSelect.innerHTML = `<option value="days">days</option><option value="hours">hrs</option>`;
      unitSelect.value = step.delayUnit;
      unitSelect.addEventListener('change', () => {
        step.delayUnit = unitSelect.value as 'days' | 'hours';
      });

      leftGrp.append(
        enChk,
        document.createTextNode(`Stage ${idx + 1}: If`),
        condSelect,
        document.createTextNode('after'),
        delayInput,
        unitSelect
      );

      topRow.appendChild(leftGrp);
      if (followups.length > 1) {
        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'btn';
        delBtn.textContent = '×';
        delBtn.addEventListener('click', () => {
          followups.splice(idx, 1);
          renderFollowups();
        });
        topRow.appendChild(delBtn);
      }

      const modeRow = document.createElement('div');
      modeRow.className = 'row';
      modeRow.style.gap = '10px';
      modeRow.style.flexWrap = 'wrap';
      const radioName = `qp-fu-fmt-${idx}-${Math.random()}`;
      const rPlain = document.createElement('input');
      rPlain.type = 'radio';
      rPlain.name = radioName;
      rPlain.checked = step.formatMode === 'plain';
      rPlain.style.accentColor = '#6e52e8';

      const rRich = document.createElement('input');
      rRich.type = 'radio';
      rRich.name = radioName;
      rRich.checked = step.formatMode === 'rich';
      rRich.style.accentColor = '#6e52e8';

      const threadSel = document.createElement('select');
      threadSel.className = 'field';
      threadSel.style.width = '76px';
      threadSel.innerHTML = `<option value="same">same</option><option value="new">new</option>`;
      threadSel.value = step.threadMode;

      const subInput = document.createElement('input');
      subInput.className = 'field';
      subInput.type = 'text';
      subInput.placeholder = 'New thread subject (optional)...';
      subInput.value = step.subject;
      subInput.style.display = step.threadMode === 'new' ? 'block' : 'none';

      rPlain.addEventListener('change', () => {
        if (rPlain.checked) {
          step.formatMode = 'plain';
          step.threadMode = 'same';
          subInput.style.display = 'none';
        }
      });
      rRich.addEventListener('change', () => {
        if (rRich.checked) step.formatMode = 'rich';
      });
      threadSel.addEventListener('change', () => {
        step.threadMode = threadSel.value as 'same' | 'new';
        step.formatMode = 'rich';
        rRich.checked = true;
        subInput.style.display = step.threadMode === 'new' ? 'block' : 'none';
      });
      subInput.addEventListener('input', () => {
        step.subject = subInput.value;
      });

      const lblPlain = document.createElement('label');
      lblPlain.className = 'row';
      lblPlain.append(rPlain, document.createTextNode('Text above original'));

      const lblRich = document.createElement('label');
      lblRich.className = 'row';
      lblRich.append(rRich, document.createTextNode('Rich-text in'), threadSel, document.createTextNode('thread'));

      modeRow.append(lblPlain, lblRich);

      const bodyArea = document.createElement('textarea');
      bodyArea.rows = 2;
      bodyArea.className = 'field';
      bodyArea.value = step.htmlBody;
      bodyArea.addEventListener('input', () => {
        step.htmlBody = bodyArea.value;
        step.enabled = true;
        enChk.checked = true;
      });

      box.append(topRow, modeRow, subInput, bodyArea);
      followupListEl.appendChild(box);
    });
  };
  renderFollowups();

  addFollowupBtn.addEventListener('click', () => {
    followups.push({
      enabled: true,
      delayValue: 3 * (followups.length + 1),
      delayUnit: 'days',
      condition: 'no_reply',
      formatMode: 'plain',
      threadMode: 'same',
      subject: '',
      htmlBody: 'Hi {first_name|there}, just checking back in!',
    });
    renderFollowups();
  });

  // Merge Variables Refresh
  const refreshVariableControls = () => {
    varSelectEl.innerHTML = '';
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = 'Select Field';
    varSelectEl.appendChild(placeholder);

    tagMenuListEl.innerHTML = '';
    for (const field of availableFields) {
      const opt = document.createElement('option');
      opt.value = `{${field}}`;
      opt.textContent = field;
      varSelectEl.appendChild(opt);

      const menuBtn = document.createElement('button');
      menuBtn.type = 'button';
      menuBtn.className = 'item';
      menuBtn.textContent = field;
      menuBtn.addEventListener('click', () => {
        insertContentAtBody(composeDialog, `{${field}}`, { replaceTrailingBrace: true });
        hideTagMenu();
      });
      tagMenuListEl.appendChild(menuBtn);
    }

    const help = document.createElement('div');
    help.className = 'help-foot';
    help.title = 'Fallback syntax example: {first_name|there}';
    help.textContent = '? Fallback: {field|default}';
    tagMenuListEl.appendChild(help);
  };

  const applyListPayload = (payload: AttachedListPayload, showCollapseToast = true) => {
    attachedList = payload.list;
    attachedEmails = payload.recipientEmails;
    availableFields =
      payload.fields.length > 0 ? payload.fields : ['email', 'first_name', 'last_name', 'company'];

    toSheetLabelEl.textContent = `${payload.list.name} (${payload.list.contact_count})`;
    setGmailToInput(composeDialog, payload.aliasAddress);
    setNativeSendCollapsed(composeDialog, true);
    refreshVariableControls();
    setStatus(`${payload.list.contact_count} recipients attached`, 'ok');

    if (showCollapseToast) {
      showGmailSnackbar(
        [
          "We've collapsed the Send button to prevent you from making a dastardly mistake!",
          `The TO field is set to: ${payload.aliasAddress} and represents your list (${payload.list.name}).`,
        ],
        {
          actions: [
            {
              label: 'Expand address',
              onClick: () => {
                if (attachedEmails.length > 0) {
                  setGmailToInput(composeDialog, attachedEmails.join(', '));
                }
              },
            },
            {
              label: 'Download addresses',
              onClick: () => {
                triggerDownloadCsv(
                  `${payload.list.name.replace(/[^a-z0-9-_]+/gi, '_')}-addresses.csv`,
                  attachedEmails
                );
              },
            },
          ],
        }
      );
    }
  };

  const initialPending = consumePendingListAttachment();
  if (initialPending) {
    window.setTimeout(() => applyListPayload(initialPending, true), 250);
  }

  composeDialog.addEventListener(ATTACH_EVENT_NAME, (ev) => {
    const customEv = ev as CustomEvent<AttachedListPayload>;
    if (customEv.detail) {
      applyListPayload(customEv.detail, true);
    }
  });

  toSheetBtn.addEventListener('click', () => {
    void openConnectListModal((payload) => applyListPayload(payload, true));
  });

  let hasRenderedMultisend = false;
  const knownMultisendKeys = new Set<string>();

  const renderMultisendBox = () => {
    const prevSelected = new Set<string>();
    for (const cb of multisendBox.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')) {
      if (cb.checked) prevSelected.add(`${cb.dataset.kind ?? 'gmail'}:${cb.value}`);
    }

    multisendBox.innerHTML = '';

    const senderItems: Array<{ kind: 'gmail' | 'profile'; id: string; label: string }> = [
      ...connectedAccounts.map((acc) => ({
        kind: 'gmail' as const,
        id: acc.id,
        label: `${acc.email} (Gmail)`,
      })),
      ...sendingProfiles.map((prof) => ({
        kind: 'profile' as const,
        id: prof.id,
        label: `${prof.sender_email} (${prof.provider_type.toUpperCase()}: ${prof.name})`,
      })),
    ];

    if (senderItems.length === 0) {
      const emptyEl = document.createElement('div');
      emptyEl.style.fontSize = '11px';
      emptyEl.style.color = '#5f6368';
      emptyEl.textContent = 'No sending accounts connected yet. Add Gmail or SMTP below.';
      multisendBox.appendChild(emptyEl);
    } else {
      for (const item of senderItems) {
        const key = `${item.kind}:${item.id}`;
        const isNew = !hasRenderedMultisend || !knownMultisendKeys.has(key);
        knownMultisendKeys.add(key);

        const lbl = document.createElement('label');
        lbl.className = 'row';
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.dataset.kind = item.kind;
        cb.value = item.id;
        cb.checked = isNew ? true : prevSelected.has(key);
        lbl.append(cb, document.createTextNode(item.label));
        multisendBox.appendChild(lbl);
      }
    }
    hasRenderedMultisend = true;

    const actionRow = document.createElement('div');
    actionRow.className = 'row';
    actionRow.style.marginTop = '4px';

    const addGmailBtn = document.createElement('button');
    addGmailBtn.type = 'button';
    addGmailBtn.className = 'btn';
    addGmailBtn.textContent = '+ Add Gmail Sender';

    const addSmtpBtn = document.createElement('button');
    addSmtpBtn.type = 'button';
    addSmtpBtn.className = 'btn';
    addSmtpBtn.textContent = '+ Add SMTP Sender';

    const msgEl = document.createElement('div');
    msgEl.style.fontSize = '11px';
    msgEl.style.color = '#5f6368';

    const smtpForm = document.createElement('div');
    smtpForm.className = 'sub-box hidden';
    smtpForm.style.marginTop = '4px';

    const mkField = (placeholder: string, type = 'text', value = '') => {
      const inp = document.createElement('input');
      inp.className = 'field';
      inp.type = type;
      inp.placeholder = placeholder;
      if (value) inp.value = value;
      return inp;
    };

    const nameIn = mkField('Sender Label (e.g. Sales SMTP)');
    const emailIn = mkField('From Email (e.g. sales@domain.com)', 'email');
    const hostPortRow = document.createElement('div');
    hostPortRow.className = 'row';
    const hostIn = mkField('SMTP Host (e.g. smtp.gmail.com)');
    hostIn.style.flex = '1';
    const portIn = mkField('Port', 'number', '587');
    portIn.style.width = '72px';
    hostPortRow.append(hostIn, portIn);
    const userIn = mkField('SMTP Username');
    const passIn = mkField('SMTP Password / App Password', 'password');

    const smtpBtns = document.createElement('div');
    smtpBtns.className = 'row';
    const saveSmtpBtn = document.createElement('button');
    saveSmtpBtn.type = 'button';
    saveSmtpBtn.className = 'btn blue';
    saveSmtpBtn.textContent = 'Save SMTP Sender';
    const cancelSmtpBtn = document.createElement('button');
    cancelSmtpBtn.type = 'button';
    cancelSmtpBtn.className = 'btn';
    cancelSmtpBtn.textContent = 'Cancel';
    smtpBtns.append(saveSmtpBtn, cancelSmtpBtn);
    smtpForm.append(nameIn, emailIn, hostPortRow, userIn, passIn, smtpBtns);

    addGmailBtn.addEventListener('click', async () => {
      addGmailBtn.disabled = true;
      addGmailBtn.textContent = 'Connecting...';
      msgEl.style.color = '#5f6368';
      msgEl.textContent = 'Complete Google sign-in in the new tab to link this Gmail sender.';
      const res = await linkGoogleSender(true);
      addGmailBtn.disabled = false;
      addGmailBtn.textContent = '+ Add Gmail Sender';
      if (!res.ok) {
        msgEl.style.color = '#c5221f';
        msgEl.textContent = res.error ?? 'Failed to link Gmail sender.';
        return;
      }
      multisendChk.checked = true;
      multisendBox.classList.remove('hidden');
      persistPrefs();
      await refreshAccountAndLists();
      setStatus('Linked Gmail sender for MultiSend.');
    });

    addSmtpBtn.addEventListener('click', () => {
      smtpForm.classList.toggle('hidden');
      msgEl.textContent = '';
    });
    cancelSmtpBtn.addEventListener('click', () => {
      smtpForm.classList.add('hidden');
    });

    saveSmtpBtn.addEventListener('click', async () => {
      const name = nameIn.value.trim() || emailIn.value.trim();
      const sender_email = emailIn.value.trim();
      const host = hostIn.value.trim();
      const port = Number(portIn.value) || 587;
      const username = userIn.value.trim() || sender_email;
      const password = passIn.value;
      if (!sender_email || !host || !password) {
        msgEl.style.color = '#c5221f';
        msgEl.textContent = 'From Email, SMTP Host, and Password are required.';
        return;
      }
      saveSmtpBtn.disabled = true;
      saveSmtpBtn.textContent = 'Saving...';
      const res = await createSmtpProvider({
        name,
        sender_email,
        host,
        port,
        username,
        password,
      });
      saveSmtpBtn.disabled = false;
      saveSmtpBtn.textContent = 'Save SMTP Sender';
      if (!res.ok) {
        msgEl.style.color = '#c5221f';
        msgEl.textContent = res.error ?? 'Failed to add SMTP sender.';
        return;
      }
      smtpForm.classList.add('hidden');
      multisendChk.checked = true;
      multisendBox.classList.remove('hidden');
      persistPrefs();
      await refreshAccountAndLists();
      setStatus(`Added SMTP sender ${sender_email}`);
    });

    actionRow.append(addGmailBtn, addSmtpBtn);
    multisendBox.append(actionRow, msgEl, smtpForm);
  };

  const refreshAccountAndLists = async () => {
    const [authRes, tplRes, campRes, provRes] = await Promise.all([
      getAuthState(),
      listSavedTemplates(),
      listCampaigns(),
      listSendingProfiles(),
    ]);

    connectedAccounts = authRes.ok
      ? (authRes.data?.googleAccounts ?? []).filter((acc) => acc.is_connected)
      : [];

    if (connectedAccounts.length > 0) {
      activeAccountId = connectedAccounts[0].id;
      if (testEmails.length === 0) {
        testEmails.push(connectedAccounts[0].email);
        renderTestChips();
      }
      accountBoxEl.innerHTML = '';
      accountBoxEl.textContent = `Account: ${connectedAccounts[0].email} `;
      const reBtn = document.createElement('button');
      reBtn.type = 'button';
      reBtn.className = 'link-btn';
      reBtn.textContent = '(Reconnect)';
      reBtn.addEventListener(
        'click',
        () => void openConnectGoogleModal({ onConnected: () => void refreshAccountAndLists() })
      );
      accountBoxEl.appendChild(reBtn);
    } else {
      activeAccountId = undefined;
      accountBoxEl.innerHTML = '';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn blue';
      btn.textContent = 'Sign up with Google';
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        const res = await startGoogleOAuth(true);
        btn.disabled = false;
        if (res.ok) await refreshAccountAndLists();
      });
      accountBoxEl.appendChild(btn);
    }

    // Populate Templates dropdown with BOTH Past Campaigns & Saved Templates
    pastCampaigns = campRes.ok && campRes.data ? campRes.data : [];
    savedTemplates = tplRes.ok && tplRes.data ? tplRes.data : [];
    templateSelectEl.innerHTML = '<option value="">Select Past Email</option>';
    for (const c of pastCampaigns) {
      if (!c.subject_template && !c.html_body_template) continue;
      const opt = document.createElement('option');
      opt.value = `camp:${c.id}`;
      opt.textContent = `${c.name} (${c.stats.total_recipients} recipients)`;
      templateSelectEl.appendChild(opt);
    }
    for (const tpl of savedTemplates) {
      const opt = document.createElement('option');
      opt.value = `tpl:${tpl.id}`;
      opt.textContent = `[Template] ${tpl.name}`;
      templateSelectEl.appendChild(opt);
    }

    // Populate Suppression past campaigns checklist
    suppCampaignsEl.innerHTML = '';
    for (const c of pastCampaigns.slice(0, 20)) {
      const lbl = document.createElement('label');
      lbl.className = 'row';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = c.id;
      lbl.append(cb, document.createTextNode(`${c.name} (${c.stats.total_recipients})`));
      suppCampaignsEl.appendChild(lbl);
    }

    // Show Sending Server selector only if SMTP/SES profiles are configured
    sendingProfiles = provRes.ok && provRes.data ? provRes.data.filter((p) => p.is_active) : [];
    providerSelectEl.innerHTML = '<option value="gmail">Gmail API</option>';
    for (const p of sendingProfiles) {
      const opt = document.createElement('option');
      opt.value = `${p.provider_type}:${p.id}`;
      opt.textContent = `${p.provider_type.toUpperCase()}: ${p.name} (${p.sender_email})`;
      providerSelectEl.appendChild(opt);
    }
    serverRowEl.style.display = sendingProfiles.length > 0 ? 'flex' : 'none';
    renderMultisendBox();
  };

  // Top Purple Tools (`Spam Solver`, `Link Checker`, `Email Analyzer`)
  const showToolHtml = (builder: (container: HTMLElement) => void) => {
    toolOutputEl.classList.remove('hidden');
    toolOutputEl.innerHTML = '';
    builder(toolOutputEl);
  };

  spamToolBtn.addEventListener('click', async () => {
    const snap = readComposeFields(composeDialog);
    showToolHtml((el) => {
      el.textContent = 'Running Spam Solver...';
    });
    const res = await analyzeTemplate(snap.subject, snap.htmlBody);
    if (!res.ok || !res.data) {
      showToolHtml((el) => {
        el.textContent = res.error ?? 'Spam Solver failed.';
      });
      return;
    }
    const data = res.data;
    showToolHtml((el) => {
      const hdr = document.createElement('div');
      hdr.style.fontWeight = '700';
      hdr.textContent = `Spam Solver Grade: ${data.grade} (Risk Score: ${data.spam_score}/100 • ${data.word_count} words)`;
      el.appendChild(hdr);
      for (const w of data.warnings) {
        const d = document.createElement('div');
        d.style.color = '#c5221f';
        d.textContent = `• ${w}`;
        el.appendChild(d);
      }
      for (const r of data.recommendations) {
        const d = document.createElement('div');
        d.style.color = '#1a73e8';
        d.textContent = `• ${r}`;
        el.appendChild(d);
      }
      if (data.warnings.length === 0) {
        const ok = document.createElement('div');
        ok.style.color = '#137333';
        ok.textContent = 'Inbox readiness looks clean! No spam triggers found.';
        el.appendChild(ok);
      }
    });
  });

  linkToolBtn.addEventListener('click', async () => {
    const snap = readComposeFields(composeDialog);
    showToolHtml((el) => {
      el.textContent = 'Checking links...';
    });
    const res = await analyzeTemplate(snap.subject, snap.htmlBody);
    if (!res.ok || !res.data) {
      showToolHtml((el) => {
        el.textContent = res.error ?? 'Link Checker failed.';
      });
      return;
    }
    const links = res.data.links;
    showToolHtml((el) => {
      const hdr = document.createElement('div');
      hdr.style.fontWeight = '700';
      hdr.textContent = `Link Checker: ${links.length} link(s) found`;
      el.appendChild(hdr);
      if (links.length === 0) {
        const p = document.createElement('div');
        p.textContent = 'No <a href="..."> links in body yet (plain URLs are auto-tracked on send).';
        el.appendChild(p);
        return;
      }
      for (const l of links) {
        const row = document.createElement('div');
        row.style.color = l.valid ? '#137333' : '#c5221f';
        row.textContent = `${l.valid ? '✓' : '✗'} ${l.url} (${l.note})`;
        el.appendChild(row);
      }
    });
  });

  analyzerToolBtn.addEventListener('click', async () => {
    showToolHtml((el) => {
      el.textContent = 'Running Email Analyzer...';
    });
    const [ovRes, mergeRes] = await Promise.all([
      getAnalyticsOverview(),
      attachedList
        ? previewMailMerge({
            contact_list_id: attachedList.id,
            subject_template: readComposeFields(composeDialog).subject || 'Hi {first_name|there}',
            html_body_template:
              readComposeFields(composeDialog).htmlBody || '<p>Hello {first_name|there}</p>',
            limit: 3,
          })
        : Promise.resolve(null),
    ]);

    showToolHtml((el) => {
      const hdr = document.createElement('div');
      hdr.style.fontWeight = '700';
      hdr.textContent = 'Email Analyzer & Tracking Diagnostics';
      el.appendChild(hdr);
      if (ovRes.ok && ovRes.data) {
        const line = document.createElement('div');
        line.style.color = ovRes.data.is_local_tracking_url ? '#b06000' : '#137333';
        line.textContent = ovRes.data.is_local_tracking_url
          ? `Tracking Domain: ${ovRes.data.public_base_url} (Local — use HTTPS tunnel for live Gmail Opens)`
          : `Tracking Domain: ${ovRes.data.public_base_url} (Public OK)`;
        el.appendChild(line);
      }
      if (mergeRes && mergeRes.ok && mergeRes.data) {
        for (const item of mergeRes.data.previews) {
          const card = document.createElement('div');
          card.style.padding = '5px';
          card.style.marginTop = '4px';
          card.style.background = '#fff';
          card.style.border = '1px solid #dadce0';
          card.style.borderRadius = '4px';
          const sub = document.createElement('div');
          sub.style.fontWeight = '600';
          sub.textContent = `${item.email} — ${item.rendered_subject}`;
          const snip = document.createElement('div');
          snip.style.color = '#5f6368';
          snip.textContent = item.rendered_html.replace(/<[^>]+>/g, ' ').trim();
          card.append(sub, snip);
          el.appendChild(card);
        }
      } else {
        const note = document.createElement('div');
        note.style.color = '#5f6368';
        note.textContent = 'Connect a Google Sheet / List to preview personalized emails.';
        el.appendChild(note);
      }
    });
  });

  // Templates & HTML toggle
  templateSelectEl.addEventListener('change', () => {
    const val = templateSelectEl.value;
    if (!val) return;
    if (val.startsWith('camp:')) {
      const camp = pastCampaigns.find((c) => c.id === val.slice(5));
      if (camp) {
        if (camp.subject_template) setSubjectValue(composeDialog, camp.subject_template);
        if (camp.html_body_template) setBodyHtml(composeDialog, camp.html_body_template);
        setStatus(`Loaded campaign: ${camp.name}`, 'ok');
      }
    } else if (val.startsWith('tpl:')) {
      const tpl = savedTemplates.find((t) => t.id === val.slice(4));
      if (tpl) {
        setSubjectValue(composeDialog, tpl.subject_template);
        setBodyHtml(composeDialog, tpl.html_body_template);
        setStatus(`Loaded template: ${tpl.name}`, 'ok');
      }
    }
  });

  toggleHtmlBtn.addEventListener('click', () => {
    const opening = htmlEditorBox.classList.contains('hidden');
    if (opening) {
      htmlSourceEl.value = getBodyElement(composeDialog)?.innerHTML ?? '';
    }
    htmlEditorBox.classList.toggle('hidden');
  });
  cancelHtmlBtn.addEventListener('click', () => htmlEditorBox.classList.add('hidden'));
  applyHtmlBtn.addEventListener('click', () => {
    setBodyHtml(composeDialog, htmlSourceEl.value);
    htmlEditorBox.classList.add('hidden');
    setStatus('HTML applied', 'ok');
  });

  // Personalize controls (`{Tag}` auto-copy + Unsubscribe Link)
  varSelectEl.addEventListener('change', async () => {
    if (!varSelectEl.value) return;
    const tag = varSelectEl.value;
    insertContentAtBody(composeDialog, tag);
    try {
      await navigator.clipboard.writeText(tag);
      setStatus(`Inserted & copied ${tag}`, 'ok');
    } catch {
      setStatus(`Inserted ${tag}`, 'ok');
    }
    varSelectEl.value = '';
  });

  insertUnsubBtn.addEventListener('click', () => {
    insertContentAtBody(
      composeDialog,
      ' <a href="{unsubscribe_url}">Unsubscribe</a>',
      { asHtml: true }
    );
    setStatus('Inserted Unsubscribe Link', 'ok');
  });

  copyUnsubBtn.addEventListener('click', async () => {
    const tag = varSelectEl.value || '{unsubscribe_url}';
    try {
      await navigator.clipboard.writeText(tag);
      setStatus(`Copied ${tag}`, 'ok');
    } catch {
      setStatus(tag);
    }
  });

  // Send Test | ▾ (supports multi-chips, Draft test, and Send all stages)
  sendTestBtn.addEventListener('click', async () => {
    commitTypedTestEmails();
    const snap = readComposeFields(composeDialog);
    const targets = testEmails.length > 0 ? testEmails : snap.toRaw ? [snap.toRaw] : [];
    if (targets.length === 0) {
      setStatus('Enter a test email address', 'err');
      return;
    }

    sendTestBtn.disabled = true;
    setStatus(testActionMode === 'draft' ? 'Creating test draft...' : 'Sending test...');
    let okCount = 0;
    let lastError = '';

    for (const to of targets) {
      const res = await sendTestEmail({
        google_account_id: activeAccountId,
        contact_list_id: attachedList?.id,
        to_email: to,
        subject: snap.subject || 'QuillPilot Test Campaign',
        html_body: snap.htmlBody || '<p>Test email from QuillPilot.</p>',
        text_body: snap.textBody || undefined,
        reply_to: replyToEl.value.trim() || undefined,
        action_mode: testActionMode,
      });
      if (res.ok) {
        okCount += 1;
        if (sendAllStagesOnTest) {
          const enabledStages = followups.filter((f) => f.enabled);
          for (let i = 0; i < enabledStages.length; i += 1) {
            const st = enabledStages[i];
            const fRes = await sendTestEmail({
              google_account_id: activeAccountId,
              contact_list_id: attachedList?.id,
              to_email: to,
              subject: st.subject || `Re: ${snap.subject || 'QuillPilot Test Campaign'} (Stage ${i + 1})`,
              html_body: st.htmlBody,
              reply_to: replyToEl.value.trim() || undefined,
              action_mode: testActionMode,
            });
            if (fRes.ok) okCount += 1;
          }
        }
      } else {
        lastError = res.error ?? 'Test failed';
      }
    }

    sendTestBtn.disabled = false;
    if (okCount > 0) {
      setStatus(
        testActionMode === 'draft' ? `Created ${okCount} test draft(s)!` : `Sent ${okCount} test(s)!`,
        'ok'
      );
    } else {
      setStatus(lastError || 'Test failed', 'err');
    }
  });

  // Settings Box Toggle
  arrowBtn.addEventListener('click', async () => {
    const opening = settingsBox.classList.contains('hidden');
    settingsBox.classList.toggle('hidden');
    arrowBtn.textContent = opening ? '▲' : '▾';
    hideTagMenu();
    testMenuEl.classList.add('hidden');
    if (opening) {
      await refreshAccountAndLists();
    }
  });
  closeSettingsBtn.addEventListener('click', () => {
    settingsBox.classList.add('hidden');
    arrowBtn.textContent = '▾';
  });

  // Caret-anchored `{` Autocomplete inside Gmail body
  const bodyEl = getBodyElement(composeDialog);
  bodyEl?.addEventListener('keyup', (ev) => {
    if (ev.key === '{') {
      refreshVariableControls();
      const rect = getCaretClientRect(composeDialog);
      if (rect) {
        const left = Math.min(window.innerWidth - 220, Math.max(12, rect.left));
        const top = Math.min(window.innerHeight - 220, Math.max(12, rect.bottom + 4));
        tagHost.style.left = `${left}px`;
        tagHost.style.top = `${top}px`;
      }
      tagHost.style.display = 'block';
    } else if (ev.key === 'Escape' || ev.key === ' ' || ev.key === '}') {
      hideTagMenu();
    }
  });
  bodyEl?.addEventListener('blur', () => {
    window.setTimeout(hideTagMenu, 220);
  });

  // Main Red `QuillPilot` Action Button
  let sendInFlight = false;
  sendCampaignBtn.addEventListener('click', async () => {
    if (sendInFlight) return;
    sendInFlight = true;
    sendCampaignBtn.disabled = true;
    try {
      await refreshAccountAndLists();
      if (!activeAccountId) {
        await openConnectGoogleModal({ onConnected: () => void refreshAccountAndLists() });
        return;
      }

      const snap = readComposeFields(composeDialog);

      if (!attachedList) {
        if (snap.toEmails.length > 0) {
          setStatus('Preparing recipients...');
          const csvRes = await importCsvContacts(
            'compose-to.csv',
            ['email', ...snap.toEmails].join('\n'),
            `Compose To (${snap.toEmails.length}) - ${new Date().toLocaleTimeString()}`
          );
          if (!csvRes.ok || !csvRes.data) {
            setStatus(csvRes.error ?? 'Failed to use To recipients', 'err');
            return;
          }
          attachedList = csvRes.data.contact_list;
          attachedEmails = snap.toEmails;
        } else {
          void openConnectListModal((payload) => applyListPayload(payload, true));
          return;
        }
      }

      if (!snap.subject || !snap.htmlBody) {
        setStatus('Write Subject & Body first', 'err');
        return;
      }

      if (timePresetEl.value === 'custom' && !scheduleAtEl.value) {
        setStatus('Pick a scheduled date & time first', 'err');
        return;
      }

      const providerVal = providerSelectEl.value || 'gmail';
      let providerType: 'gmail' | 'smtp' | 'ses' = 'gmail';
      let sendingProfileId: string | undefined;
      if (providerVal.includes(':')) {
        const [ptype, pid] = providerVal.split(':', 2);
        providerType = ptype as 'smtp' | 'ses';
        sendingProfileId = pid;
      }

      const scheduledIso = resolveScheduledIso(timePresetEl.value, scheduleAtEl.value);
      const actionMode = modeDraftsEl.checked ? 'drafts' : 'send';

      // Build enabled Auto Follow-up stages (+ optional Triggered stage)
      const activeFollowups = followups.filter((f) => f.enabled);
      const mappedFollowups: FollowupStepInput[] = activeFollowups.map((f, idx) => ({
        step_number: idx + 1,
        delay_hours: f.delayUnit === 'days' ? f.delayValue * 24 : f.delayValue,
        subject_template: f.threadMode === 'new' && f.subject.trim() ? f.subject.trim() : undefined,
        html_body_template: f.htmlBody,
        stop_on_reply: f.condition !== 'everyone',
        stop_on_bounce: true,
        stop_on_unsubscribe: true,
        stop_on_open: f.condition === 'no_open',
        stop_on_click: f.condition === 'no_click',
        send_to_everyone: f.condition === 'everyone',
        new_thread: f.threadMode === 'new',
      }));

      if (triggerChk.checked && triggerBodyEl.value.trim()) {
        mappedFollowups.push({
          step_number: mappedFollowups.length + 1,
          delay_hours: 0,
          html_body_template: triggerBodyEl.value.trim(),
          stop_on_reply: true,
          stop_on_bounce: true,
          stop_on_unsubscribe: true,
          stop_on_open: false,
          stop_on_click: false,
          send_to_everyone: false,
          new_thread: false,
        });
      }

      const delays = parseMinGapMinutes(minGapMinutesEl.value);
      const suppCampaignIds = Array.from(
        suppCampaignsEl.querySelectorAll<HTMLInputElement>('input[type="checkbox"]:checked')
      ).map((cb) => cb.value);
      const suppDomains = suppDomainsEl.value
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const suppDaysNum = Number(suppDaysEl.value);
      const checkedMultisend = multisendChk.checked
        ? Array.from(
            multisendBox.querySelectorAll<HTMLInputElement>('input[type="checkbox"]:checked')
          )
        : [];
      const multisendAccountIds = checkedMultisend
        .filter((cb) => cb.dataset.kind !== 'profile')
        .map((cb) => cb.value);
      const multisendProfileIds = checkedMultisend
        .filter((cb) => cb.dataset.kind === 'profile')
        .map((cb) => cb.value);

      const advancedSettings: Record<string, unknown> = {
        skip_holidays: skipHolidaysEl.checked,
        allowed_days: specificDaysChk.checked
          ? dayPillBtns.filter((b) => b.classList.contains('on')).map((b) => Number(b.dataset.day))
          : [],
        repeat_every: repeatEnabledEl.checked ? Math.max(1, Number(repeatEveryEl.value) || 1) : 0,
        repeat_unit: repeatUnitEl.value,
        multisend_account_ids: multisendAccountIds,
        multisend_profile_ids: multisendProfileIds,
        ab_test_enabled: abChk.checked,
        ab_subject_b: abSubjectBEl.value.trim() || undefined,
        ab_split_pct: Math.max(10, Math.min(90, Number(abSplitEl.value) || 50)),
        suppression_campaign_ids: suppCampaignIds,
        suppression_domains: suppDomains,
        suppression_days: suppDaysNum > 0 ? suppDaysNum : undefined,
      };

      setStatus(actionMode === 'drafts' ? 'Creating Drafts...' : 'Launching...');

      const res = await createCampaign({
        name: (campaignNameEl.value.trim() || snap.subject).slice(0, 80),
        provider_type: providerType,
        google_account_id: providerType === 'gmail' ? activeAccountId : undefined,
        sending_profile_id: sendingProfileId,
        contact_list_id: attachedList.id,
        subject_template: snap.subject,
        html_body_template: snap.htmlBody,
        text_body_template: snap.textBody || undefined,
        scheduled_at: scheduledIso,
        start_now: !scheduledIso,
        action_mode: actionMode,
        track_opens: trackOpensEl.checked,
        track_clicks: trackClicksEl.checked,
        reply_to: replyToEl.value.trim() || undefined,
        preview_text: previewTextEl.value.trim() || undefined,
        send_as_replies: sendAsRepliesEl.checked,
        verify_emails: verifyChk.checked,
        advanced_settings: advancedSettings,
        daily_limit: 500,
        delay_min_seconds: delays.min,
        delay_max_seconds: delays.max,
        followups: mappedFollowups,
      });

      if (res.ok && res.data) {
        settingsBox.classList.add('hidden');
        arrowBtn.textContent = '▾';
        const count = res.data.stats.total_recipients;
        const shortCid = res.data.id.slice(0, 8);
        let msg = `You did it! QuillPilot has processed your mass email for ${count} recipient(s).`;
        if (scheduledIso) {
          msg = `Scheduled! Your QuillPilot campaign for ${count} recipient(s) will send at the scheduled time.`;
        } else if (actionMode === 'drafts') {
          msg = `Done! QuillPilot is creating ${count} personalized draft(s) in your Gmail Drafts folder.`;
        }
        setStatus('Sent!', 'ok');
        showGmailSnackbar(
          [msg, `For your reference, this is campaign ID ${shortCid} (${res.data.id}).`],
          { autoHideMs: 12000 }
        );
      } else {
        setStatus(res.error ?? 'Campaign launch failed', 'err');
      }
    } finally {
      sendInFlight = false;
      sendCampaignBtn.disabled = false;
    }
  });

  refreshVariableControls();
  shadow.append(style, wrapper);

  const gmailSendCell =
    sendRow.querySelector<HTMLElement>('td.gU.Up') ??
    sendRow.querySelector<HTMLElement>('div[role="button"][aria-label^="Send"]')?.closest('td');
  if (gmailSendCell?.parentElement) {
    const td = document.createElement('td');
    td.style.verticalAlign = 'middle';
    td.appendChild(host);
    gmailSendCell.insertAdjacentElement('afterend', td);
  } else {
    sendRow.insertAdjacentElement('afterbegin', host);
  }
}
