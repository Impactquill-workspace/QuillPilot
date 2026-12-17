import type { ContactListSummary } from '../shared/types';

export interface AttachedListPayload {
  list: ContactListSummary;
  fields: string[];
  recipientEmails: string[];
  aliasAddress: string;
}

export const ATTACH_EVENT_NAME = 'quillpilot-attach-list';

let pendingAttachment: AttachedListPayload | null = null;

export function buildAliasAddress(list: ContactListSummary): string {
  const shortId = list.id.replace(/[^a-zA-Z0-9]/g, '').slice(0, 8).toLowerCase() || 'list';
  return `${list.contact_count}-recipients-${shortId}@quillpilot.local`;
}

export function setPendingListAttachment(payload: AttachedListPayload): void {
  pendingAttachment = payload;
}

export function consumePendingListAttachment(): AttachedListPayload | null {
  const current = pendingAttachment;
  pendingAttachment = null;
  return current;
}

export function clearPendingListAttachment(): void {
  pendingAttachment = null;
}

const SNACKBAR_HOST_ID = 'quillpilot-snackbar-host';

export interface SnackbarAction {
  label: string;
  onClick: () => void;
}

/**
 * Show QuillPilot/Gmail-style bottom-left dark snackbar notification.
 */
export function showGmailSnackbar(
  lines: string[],
  options: { actions?: SnackbarAction[]; autoHideMs?: number } = {}
): void {
  document.getElementById(SNACKBAR_HOST_ID)?.remove();

  const host = document.createElement('div');
  host.id = SNACKBAR_HOST_ID;
  host.style.position = 'fixed';
  host.style.left = '20px';
  host.style.bottom = '20px';
  host.style.zIndex = '999998';

  const shadow = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = `
    .toast {
      width: 520px;
      max-width: calc(100vw - 40px);
      background: #202124;
      color: #e8eaed;
      border-radius: 6px;
      padding: 16px 18px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
      font-family: Roboto, Arial, sans-serif;
      font-size: 13px;
      line-height: 1.45;
      box-sizing: border-box;
    }
    .top {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
    }
    .lines p {
      margin: 0 0 8px 0;
    }
    .lines p:last-child {
      margin-bottom: 0;
    }
    .close {
      border: none;
      background: transparent;
      color: #9aa0a6;
      font-size: 20px;
      line-height: 1;
      cursor: pointer;
      padding: 0 2px;
    }
    .close:hover { color: #ffffff; }
    .actions {
      display: flex;
      gap: 10px;
      margin-top: 12px;
      flex-wrap: wrap;
    }
    .act-btn {
      border: none;
      border-radius: 4px;
      background: #1a73e8;
      color: #ffffff;
      padding: 8px 16px;
      font-size: 13px;
      font-weight: 500;
      cursor: pointer;
    }
    .act-btn:hover { background: #1765cc; }
  `;

  const box = document.createElement('div');
  box.className = 'toast';

  const top = document.createElement('div');
  top.className = 'top';

  const linesWrap = document.createElement('div');
  linesWrap.className = 'lines';
  for (const line of lines) {
    const p = document.createElement('p');
    p.textContent = line;
    linesWrap.appendChild(p);
  }

  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'close';
  closeBtn.textContent = '×';
  closeBtn.addEventListener('click', () => host.remove());

  top.append(linesWrap, closeBtn);
  box.appendChild(top);

  if (options.actions && options.actions.length > 0) {
    const actionsRow = document.createElement('div');
    actionsRow.className = 'actions';
    for (const act of options.actions) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'act-btn';
      btn.textContent = act.label;
      btn.addEventListener('click', () => act.onClick());
      actionsRow.appendChild(btn);
    }
    box.appendChild(actionsRow);
  }

  shadow.append(style, box);
  document.body.appendChild(host);

  if (options.autoHideMs && options.autoHideMs > 0) {
    window.setTimeout(() => {
      if (document.body.contains(host)) host.remove();
    }, options.autoHideMs);
  }
}

/**
 * Populate Gmail's native To input field with a QuillPilot alias token or expanded emails.
 */
export function setGmailToInput(composeDialog: HTMLElement, addressText: string): boolean {
  const toInput =
    composeDialog.querySelector<HTMLInputElement>('input[aria-label*="To"]') ??
    composeDialog.querySelector<HTMLInputElement>('input[peoplekit-id]') ??
    composeDialog.querySelector<HTMLTextAreaElement>('textarea[name="to"]');

  const existingChips = composeDialog.querySelectorAll<HTMLElement>(
    'div[role="option"][data-hovercard-id], span[email]'
  );
  // Clear previously injected quillpilot.local chips if any.
  existingChips.forEach((chip) => {
    const emailAttr = chip.getAttribute('email') || chip.getAttribute('data-hovercard-id') || '';
    if (emailAttr.endsWith('@quillpilot.local')) {
      const chipContainer = chip.closest('[role="listitem"]') ?? chip.parentElement ?? chip;
      const removeIcon = chipContainer.querySelector<HTMLElement>(
        '[aria-label*="Remove"], [role="button"]'
      );
      removeIcon?.click();
    }
  });

  if (!toInput) return false;

  toInput.focus();
  toInput.value = '';
  toInput.dispatchEvent(new Event('input', { bubbles: true }));
  toInput.value = addressText;
  toInput.dispatchEvent(new Event('input', { bubbles: true }));
  toInput.dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true })
  );
  toInput.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}

