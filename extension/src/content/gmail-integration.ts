import { injectComposeControls } from './compose-injector';
import { ensureGmailTopbar } from './gmail-topbar';

const COMPOSE_SELECTOR = 'div[role="dialog"]';

function scanGmailUI(): void {
  ensureGmailTopbar();

  const dialogs = document.querySelectorAll<HTMLElement>(COMPOSE_SELECTOR);
  for (const dialog of dialogs) {
    if (dialog.offsetParent === null) continue;
    const hasMessageBody = dialog.querySelector(
      '[g_editable="true"], [role="textbox"][contenteditable="true"]'
    );
    const hasSubjectBox = dialog.querySelector('input[name="subjectbox"]');
    if (hasMessageBody && hasSubjectBox) {
      injectComposeControls(dialog);
    }
  }
}

function initGmailObserver(): void {
  scanGmailUI();

  const observer = new MutationObserver(() => {
    scanGmailUI();
  });

  observer.observe(document.body, {
    childList: true,
    subtree: true,
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initGmailObserver);
} else {
  initGmailObserver();
}
