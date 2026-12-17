import {
  addFollowup,
  addSuppression,
  configureTrackingUrl,
  createSavedTemplate,
  createSmtpProvider,
  deleteContactList,
  deleteProvider,
  deleteSavedTemplate,
  deleteSuppression,
  exportPrivacyData,
  getAnalyticsOverview,
  getContactListDetail,
  listFollowups,
  listSavedTemplates,
  listSendingProfiles,
  listSuppression,
  listContactLists,
  syncMailbox,
} from '../shared/api';
import type { CampaignSummary } from '../shared/types';

function esc(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export type AccordionSectionKey =
  | 'tracking'
  | 'providers'
  | 'unsubscribes'
  | 'bounces'
  | 'lists'
  | 'templates'
  | 'followups'
  | 'privacy';

const SECTIONS: Array<{ key: AccordionSectionKey; label: string; icon: string }> = [
  { key: 'tracking', label: 'Tracking', icon: '&#10003;&#10003;' },
  { key: 'providers', label: 'SMTP Servers', icon: '&#128451;' },
  { key: 'unsubscribes', label: 'Unsubscribes', icon: '&#128100;&times;' },
  { key: 'bounces', label: 'Bounces', icon: '&#128737;' },
  { key: 'lists', label: 'Email Lists', icon: '&#128203;' },
  { key: 'templates', label: 'Templates', icon: '&#128196;' },
  { key: 'followups', label: 'Auto Follow-ups', icon: '&#8618;' },
  { key: 'privacy', label: 'Privacy & Account', icon: '&#128274;' },
];

export const GMAIL_SETTINGS_DRAWER_CSS = `
  .qp-drawer-backdrop {
    position: absolute;
    inset: 0;
    background: rgba(15, 17, 26, 0.32);
    z-index: 30;
    display: none;
  }
  .qp-drawer-backdrop.open {
    display: flex;
  }
  .qp-drawer {
    width: 345px;
    max-width: 90%;
    height: 100%;
    background: #48366d;
    color: #ffffff;
    display: flex;
    flex-direction: column;
    padding: 16px 14px;
    box-sizing: border-box;
    box-shadow: 6px 0 24px rgba(0, 0, 0, 0.28);
    overflow-y: auto;
    gap: 9px;
  }
  .qp-drawer-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
  }
  .qp-drawer-close {
    width: 34px;
    height: 34px;
    border-radius: 50%;
    border: none;
    background: #ffffff;
    color: #48366d;
    font-size: 20px;
    font-weight: 800;
    cursor: pointer;
    line-height: 1;
  }
  .qp-acc-card {
    background: #ffffff;
    color: #202124;
    border-radius: 6px;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.14);
    overflow: hidden;
  }
  .qp-acc-trigger {
    width: 100%;
    border: none;
    background: #ffffff;
    color: #202124;
    padding: 13px 15px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    text-align: left;
  }
  .qp-acc-trigger:hover {
    background: #f8f9fa;
  }
  .qp-acc-body {
    display: none;
    padding: 10px 14px 12px;
    border-top: 1px solid #eceff1;
    background: #fafafa;
    font-size: 12px;
    color: #202124;
  }
  .qp-acc-card.expanded .qp-acc-body {
    display: block;
  }
  .acc-item-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 6px;
    padding: 5px 0;
    border-bottom: 1px solid #eceff1;
    font-size: 11px;
  }
  .acc-mini-input {
    width: 100%;
    padding: 5px 7px;
    border: 1px solid #dadce0;
    border-radius: 4px;
    font-size: 12px;
    box-sizing: border-box;
    margin-bottom: 6px;
  }
  .acc-mini-btn {
    border: none;
    background: #1a73e8;
    color: #fff;
    border-radius: 4px;
    padding: 5px 9px;
    font-size: 11px;
    font-weight: 600;
    cursor: pointer;
  }
  .acc-mini-btn.danger {
    background: #c5221f;
  }
  .acc-mini-btn.secondary {
    background: #ffffff;
    color: #3c4043;
    border: 1px solid #dadce0;
  }
`;

export function buildDrawerMarkup(): string {
  const cards = SECTIONS.map(
    (sec) => `
      <div class="qp-acc-card" data-acc-card="${sec.key}">
        <button type="button" class="qp-acc-trigger" data-acc-btn="${sec.key}">
          <span>${sec.label}</span>
          <span>${sec.icon}</span>
        </button>
        <div class="qp-acc-body" data-acc-body="${sec.key}">Loading...</div>
      </div>
    `
  ).join('');

  return `
    <div class="qp-drawer-backdrop" data-role="settings-backdrop">
      <div class="qp-drawer">
        <div class="qp-drawer-head">
          <span style="font-size:26px;font-weight:800;">Settings</span>
          <button type="button" class="qp-drawer-close" data-role="close-settings" title="Close Settings">&times;</button>
        </div>
        ${cards}
        <div style="margin-top:auto;padding-top:8px;display:flex;gap:8px;">
          <button type="button" class="btn" style="flex:1;background:rgba(255,255,255,0.14);color:#fff;border-color:rgba(255,255,255,0.35);" data-role="drawer-dash">Dashboard</button>
          <button type="button" class="btn primary" style="flex:1;" data-role="drawer-logout">Log out</button>
        </div>
      </div>
    </div>
  `;
}

export function attachSettingsDrawerHandlers(
  container: HTMLElement,
  opts: {
    getCampaigns: () => CampaignSummary[];
    onDataChanged: () => Promise<void>;
    onLogout: () => Promise<void>;
  }
): { openDrawer: () => void; closeDrawer: () => void } {
  const backdrop = container.querySelector<HTMLElement>('[data-role="settings-backdrop"]')!;
  const closeBtn = container.querySelector<HTMLButtonElement>('[data-role="close-settings"]')!;
  const dashBtn = container.querySelector<HTMLButtonElement>('[data-role="drawer-dash"]')!;
  const logoutBtn = container.querySelector<HTMLButtonElement>('[data-role="drawer-logout"]')!;

  const closeDrawer = () => backdrop.classList.remove('open');
  const openDrawer = () => backdrop.classList.add('open');

  closeBtn.addEventListener('click', closeDrawer);
  dashBtn.addEventListener('click', closeDrawer);
  logoutBtn.addEventListener('click', () => void opts.onLogout());
  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) closeDrawer();
  });

  const renderSection = async (key: AccordionSectionKey, bodyEl: HTMLElement) => {
    bodyEl.innerHTML = '<div style="color:#5f6368;">Loading...</div>';

    if (key === 'tracking') {
      const ovRes = await getAnalyticsOverview();
      if (!ovRes.ok || !ovRes.data) {
        bodyEl.textContent = ovRes.error ?? 'Failed to load tracking settings.';
        return;
      }
      const ov = ovRes.data;
      const trackOpens = localStorage.getItem('quillpilot_default_track_opens') !== 'false';
      const trackClicks = localStorage.getItem('quillpilot_default_track_clicks') !== 'false';
      bodyEl.innerHTML = `
        <div style="padding:6px 8px;border-radius:4px;margin-bottom:8px;background:${ov.is_local_tracking_url ? '#fef7e0' : '#e6f4ea'};color:#202124;">
          <strong>Tracking URL:</strong> <code>${esc(ov.public_base_url || 'http://localhost:8000')}</code>
          <div style="font-size:11px;margin-top:2px;">${ov.is_local_tracking_url ? 'Localhost: paste your live Cloudflare/ngrok HTTPS URL below.' : 'Click Save &amp; Test below to verify tunnel reachability.'}</div>
        </div>
        <input class="acc-mini-input" type="url" value="${esc(ov.public_base_url || 'http://localhost:8000')}" placeholder="https://your-tunnel.trycloudflare.com" data-f="track-url" />
        <label style="display:flex;align-items:center;gap:6px;margin-bottom:5px;">
          <input type="checkbox" data-pref="opens" ${trackOpens ? 'checked' : ''} /> Track Opens by default
        </label>
        <label style="display:flex;align-items:center;gap:6px;margin-bottom:8px;">
          <input type="checkbox" data-pref="clicks" ${trackClicks ? 'checked' : ''} /> Track Clicks by default
        </label>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="acc-mini-btn" data-act="save-url">Save &amp; Test URL</button>
          <button type="button" class="acc-mini-btn secondary" data-act="sync">Sync Replies &amp; Bounces</button>
        </div>
        <div data-msg style="margin-top:5px;font-size:11px;color:#137333;"></div>
      `;
      bodyEl.querySelector<HTMLInputElement>('[data-pref="opens"]')?.addEventListener('change', (e) => {
        localStorage.setItem('quillpilot_default_track_opens', String((e.target as HTMLInputElement).checked));
      });
      bodyEl.querySelector<HTMLInputElement>('[data-pref="clicks"]')?.addEventListener('change', (e) => {
        localStorage.setItem('quillpilot_default_track_clicks', String((e.target as HTMLInputElement).checked));
      });
      bodyEl.querySelector<HTMLButtonElement>('[data-act="save-url"]')?.addEventListener('click', async () => {
        const nextUrl = bodyEl.querySelector<HTMLInputElement>('[data-f="track-url"]')?.value.trim();
        const msgEl = bodyEl.querySelector<HTMLElement>('[data-msg]')!;
        msgEl.style.color = '#5f6368';
        msgEl.textContent = 'Testing tunnel reachability...';
        const r = await configureTrackingUrl(nextUrl);
        if (r.ok && r.data) {
          msgEl.style.color = r.data.reachable ? '#137333' : '#c5221f';
          msgEl.textContent = r.data.reachable
            ? `Saved & Reachable (HTTP ${r.data.status_code ?? 200}) — ready for live opens & clicks!`
            : `Saved, but Unreachable (${r.data.error_detail || 'Tunnel offline'}).`;
          await opts.onDataChanged();
        } else {
          msgEl.style.color = '#c5221f';
          msgEl.textContent = r.error ?? 'Failed to update tracking URL';
        }
      });
      bodyEl.querySelector<HTMLButtonElement>('[data-act="sync"]')?.addEventListener('click', async () => {
        const res = await syncMailbox();
        const msgEl = bodyEl.querySelector<HTMLElement>('[data-msg]')!;
        msgEl.textContent = res.ok && res.data
          ? `Synced: ${res.data.replies_matched} replies, ${res.data.bounces_matched} bounces.`
          : (res.error ?? 'Sync failed');
        await opts.onDataChanged();
      });
      return;
    }

    if (key === 'providers') {
      const res = await listSendingProfiles();
      const items = res.ok && res.data ? res.data : [];
      bodyEl.innerHTML = `
        <div style="margin-bottom:8px;">
          ${items.length === 0 ? '<div style="color:#5f6368;">No SMTP/SES servers configured.</div>' : items.map((p) => `
            <div class="acc-item-row">
              <span><strong>${esc(p.name)}</strong> (${esc(p.provider_type.toUpperCase())} &bull; ${esc(p.sender_email)})</span>
              <button type="button" class="acc-mini-btn danger" data-del-prov="${p.id}">Delete</button>
            </div>
          `).join('')}
        </div>
        <div style="font-weight:600;margin-bottom:4px;">Add SMTP Server</div>
        <input class="acc-mini-input" placeholder="Profile name" data-f="name" />
        <input class="acc-mini-input" type="email" placeholder="Sender email" data-f="sender" />
        <div style="display:flex;gap:4px;">
          <input class="acc-mini-input" placeholder="SMTP host" data-f="host" style="flex:2;" />
          <input class="acc-mini-input" type="number" value="587" data-f="port" style="flex:1;" />
        </div>
        <div style="display:flex;gap:4px;">
          <input class="acc-mini-input" placeholder="Username" data-f="user" />
          <input class="acc-mini-input" type="password" placeholder="Password" data-f="pass" />
        </div>
        <button type="button" class="acc-mini-btn" data-act="add-smtp">Save SMTP Server</button>
        <div data-msg style="margin-top:4px;font-size:11px;"></div>
      `;
      bodyEl.querySelectorAll<HTMLButtonElement>('[data-del-prov]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await deleteProvider(btn.dataset.delProv!);
          await renderSection('providers', bodyEl);
        });
      });
      bodyEl.querySelector<HTMLButtonElement>('[data-act="add-smtp"]')?.addEventListener('click', async () => {
        const val = (f: string) => bodyEl.querySelector<HTMLInputElement>(`[data-f="${f}"]`)?.value.trim() ?? '';
        const r = await createSmtpProvider({
          name: val('name'),
          sender_email: val('sender'),
          host: val('host'),
          port: Number(val('port')) || 587,
          username: val('user'),
          password: val('pass'),
        });
        if (r.ok) {
          await renderSection('providers', bodyEl);
        } else {
          bodyEl.querySelector<HTMLElement>('[data-msg]')!.textContent = r.error ?? 'Save failed';
        }
      });
      return;
    }

    if (key === 'unsubscribes' || key === 'bounces') {
      const mode = key === 'bounces' ? 'bounce' : 'unsubscribe';
      const res = await listSuppression();
      const all = res.ok && res.data ? res.data : [];
      const items = all.filter((s) =>
        mode === 'bounce' ? s.reason === 'bounce' : s.reason === 'unsubscribe' || s.reason === 'manual'
      );
      bodyEl.innerHTML = `
        <div style="display:flex;gap:4px;margin-bottom:6px;">
          <input class="acc-mini-input" type="email" placeholder="Add ${mode} email..." data-f="email" style="margin:0;flex:1;" />
          <button type="button" class="acc-mini-btn" data-act="add">Add</button>
        </div>
        ${mode === 'bounce' ? '<button type="button" class="acc-mini-btn secondary" data-act="scan" style="margin-bottom:6px;">Scan Gmail Bounces</button>' : ''}
        <div style="max-height:150px;overflow-y:auto;">
          ${items.length === 0 ? `<div style="color:#5f6368;">No ${key} yet.</div>` : items.map((s) => `
            <div class="acc-item-row">
              <span>${esc(s.email)} <span style="color:#5f6368;">(${esc(s.reason)})</span></span>
              <button type="button" class="acc-mini-btn danger" data-del-sup="${s.id}">Remove</button>
            </div>
          `).join('')}
        </div>
      `;
      bodyEl.querySelector<HTMLButtonElement>('[data-act="add"]')?.addEventListener('click', async () => {
        const email = bodyEl.querySelector<HTMLInputElement>('[data-f="email"]')?.value.trim();
        if (!email) return;
        await addSuppression(email, mode);
        await opts.onDataChanged();
        await renderSection(key, bodyEl);
      });
      bodyEl.querySelector<HTMLButtonElement>('[data-act="scan"]')?.addEventListener('click', async () => {
        await syncMailbox();
        await opts.onDataChanged();
        await renderSection(key, bodyEl);
      });
      bodyEl.querySelectorAll<HTMLButtonElement>('[data-del-sup]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await deleteSuppression(btn.dataset.delSup!);
          await opts.onDataChanged();
          await renderSection(key, bodyEl);
        });
      });
      return;
    }

    if (key === 'lists') {
      const res = await listContactLists();
      const lists = res.ok && res.data ? res.data : [];
      bodyEl.innerHTML = `
        <div style="max-height:170px;overflow-y:auto;">
          ${lists.length === 0 ? '<div style="color:#5f6368;">No email lists yet.</div>' : lists.map((l) => `
            <div class="acc-item-row">
              <span><strong>${esc(l.name)}</strong> (${l.contact_count})</span>
              <span style="display:flex;gap:4px;">
                <button type="button" class="acc-mini-btn secondary" data-view-list="${l.id}">View</button>
                <button type="button" class="acc-mini-btn danger" data-del-list="${l.id}">Del</button>
              </span>
            </div>
          `).join('')}
        </div>
        <div data-list-preview style="margin-top:6px;font-size:11px;color:#3c4043;"></div>
      `;
      bodyEl.querySelectorAll<HTMLButtonElement>('[data-view-list]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const det = await getContactListDetail(btn.dataset.viewList!);
          const prevEl = bodyEl.querySelector<HTMLElement>('[data-list-preview]')!;
          if (det.ok && det.data) {
            const sample = det.data.contacts.slice(0, 8).map((c) => c.email).join(', ');
            prevEl.textContent = `Contacts (${det.data.total_contacts}): ${sample}${det.data.total_contacts > 8 ? ' ...' : ''}`;
          }
        });
      });
      bodyEl.querySelectorAll<HTMLButtonElement>('[data-del-list]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await deleteContactList(btn.dataset.delList!);
          await renderSection('lists', bodyEl);
        });
      });
      return;
    }

    if (key === 'templates') {
      const res = await listSavedTemplates();
      const tpls = res.ok && res.data ? res.data : [];
      bodyEl.innerHTML = `
        <div style="max-height:120px;overflow-y:auto;margin-bottom:8px;">
          ${tpls.length === 0 ? '<div style="color:#5f6368;">No saved templates yet.</div>' : tpls.map((t) => `
            <div class="acc-item-row">
              <span><strong>${esc(t.name)}</strong></span>
              <button type="button" class="acc-mini-btn danger" data-del-tpl="${t.id}">Delete</button>
            </div>
          `).join('')}
        </div>
        <input class="acc-mini-input" placeholder="Template name" data-f="name" />
        <input class="acc-mini-input" placeholder="Subject template" data-f="subj" />
        <textarea class="acc-mini-input" rows="2" placeholder="HTML body template..." data-f="body"></textarea>
        <button type="button" class="acc-mini-btn" data-act="save-tpl">Save Template</button>
        <div data-msg style="margin-top:4px;font-size:11px;"></div>
      `;
      bodyEl.querySelectorAll<HTMLButtonElement>('[data-del-tpl]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await deleteSavedTemplate(btn.dataset.delTpl!);
          await renderSection('templates', bodyEl);
        });
      });
      bodyEl.querySelector<HTMLButtonElement>('[data-act="save-tpl"]')?.addEventListener('click', async () => {
        const name = bodyEl.querySelector<HTMLInputElement>('[data-f="name"]')?.value.trim() ?? '';
        const subject_template = bodyEl.querySelector<HTMLInputElement>('[data-f="subj"]')?.value.trim() ?? '';
        const html_body_template = bodyEl.querySelector<HTMLTextAreaElement>('[data-f="body"]')?.value.trim() ?? '';
        if (!name || !subject_template || !html_body_template) return;
        const r = await createSavedTemplate({ name, subject_template, html_body_template });
        if (r.ok) {
          await renderSection('templates', bodyEl);
        } else {
          bodyEl.querySelector<HTMLElement>('[data-msg]')!.textContent = r.error ?? 'Save failed';
        }
      });
      return;
    }

    if (key === 'followups') {
      const camps = opts.getCampaigns();
      if (camps.length === 0) {
        bodyEl.innerHTML = '<div style="color:#5f6368;">No campaigns yet. Send a campaign first to manage auto follow-ups.</div>';
        return;
      }
      const firstId = camps[0].id;
      const renderFollowupCamp = async (cid: string) => {
        const fRes = await listFollowups(cid);
        const steps = fRes.ok && fRes.data ? fRes.data : [];
        const listDiv = bodyEl.querySelector<HTMLElement>('[data-fup-list]')!;
        listDiv.innerHTML = steps.length === 0
          ? '<div style="color:#5f6368;">No follow-up stages on this campaign.</div>'
          : steps.map((s) => `<div class="acc-item-row"><span>Stage ${s.step_number} &bull; after ${s.delay_hours}h</span></div>`).join('');
        listDiv.dataset.count = String(steps.length);
      };

      bodyEl.innerHTML = `
        <select class="acc-mini-input" data-f="camp">
          ${camps.map((c) => `<option value="${c.id}">${esc(c.name)} (${esc(c.status)})</option>`).join('')}
        </select>
        <div data-fup-list style="margin-bottom:8px;">Loading...</div>
        <div style="display:flex;gap:4px;">
          <input class="acc-mini-input" type="number" min="0" value="48" data-f="delay" style="width:70px;" title="Delay hours" />
          <input class="acc-mini-input" placeholder="Follow-up message HTML..." value="<p>Hi {first_name|there}, following up.</p>" data-f="body" style="flex:1;" />
        </div>
        <button type="button" class="acc-mini-btn" data-act="add-fup">Add Follow-up Stage</button>
      `;
      const selEl = bodyEl.querySelector<HTMLSelectElement>('[data-f="camp"]')!;
      selEl.addEventListener('change', () => void renderFollowupCamp(selEl.value));
      bodyEl.querySelector<HTMLButtonElement>('[data-act="add-fup"]')?.addEventListener('click', async () => {
        const listDiv = bodyEl.querySelector<HTMLElement>('[data-fup-list]')!;
        const nextStep = Number(listDiv.dataset.count || '0') + 1;
        const delay = Number(bodyEl.querySelector<HTMLInputElement>('[data-f="delay"]')?.value || '48');
        const html = bodyEl.querySelector<HTMLInputElement>('[data-f="body"]')?.value.trim() || '';
        if (!html) return;
        await addFollowup(selEl.value, {
          step_number: nextStep,
          delay_hours: delay,
          html_body_template: html,
        });
        await renderFollowupCamp(selEl.value);
      });
      await renderFollowupCamp(firstId);
      return;
    }

    if (key === 'privacy') {
      bodyEl.innerHTML = `
        <div style="margin-bottom:8px;color:#5f6368;">Download all your QuillPilot account data or log out of this session.</div>
        <button type="button" class="acc-mini-btn secondary" data-act="export">Export Data (JSON)</button>
      `;
      bodyEl.querySelector<HTMLButtonElement>('[data-act="export"]')?.addEventListener('click', async () => {
        const res = await exportPrivacyData();
        if (res.ok && res.data) {
          const blob = new Blob([JSON.stringify(res.data, null, 2)], { type: 'application/json' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = 'quillpilot-export.json';
          a.click();
          URL.revokeObjectURL(url);
        }
      });
    }
  };

  SECTIONS.forEach(({ key }) => {
    const card = container.querySelector<HTMLElement>(`[data-acc-card="${key}"]`)!;
    const trigger = container.querySelector<HTMLButtonElement>(`[data-acc-btn="${key}"]`)!;
    const bodyEl = container.querySelector<HTMLElement>(`[data-acc-body="${key}"]`)!;

    trigger.addEventListener('click', () => {
      const wasExpanded = card.classList.contains('expanded');
      container.querySelectorAll('.qp-acc-card').forEach((c) => c.classList.remove('expanded'));
      if (!wasExpanded) {
        card.classList.add('expanded');
        void renderSection(key, bodyEl);
      }
    });
  });

  return { openDrawer, closeDrawer };
}
