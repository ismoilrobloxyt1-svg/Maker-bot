/* Telegram Maker Bot — shared WebApp helpers (Telegram SDK, API, UI primitives). */
(function () {
  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  const params = new URLSearchParams(location.search);
  const devId = params.get('dev') || localStorage.getItem('dev_id') || '777';

  const ICONS = {
    home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9.5 21v-6h5v6"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    bots: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4M8 4h8"/><circle cx="9" cy="14" r="1.2"/><circle cx="15" cy="14" r="1.2"/><path d="M9 17.5h6"/>',
    wallet: '<path d="M3 7a2 2 0 0 1 2-2h13v4"/><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M16 13.5h3"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 5-5.5 8-5.5s6.5 1.5 8 5.5"/>',
    shield: '<path d="M12 3 4.5 6v6c0 4.5 3.2 7.5 7.5 9 4.3-1.5 7.5-4.5 7.5-9V6L12 3Z"/><path d="m9 12 2 2 4-4"/>',
    chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c1-3.5 3.5-5 6.5-5s5.5 1.5 6.5 5"/><path d="M16 5.5a3.3 3.3 0 0 1 0 6.4M17.5 15.5c2 .6 3.3 2 4 4.5"/>',
    ticket: '<path d="M3 8a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4V8Z"/><path d="M14 6v12" stroke-dasharray="2 3"/>',
    megaphone: '<path d="M3 11v2a1 1 0 0 0 1 1h2l5 4V6L6 10H4a1 1 0 0 0-1 1Z"/><path d="M14 8c2 1 3 2.5 3 4s-1 3-3 4M18 5c3 1.5 5 4 5 7s-2 5.5-5 7"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 0 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 0 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 0 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 0 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
    trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/>',
    edit: '<path d="M4 20h4L20 8l-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/>',
    play: '<path d="M7 4.5v15l12-7.5-12-7.5Z"/>',
    pause: '<path d="M7 4v16M17 4v16"/>',
    refresh: '<path d="M20 11a8 8 0 0 0-14.9-3M4 4v4h4M4 13a8 8 0 0 0 14.9 3M20 20v-4h-4"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    check: '<path d="m4 12.5 5 5L20 6.5"/>',
    star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9L12 3Z"/>',
    gift: '<rect x="3" y="8" width="18" height="5" rx="1"/><path d="M5 13v8h14v-8M12 8v13"/><path d="M12 8c-1.5-4-6-4-6-1.5S9.5 8 12 8Zm0 0c1.5-4 6-4 6-1.5S14.5 8 12 8Z"/>',
    film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
    game: '<rect x="2" y="7" width="20" height="10" rx="5"/><path d="M7 10v4M5 12h4M15.5 11h.01M18 13h.01"/>',
    palette: '<path d="M12 3a9 9 0 1 0 0 18h1.5a2 2 0 0 0 0-4H12a2 2 0 0 1 0-4h4a5 5 0 0 0 5-5c0-3-4-5-9-5Z"/><circle cx="7.5" cy="10.5" r="1"/><circle cx="10.5" cy="7" r="1"/><circle cx="15" cy="7.5" r="1"/>',
    sparkles: '<path d="m12 3 1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3ZM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15ZM5 15l.6 1.6L7 17l-1.4.6L5 19l-.6-1.4L3 17l1.4-.4L5 15Z"/>',
    phone: '<rect x="6" y="2.5" width="12" height="19" rx="3"/><path d="M10 5h4M11 18.5h2"/>',
    wrench: '<path d="M14.5 6.5a4.5 4.5 0 0 0-6 5.7L3 17.7V21h3.3l5.5-5.5a4.5 4.5 0 0 0 5.7-6L14 13l-3-3 3.5-3.5Z"/>',
    card: '<rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M2.5 9.5h19M6 15h4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    heart: '<path d="M12 20.5S3.5 15.5 3.5 9.3A4.8 4.8 0 0 1 12 6.5a4.8 4.8 0 0 1 8.5 2.8c0 6.2-8.5 11.2-8.5 11.2Z"/>',
    send: '<path d="M21 3 3 10.5l7 2.5 2.5 7L21 3Z"/><path d="m10 13 5.5-5.5"/>',
    lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
    link: '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1.5 1.5"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.5-1.5"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    x: '<path d="M6 6l12 12M18 6 6 18"/>',
    back: '<path d="M15 5l-7 7 7 7"/>',
    chevron: '<path d="m9 5 7 7-7 7"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5h.01"/>',
    logout: '<path d="M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5M15 8l4 4-4 4M19 12H9"/>',
    crown: '<path d="m3 7 4.5 4L12 4l4.5 7L21 7l-2 12H5L3 7Z"/>',
    flame: '<path d="M12 22c4 0 7-2.8 7-6.8 0-3.3-2.2-5-3.7-7C14 6.5 13.5 4.5 13.5 2 10 4 8.5 7 8.5 9.5 7.2 8.6 6.5 7.2 6.3 6 4.9 7.8 5 10.5 5 12.2 5 18 8 22 12 22Z"/>',
  };

  function icon(name, size = 20) {
    return `<svg class="ico" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.info}</svg>`;
  }
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function fmt(n) { return Number(n || 0).toLocaleString('ru-RU').replace(/,/g, ' ').replace(/\u00a0/g, ' '); }
  function money(n) { return fmt(n) + " so'm"; }
  function dt(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d)) return '—';
    return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' }) + ' ' + d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
  }
  function day(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return isNaN(d) ? '—' : d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
  }
  function initTelegram() {
    if (!tg) return null;
    try {
      tg.ready(); tg.expand();
      if (tg.setHeaderColor) tg.setHeaderColor('#070b12');
      if (tg.setBackgroundColor) tg.setBackgroundColor('#070b12');
      if (tg.disableVerticalSwipes) tg.disableVerticalSwipes();
      if (tg.enableClosingConfirmation) tg.enableClosingConfirmation();
    } catch (e) { /* older Telegram clients */ }
    return tg;
  }
  function haptic(style = 'light') {
    try { if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred(style); } catch (e) {}
  }
  function notify(type = 'success') {
    try {
      if (tg && tg.HapticFeedback) {
        if (['success', 'warning', 'error'].includes(type)) tg.HapticFeedback.notificationOccurred(type);
        else tg.HapticFeedback.impactOccurred('light');
      }
    } catch (e) {}
  }
  function toast(message, type = 'info', ms = 3200) {
    let box = document.getElementById('toastBox');
    if (!box) { box = document.createElement('div'); box.id = 'toastBox'; box.className = 'toast-box'; document.body.appendChild(box); }
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.innerHTML = `<span class="toast-dot"></span><span>${esc(message)}</span>`;
    box.appendChild(el);
    requestAnimationFrame(() => el.classList.add('show'));
    notify(type === 'error' ? 'error' : type === 'success' ? 'success' : 'warning');
    setTimeout(() => { el.classList.remove('show'); setTimeout(() => el.remove(), 300); }, ms);
  }
  async function api(path, opts = {}) {
    const url = new URL(path, location.origin);
    const query = opts.params || {};
    Object.keys(query).forEach(k => { if (query[k] !== undefined && query[k] !== null && query[k] !== '') url.searchParams.set(k, query[k]); });
    const headers = Object.assign({ 'Accept': 'application/json' }, opts.headers || {});
    if (tg && tg.initData) headers['X-Telegram-Init-Data'] = tg.initData;
    else headers['X-Dev-User-Id'] = devId;
    if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
    let res;
    try {
      res = await fetch(url.toString(), { method: opts.method || 'GET', headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined });
    } catch (e) {
      const err = new Error("Internet aloqasi yo'q. Qayta urinib ko'ring."); err.code = 'network'; throw err;
    }
    let data = null;
    try { data = await res.json(); } catch (e) {}
    if (!res.ok) {
      const err = new Error((data && data.message) || `Xatolik (${res.status})`);
      err.status = res.status; err.code = (data && data.code) || 'error'; err.data = data || {};
      throw err;
    }
    return data;
  }
  function poll(fn, isDone, timeoutMs = 90000, intervalMs = 2500) {
    return new Promise((resolve, reject) => {
      const started = Date.now();
      let stopped = false;
      const tick = async () => {
        if (stopped) return;
        try {
          const result = await fn();
          if (isDone(result)) { stopped = true; resolve(result); return; }
        } catch (e) { /* ignore transient poll errors */ }
        if (Date.now() - started > timeoutMs) { stopped = true; resolve(null); return; }
        setTimeout(tick, intervalMs);
      };
      tick();
    });
  }
  function openPayment(url, pollFn) {
    return new Promise(resolve => {
      let settled = false;
      const finish = async (status) => {
        if (settled) return; settled = true;
        if (status !== 'paid') { resolve(status); return; }
        toast("To'lov tekshirilmoqda...", 'info');
        const result = await poll(pollFn, r => r && r.paid, 90000, 2500);
        resolve(result && result.paid ? 'paid' : 'timeout');
      };
      if (tg && tg.openInvoice && !url.includes('/$')) {
        try {
          tg.openInvoice(url, status => { finish(status === 'paid' ? 'paid' : status); });
          return;
        } catch (e) { /* fall through */ }
      }
      try {
        if (tg && tg.openTelegramLink) tg.openTelegramLink(url); else window.open(url, '_blank');
      } catch (e) { window.open(url, '_blank'); }
      toast("To'lov oynasi ochildi. To'lovni yakunlab, shu oynaga qayting.", 'info');
      setTimeout(() => finish('paid'), 6000);
    });
  }
  function copy(text) {
    const done = () => toast('Nusxa olindi!', 'success');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else fallbackCopy(text, done);
  }
  function fallbackCopy(text, done) {
    const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (e) { toast('Nusxa olib bo\'lmadi', 'error'); }
    ta.remove();
  }
  function modal({ title, body, actions = [], wide = false }) {
    closeModal();
    const wrap = document.createElement('div');
    wrap.className = 'modal-backdrop'; wrap.id = 'appModal';
    wrap.innerHTML = `<div class="modal-card ${wide ? 'modal-wide' : ''}" role="dialog" aria-modal="true">
      <div class="modal-head"><h3>${esc(title || '')}</h3><button class="icon-btn" data-close aria-label="Yopish">${icon('x', 18)}</button></div>
      <div class="modal-body">${body || ''}</div>
      <div class="modal-actions"></div></div>`;
    document.body.appendChild(wrap);
    const actionsBox = wrap.querySelector('.modal-actions');
    actions.forEach(a => {
      const b = document.createElement('button'); b.className = `btn ${a.className || 'btn-ghost'}`; b.innerHTML = a.text;
      b.addEventListener('click', async () => { if (a.onClick) await a.onClick(wrap); if (a.close !== false) closeModal(); });
      actionsBox.appendChild(b);
    });
    if (!actions.length) actionsBox.remove();
    wrap.addEventListener('click', e => { if (e.target === wrap || e.target.closest('[data-close]')) closeModal(); });
    requestAnimationFrame(() => wrap.classList.add('show'));
    return wrap;
  }
  function closeModal() { const m = document.getElementById('appModal'); if (m) { m.classList.remove('show'); setTimeout(() => m.remove(), 200); } }
  function confirm(title, text, onYes, yesText = 'Tasdiqlash', danger = false) {
    modal({ title, body: `<p class="modal-text">${esc(text)}</p>`, actions: [
      { text: 'Bekor qilish', className: 'btn-ghost' },
      { text: yesText, className: danger ? 'btn-danger' : 'btn-primary', onClick: onYes },
    ]});
  }
  function loading(el, text = 'Yuklanmoqda...') {
    if (!el) return;
    el.innerHTML = `<div class="loading-wrap"><div class="spinner"></div><p>${esc(text)}</p></div>`;
  }
  function skeleton(el, rows = 3) {
    if (!el) return;
    el.innerHTML = Array.from({ length: rows }).map(() => '<div class="skeleton sk-card"></div>').join('');
  }
  function empty(iconName, title, text = '') {
    return `<div class="empty"><div class="empty-ico">${icon(iconName, 30)}</div><h3>${esc(title)}</h3>${text ? `<p>${esc(text)}</p>` : ''}</div>`;
  }
  function errorBlock(el, error, retry) {
    if (!el) return;
    if (error && error.code === 'subscription_required') {
      const channels = (error.data && error.data.channels) || [];
      el.innerHTML = `<div class="gate-card"><div class="gate-ico">${icon('megaphone', 28)}</div><h2>Majburiy obuna</h2><p>Davom etish uchun quyidagi kanallarga obuna bo'ling, so'ng «Tekshirish» tugmasini bosing.</p>
        <div class="gate-list">${channels.map(c => c.url ? `<a class="btn btn-ghost" href="${esc(c.url)}" target="_blank" rel="noopener">${icon('send', 16)} ${esc(c.title)}</a>` : `<div class="gate-note">${esc(c.title)} — kanal havolasi mavjud emas</div>`).join('')}</div>
        <button class="btn btn-primary" id="gateRetry">${icon('refresh', 18)} Obunani tekshirish</button></div>`;
      const btn = el.querySelector('#gateRetry'); if (btn && retry) btn.onclick = retry;
      return;
    }
    el.innerHTML = `<div class="error-card"><div class="gate-ico err">${icon('info', 28)}</div><h3>Xatolik</h3><p>${esc(error && error.message || 'Noma\'lum xatolik')}</p>${retry ? `<button class="btn btn-primary" id="errRetry">${icon('refresh', 18)} Qayta urinish</button>` : ''}</div>`;
    const btn = el.querySelector('#errRetry'); if (btn && retry) btn.onclick = retry;
  }
  function bindRipples(root = document) {
    root.addEventListener('pointerdown', e => {
      const target = e.target.closest('.btn, .nav-item, .chip, .seg-btn, .tile, .icon-btn');
      if (!target) return;
      const r = target.getBoundingClientRect();
      const ripple = document.createElement('span'); ripple.className = 'ripple';
      const size = Math.max(r.width, r.height) * 1.6;
      ripple.style.width = ripple.style.height = size + 'px';
      ripple.style.left = (e.clientX - r.left - size / 2) + 'px'; ripple.style.top = (e.clientY - r.top - size / 2) + 'px';
      if (getComputedStyle(target).position === 'static') target.style.position = 'relative';
      target.appendChild(ripple); setTimeout(() => ripple.remove(), 550);
    });
  }
  function asyncButton(btn, fn) {
    if (!btn) return;
    btn.addEventListener('click', async () => {
      if (btn.disabled) return;
      const old = btn.innerHTML; btn.disabled = true; btn.classList.add('is-loading');
      btn.innerHTML = '<span class="btn-spinner"></span> Biroz kuting...';
      try { await fn(); } catch (e) { toast(e.message || 'Xatolik', 'error'); }
      finally { btn.disabled = false; btn.classList.remove('is-loading'); btn.innerHTML = old; }
    });
  }
  function avatar(user, size = 56) {
    const url = user && user.photo_url;
    const initial = ((user && (user.first_name || user.full_name)) || 'U').trim().charAt(0).toUpperCase();
    if (url) return `<div class="avatar" style="width:${size}px;height:${size}px"><img src="${esc(url)}" alt="" onerror="this.parentNode.textContent='${esc(initial)}'"></div>`;
    return `<div class="avatar" style="width:${size}px;height:${size}px">${esc(initial)}</div>`;
  }
  function appLink(slug, botId, page) {
    let u = `/app/${slug}`;
    const q = [];
    if (botId) q.push('bot=' + botId);
    if (page) q.push('page=' + page);
    return u + (q.length ? '?' + q.join('&') : '');
  }
  function navigate(slug, botId, page) {
    haptic('light');
    const target = appLink(slug, botId, page);
    if (tg && tg.openTelegramLink) {
      // Keep in-app navigation simple for same WebApp; use location for local navigation.
      location.href = target;
    } else location.href = target;
  }
  window.TG = {
    tg, initTelegram, haptic, notify, toast, api, poll, openPayment, copy, modal, closeModal, confirm,
    loading, skeleton, empty, errorBlock, bindRipples, asyncButton, icon, esc, fmt, money, dt, day, avatar,
    appLink, navigate, params, devId,
    botId: params.get('bot'), page: params.get('page') || 'home',
  };
  document.addEventListener('DOMContentLoaded', () => bindRipples(document));
})();