/**
 * Collapse or restore Gmail's native blue Send button so campaigns aren't accidentally sent via plain Gmail.
 */
export function setNativeSendCollapsed(composeDialog: HTMLElement, collapsed: boolean): void {
  const sendBtn = composeDialog.querySelector<HTMLElement>(
    'div[role="button"][aria-label^="Send"], div[role="button"][data-tooltip^="Send"]'
  );
  if (!sendBtn) return;

  const container = sendBtn.parentElement ?? sendBtn;
  if (collapsed) {
    sendBtn.setAttribute('data-quillpilot-collapsed', 'true');
    if (!sendBtn.hasAttribute('data-quillpilot-orig-text')) {
      sendBtn.setAttribute('data-quillpilot-orig-text', sendBtn.textContent ?? 'Send');
    }
    sendBtn.style.setProperty('width', '20px', 'important');
    sendBtn.style.setProperty('min-width', '20px', 'important');
    sendBtn.style.setProperty('max-width', '20px', 'important');
    sendBtn.style.setProperty('padding', '0', 'important');
    sendBtn.style.setProperty('overflow', 'hidden', 'important');
    sendBtn.style.setProperty('text-indent', '-9999px', 'important');
    sendBtn.style.setProperty('justify-content', 'center', 'important');
    sendBtn.title = 'Standard Gmail Send collapsed by QuillPilot to avoid accidental blasts';
    // Also hide secondary Gmail Schedule-send arrow beside it if present.
    const sib = container.querySelector<HTMLElement>('[aria-label*="More send options"]');
    if (sib) sib.style.display = 'none';
  } else {
    sendBtn.removeAttribute('data-quillpilot-collapsed');
    sendBtn.style.removeProperty('width');
    sendBtn.style.removeProperty('min-width');
    sendBtn.style.removeProperty('max-width');
    sendBtn.style.removeProperty('padding');
    sendBtn.style.removeProperty('overflow');
    sendBtn.style.removeProperty('text-indent');
    sendBtn.style.removeProperty('justify-content');
    sendBtn.title = '';
    const sib = container.querySelector<HTMLElement>('[aria-label*="More send options"]');
    if (sib) sib.style.display = '';
  }
}

export function triggerDownloadCsv(filename: string, emails: string[]): void {
  const csv = ['email', ...emails].join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/**
 * Trigger a single Gmail Compose click cleanly without double-firing.
 */
function dispatchSingleClick(el: HTMLElement): void {
  const opts: MouseEventInit = { bubbles: true, cancelable: true, view: window, button: 0 };
  el.dispatchEvent(new MouseEvent('mousedown', opts));
  el.dispatchEvent(new MouseEvent('mouseup', opts));
  el.dispatchEvent(new MouseEvent('click', opts));
}

function findVisibleComposeDialogs(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>('div[role="dialog"]')).filter((d) => {
    if (d.offsetParent === null) return false;
    const rect = d.getBoundingClientRect();
    if (rect.height < 180 || rect.width < 220) return false;
    return Boolean(
      d.querySelector('[g_editable="true"], [role="textbox"][contenteditable="true"]') &&
        d.querySelector('input[name="subjectbox"]')
    );
  });
}

let pendingComposeOpenTimer: number | null = null;

/**
 * Open a single Gmail Compose window if none is open yet, then dispatch the attachment payload.
 */
export function openComposeWithAttachment(payload: AttachedListPayload): void {
  const openDialogs = findVisibleComposeDialogs();

  if (openDialogs.length > 0) {
    const target = openDialogs[openDialogs.length - 1];
    target.dispatchEvent(new CustomEvent(ATTACH_EVENT_NAME, { detail: payload }));
    return;
  }

  setPendingListAttachment(payload);

  const composeTrigger =
    document.querySelector<HTMLElement>('div[gh="cm"]') ??
    document.querySelector<HTMLElement>('[role="button"][gh="cm"]') ??
    document.querySelector<HTMLElement>('.T-I.T-I-KE.L3');

  if (composeTrigger) {
    dispatchSingleClick(composeTrigger);
  } else {
    const baseHash = (window.location.hash || '#inbox').split('?')[0] || '#inbox';
    window.location.hash = `${baseHash}?compose=new`;
    return;
  }

  if (pendingComposeOpenTimer !== null) {
    window.clearTimeout(pendingComposeOpenTimer);
  }
  // Only fall back to hash navigation if no Compose dialog started rendering after 900ms.
  pendingComposeOpenTimer = window.setTimeout(() => {
    pendingComposeOpenTimer = null;
    const anyComposeDom = Array.from(document.querySelectorAll<HTMLElement>('div[role="dialog"]')).some(
      (d) => Boolean(d.querySelector('input[name="subjectbox"]'))
    );
    if (!anyComposeDom) {
      const baseHash = (window.location.hash || '#inbox').split('?')[0] || '#inbox';
      window.location.hash = `${baseHash}?compose=new`;
    }
  }, 900);
}
