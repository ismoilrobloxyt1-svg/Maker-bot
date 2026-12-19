(function () {
  const T = window.TG;
  const { icon, esc, money, fmt, dt, day } = T;
  const app = document.getElementById('app'), navEl = document.getElementById('nav');
  const api = (path, opts = {}) => T.api('/api/admin' + path, opts);
  let cfg = null, section = 'dashboard';
  const state = { stats: null, users: [], query: '', scope: 'maker', scopes: [], channels: [], channelKind: 'mandatory', addingChannel: false, promos: [], payTab: 'payments', orderType: '', support: [], moreFrom: 'dashboard' };
  const $$ = id => app.querySelector('#' + id);
  T.initTelegram();

  const NAV = [['dashboard', 'home', 'Bosh'], ['users', 'users', 'Foydalanuvchilar'], ['bots', 'bots', 'Botlar'], ['payments', 'card', "To'lovlar"], ['more', 'chart', 'Yana']];
  function renderNav() {
    navEl.classList.toggle('hidden', !cfg);
    if (!cfg) return;
    const activeKey = ['dashboard', 'users', 'bots', 'payments'].includes(section) ? section : 'more';
    navEl.innerHTML = NAV.map(([k, ic, l]) => `<button class="nav-item ${activeKey === k ? 'active' : ''}" data-nav="${k}">${icon(ic, 21)}<span>${l}</span></button>`).join('');
  }
  navEl.addEventListener('click', e => { const b = e.target.closest('[data-nav]'); if (b) { T.haptic('light'); if (b.dataset.nav === 'more') { section = state.moreFrom && ['support', 'channels', 'promos', 'referrals', 'broadcast', 'settings', 'system'].includes(state.moreFrom) ? 'more' : 'more'; } else section = b.dataset.nav; renderNav(); draw(); } });
  function topbar(sub = 'Boshqaruv markazi') {
    return `<div class="topbar"><div class="brand"><div class="brand-mark">${icon('shield', 22)}</div><div><h1>Admin Panel</h1><div class="sub">${esc(sub)}</div></div></div><div class="ad-top-actions"><button class="icon-btn" id="refreshBtn" aria-label="Yangilash">${icon('refresh', 18)}</button><button class="icon-btn" id="adminAvatar" aria-label="Admin">${T.avatar(cfg.user, 32)}</button></div></div>`;
  }
  function head(title, sub = '') {
    return `<div class="ad-section-head"><div><h2>${esc(title)}</h2>${sub ? `<div class="small muted" style="margin-top:3px">${esc(sub)}</div>` : ''}</div></div>`;
  }
  function backBtn() { return `<button class="btn btn-ghost btn-sm ad-back" id="backMore">${icon('back', 16)} Bo'limlarga qaytish</button>`; }
  function hookTop() {
    const r = $$('refreshBtn'); if (r) r.onclick = () => draw();
    const a = $$('adminAvatar'); if (a) a.onclick = () => { section = 'settings'; renderNav(); draw(); };
    const b = $$('backMore'); if (b) b.onclick = () => { section = 'more'; state.moreFrom = ''; renderNav(); draw(); };
  }
  function click(id, fn) { const el = $$(id); if (el) el.onclick = async ev => { try { await fn(el, ev); } catch (e) { T.toast(e.message || 'Xatolik', 'error', 4500); } }; }
  function qa(sel, fn) { app.querySelectorAll(sel).forEach(el => { el.onclick = async ev => { try { await fn(el, ev); } catch (e) { T.toast(e.message || 'Xatolik', 'error', 4500); } }; }); }
  function busy(btn, on, text = '...') { if (!btn) return; if (on) { btn.dataset.old = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="btn-spinner"></span> ' + text; } else { btn.disabled = false; if (btn.dataset.old) btn.innerHTML = btn.dataset.old; } }
  const STATUS_LABELS = { pending_payment: "To'lov kutilmoqda", paid: "To'langan", processing: 'Bajarilmoqda', completed: 'Bajarildi', partial: 'Qisman', canceled: 'Bekor qilindi', rejected: 'Rad etildi' };
  function badge(status, label) { return `<span class="badge ${esc(status)}">${esc(label || status)}</span>`; }

  async function draw() {
    try {
      if (!cfg) { cfg = await api('/config'); renderNav(); }
      if (section === 'dashboard' || section === 'more') await drawDashboard();
      else if (section === 'users') await drawUsers();
      else if (section === 'bots') await drawBots();
      else if (section === 'payments') await drawPayments();
      else if (section === 'channels') await drawChannels();
      else if (section === 'promos') await drawPromos();
      else if (section === 'referrals') await drawReferrals();
      else if (section === 'support') await drawSupport();
      else if (section === 'broadcast') await drawBroadcast();
      else if (section === 'settings') await drawSettings();
      else if (section === 'system') await drawSystem();
    } catch (e) { T.errorBlock(app, e, draw); }
  }

  // ----------------------------- DASHBOARD / MORE -----------------------------
  function tiles() {
    const s = state.stats || {};
    const items = [
      ['users', 'users', 'Foydalanuvchilar', 'Bloklash, balans, adminlar'],
      ['bots', 'bots', 'Botlar', 'Boshqarish, to\'xtatish, uzaytirish'],
      ['payments', 'card', "To'lovlar va buyurtmalar", 'Tranzaksiyalar, holatlar'],
      ['support', 'ticket', 'Murojaatlar', 'Javob berish va yopish', s.tickets_open],
      ['channels', 'megaphone', 'Kanallar', 'Majburiy obuna, promokod, buyurtma'],
      ['promos', 'gift', 'Promokodlar', 'Yaratish va e\'lon qilish'],
      ['referrals', 'users', 'Referal tizimi', 'Foizlar, komissiyalar, hisobot'],
      ['broadcast', 'send', 'Ommaviy xabar', 'Barcha foydalanuvchilarga yuborish'],
      ['settings', 'settings', 'Narxlar va sozlamalar', 'Obuna narxi, sinov, texnik rejim'],
      ['system', 'shield', 'Tizim holati', 'Botlar, baza, integratsiyalar'],
    ];
    return `<div class="ad-grid">${items.map(([key, ic, title, sub, b]) => `<button class="ad-tile-c" data-more="${key}"><div class="ti">${icon(ic, 20)}</div><div class="tt">${title}</div><div class="ts">${sub}</div>${b ? `<span class="tb">${b}</span>` : ''}</button>`).join('')}</div>`;
  }
  async function drawDashboard() {
    if (section === 'dashboard') T.skeleton(app, 2);
    const s = await api('/stats'); state.stats = s;
    const maxRev = Math.max(1, ...s.chart.revenue);
    const bars = s.chart.labels.map((l, i) => `<div class="ad-bar-wrap"><div class="ad-bar" style="height:${Math.max(4, Math.round((s.chart.revenue[i] / maxRev) * 100))}%;animation-delay:${i * 50}ms"><span>${s.chart.revenue[i] ? fmt(s.chart.revenue[i]) : ''}</span></div><div class="ad-bar-lbl">${esc(l)}</div></div>`).join('');
    if (section === 'more') {
      app.innerHTML = `${topbar('Barcha bo\'limlar')}${backBtn()}<div class="stack fade-in">${head('Boshqaruv bo\'limlari', 'Kerakli bo\'limni tanlang')}${tiles()}</div>`;
    } else {
      app.innerHTML = `${topbar('Boshqaruv markazi')}<div class="stack fade-in">
        <section class="ad-hero"><div><div class="eyebrow">Umumiy tushum</div><div class="big">${money(s.total_revenue)}</div><div class="sub">To'lovlar: ${money(s.payment_revenue)} · Buyurtmalar: ${money(s.order_revenue)}</div></div>
          <div class="ad-hero-side"><div class="ad-mini">${icon('users', 16)}<span>Foydalanuvchilar</span><b>${fmt(s.users_total)}</b></div><div class="ad-mini">${icon('bots', 16)}<span>Faol botlar</span><b>${s.bots_active} / ${s.bots_total}</b></div><div class="ad-mini">${icon('ticket', 16)}<span>Ochiq murojaatlar</span><b>${s.tickets_open}</b></div></div></section>
        <div class="ad-kpis"><div class="ad-kpi cyan">${icon('users', 20)}<div class="v">${fmt(s.users_total)}</div><div class="l">Foydalanuvchilar (${s.users_blocked} bloklangan)</div></div><div class="ad-kpi indigo">${icon('bots', 20)}<div class="v">${s.live_instances} / ${s.bots_active}</div><div class="l">Ishlayotgan bot jarayonlari</div></div><div class="ad-kpi">${icon('card', 20)}<div class="v">${fmt(s.payments_count)} / ${fmt(s.orders_count)}</div><div class="l">To'lovlar / buyurtmalar</div></div><div class="ad-kpi">${icon('gift', 20)}<div class="v">${money(s.commissions_total)}</div><div class="l">Referal komissiyalari (${money(s.commissions_pending)} kutilmoqda)</div></div></div>
        <div class="card ad-chart-card"><div class="row between" style="margin-bottom:4px"><div class="card-title" style="margin:0">${icon('chart', 18)} Oxirgi 7 kun tushumi</div><span class="badge info">${s.bots_expired} to'xtagan · ${s.bots_suspended} bloklangan</span></div><div class="ad-chart">${bars}</div></div>
        <div class="row between"><h3 style="font-size:15px">Bo'limlar</h3><button class="btn btn-ghost btn-sm" id="openAllTiles">Barchasi ${icon('chevron', 14)}</button></div>
        <div class="ad-grid">${tiles().match(/<button[\s\S]*?<\/button>/g).slice(0, 6).join('')}</div>
        ${cfg.settings.maintenance_mode ? `<div class="aw-note" style="background:rgba(244,63,94,.1);border-color:rgba(244,63,94,.25);color:#fda4af">🛠 Texnik ish rejimi yoqilgan. Foydalanuvchilar va botlar vaqtincha cheklangan.</div>` : ''}
      </div>`;
    }
    hookTop();
    click('openAllTiles', () => { section = 'more'; renderNav(); draw(); });
    qa('[data-more]', el => { state.moreFrom = el.dataset.more; section = el.dataset.more; renderNav(); draw(); });
  }

  // ----------------------------- USERS -----------------------------
  function userCard(u) {
    return `<div class="ad-card ad-user">${T.avatar(u, 44)}<div class="grow"><div class="row between"><div class="grow"><div class="nm">${esc(u.full_name || u.first_name)} ${u.is_admin ? '<span class="badge info">Admin</span>' : ''} ${u.is_blocked ? '<span class="badge err">Bloklangan</span>' : ''}</div><div class="un">${u.username ? '@' + esc(u.username) : 'username yo\'q'} · ID: ${u.telegram_id}</div></div></div>
      <div class="meta"><span class="badge">${icon('wallet', 12)} ${money(u.balance)}</span><span class="badge">${icon('bots', 12)} ${u.bots_count} bot</span><span class="badge">${day(u.created_at)}</span>${u.trial_used ? '<span class="badge">Sinov ishlatilgan</span>' : '<span class="badge ok">Sinov mavjud</span>'}</div>
      <div class="ad-actions"><button class="btn btn-ghost btn-sm" data-ubalance="${u.id}">${icon('wallet', 15)} Balans</button><button class="btn btn-ghost btn-sm" data-ublock="${u.id}">${icon(u.is_blocked ? 'check' : 'lock', 15)} ${u.is_blocked ? 'Blokdan chiqarish' : 'Bloklash'}</button>${u.is_admin ? (u.is_super_admin ? '<span class="badge info">Bosh admin</span>' : `<button class="btn btn-ghost btn-sm" data-uadminrm="${u.id}">Adminlikdan olish</button>`) : `<button class="btn btn-soft btn-sm" data-uadmin="${u.telegram_id}">${icon('shield', 15)} Admin qilish</button>`}</div></div></div>`;
  }
  async function drawUsers() {
    if (!state.users.length && !state.query) T.skeleton(app, 3);
    const r = await api('/users', { params: { query: state.query, limit: 50 } }); state.users = r.users;
    app.innerHTML = `${topbar('Foydalanuvchilar')}<div class="stack fade-in">${head('Foydalanuvchilar', `Jami: ${r.total} ta`)}
      <div class="ad-toolbar"><input class="input" id="uQuery" placeholder="Ism, username yoki Telegram ID..." value="${esc(state.query)}"><button class="btn btn-primary btn-icon" id="uSearch" aria-label="Qidirish">${icon('search', 18)}</button></div>
      <div class="chips"><button class="chip ${state.query === '' ? 'active' : ''}" data-uq="">Barchasi</button><button class="chip ${state.query === '__active__' ? 'active' : ''}" data-uq="__active__">Faol</button><button class="chip ${state.query === '__blocked__' ? 'active' : ''}" data-uq="__blocked__">Bloklangan</button><button class="btn btn-ghost btn-sm" id="adminsBtn" style="margin-left:auto">${icon('shield', 15)} Adminlar</button></div>
      <div class="stack sm">${r.users.map(userCard).join('') || '<div class="ad-empty">Foydalanuvchilar topilmadi.</div>'}</div></div>`;
    hookTop();
    const search = async () => { state.query = $$('uQuery').value.trim(); await drawUsers(); };
    click('uSearch', search); const qi = $$('uQuery'); if (qi) qi.onkeydown = e => { if (e.key === 'Enter') search(); };
    qa('[data-uq]', el => { state.query = el.dataset.uq; drawUsers(); });
    click('adminsBtn', openAdmins);
    qa('[data-ubalance]', el => {
      const u = state.users.find(x => x.id == el.dataset.ubalance);
      T.modal({ title: 'Balansni boshqarish', body: `<p class="modal-text" style="margin-bottom:10px">${esc(u.first_name)} · hozirgi balans: <b>${money(u.balance)}</b></p><div class="field"><label>Summa (musbat — qo'shish, manfiy — ayirish)</label><input class="input" id="balAmount" type="number" placeholder="10000"></div><div class="field"><label>Izoh</label><input class="input" id="balReason" placeholder="Admin tomonidan tuzatish" maxlength="200"></div>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: 'Saqlash', className: 'btn-primary', onClick: async () => {
        const amount = Number(document.querySelector('#balAmount').value); if (!amount) { T.toast('Summani kiriting', 'error'); return; }
        const rr = await api(`/users/${u.id}/balance`, { method: 'POST', body: { amount, reason: document.querySelector('#balReason').value.trim() } }); T.toast('Balans yangilandi: ' + money(rr.balance), 'success'); await drawUsers();
      } }] });
    });
    qa('[data-ublock]', el => { const u = state.users.find(x => x.id == el.dataset.ublock); T.confirm(u.is_blocked ? 'Blokdan chiqarish' : 'Foydalanuvchini bloklash', u.is_blocked ? `${u.first_name} yana bot va Mini App'lardan foydalana oladi.` : `${u.first_name} bot va Mini App'lardan foydalana olmaydi.`, async () => { await api(`/users/${u.id}/block`, { method: 'POST', body: { blocked: !u.is_blocked } }); T.toast(u.is_blocked ? 'Blokdan chiqarildi' : 'Bloklandi', 'success'); await drawUsers(); }, u.is_blocked ? 'Blokdan chiqarish' : 'Bloklash', !u.is_blocked); });
    qa('[data-uadmin]', el => T.confirm('Admin qilish', `Telegram ID ${el.dataset.uadmin} admin huquqiga ega bo'ladi.`, async () => { await api('/admins', { method: 'POST', body: { telegram_id: el.dataset.uadmin } }); T.toast('Admin qo\'shildi', 'success'); await drawUsers(); }, 'Admin qilish'));
    qa('[data-uadminrm]', el => T.confirm('Adminlikdan olish', "Foydalanuvchi admin huquqidan mahrum bo'ladi.", async () => { await api('/admins/' + el.dataset.uadminrm, { method: 'DELETE' }); T.toast('Admin olib tashlandi', 'success'); await drawUsers(); }, 'Olish', true));
  }
  async function openAdmins() {
    const r = await api('/admins');
    T.modal({ title: 'Administratorlar', wide: true, body: `<div class="stack sm">${r.admins.map(a => `<div class="ad-row"><div class="main"><div><div class="t">${esc(a.name)} ${a.username ? '· @' + esc(a.username) : ''}</div><div class="s">Telegram ID: ${a.telegram_id} · ${a.role === 'super_admin' ? 'Bosh admin (ENV)' : 'Admin'}</div></div>${a.removable ? `<button class="btn btn-danger btn-sm" data-rmadm="${a.user_id}">${icon('trash', 14)} Olish</button>` : '<span class="badge info">Bosh admin</span>'}</div></div>`).join('')}</div>
      <div class="aw-form" style="margin-top:12px"><div class="field" style="margin:0"><label>Yangi admin (Telegram ID yoki @username)</label><input class="input" id="newAdmin" placeholder="123456789 yoki @username"></div><button class="btn btn-primary" id="addAdminBtn">${icon('plus', 16)} Admin qo'shish</button><div class="small muted">Foydalanuvchi avval bot yoki Mini App'ni ochgan bo'lishi kerak.</div></div>`, actions: [{ text: 'Yopish', className: 'btn-ghost' }] });
    const add = document.querySelector('#addAdminBtn'); if (add) add.onclick = async () => { const v = document.querySelector('#newAdmin').value.trim(); if (!v) return T.toast('ID yoki username kiriting', 'error'); try { await api('/admins', { method: 'POST', body: { telegram_id: v } }); T.toast('Admin qo\'shildi', 'success'); T.closeModal(); await openAdmins(); if (section === 'users') drawUsers(); } catch (e) { T.toast(e.message, 'error'); } };
    document.querySelectorAll('[data-rmadm]').forEach(el => el.onclick = async () => { try { await api('/admins/' + el.dataset.rmadm, { method: 'DELETE' }); T.toast('Admin olib tashlandi', 'success'); T.closeModal(); await openAdmins(); if (section === 'users') drawUsers(); } catch (e) { T.toast(e.message, 'error'); } });
  }

  // ----------------------------- BOTS -----------------------------
  async function drawBots() {
    T.skeleton(app, 3);
    const r = await api('/bots');
    app.innerHTML = `${topbar('Botlar boshqaruvi')}<div class="stack fade-in">${head('Yaratilgan botlar', `Jami: ${r.bots.length} ta (o'chirilganlar bilan)`)}
      ${r.bots.map(b => `<div class="card ${b.deleted ? '' : 'glow'}" style="${b.deleted ? 'opacity:.6' : ''}"><div class="ad-bot-head"><div class="ad-bot-ico">${b.type_emoji}</div><div class="grow"><div class="row between"><div class="grow"><div class="bold" style="font-size:15px">${esc(b.name)} ${b.deleted ? '<span class="badge">O\'chirilgan</span>' : ''}</div><div class="small" style="color:#7dd3fc">@${esc(b.username)} · ${esc(b.type_name)}</div></div>${badge(b.effective_status)}</div>
        <div class="small muted" style="margin-top:6px">Egasi: ${esc(b.owner.name)} ${b.owner.username ? '(@' + esc(b.owner.username) + ')' : ''} · ID ${b.owner.telegram_id}</div>
        <div class="row wrap" style="gap:6px;margin-top:7px"><span class="badge">${b.is_trial ? '🎁 Sinov' : '💳 Oylik'}</span><span class="badge ${b.days_left ? 'info' : 'err'}">${icon('clock', 12)} ${b.days_left} kun</span><span class="badge">${dt(b.subscription_end)} gacha</span></div>
        ${b.mini_app_url ? `<div class="ad-code" style="margin-top:7px">${esc(b.mini_app_url)}</div>` : ''}
        ${!b.deleted ? `<div class="ad-actions">${b.effective_status === 'suspended' ? `<button class="btn btn-primary btn-sm" data-bresume="${b.id}">${icon('play', 15)} Qayta ishga tushirish</button>` : `<button class="btn btn-ghost btn-sm" data-bsuspend="${b.id}">${icon('pause', 15)} To'xtatib turish</button>`}<button class="btn btn-ghost btn-sm" data-bextend="${b.id}">${icon('calendar', 15)} Uzaytirish</button><button class="btn btn-danger btn-sm" data-bdel="${b.id}">${icon('trash', 15)} O'chirish</button></div>` : ''}
      </div></div></div>`).join('') || '<div class="ad-empty">Botlar yo\'q.</div>'}</div>`;
    hookTop();
    qa('[data-bsuspend]', el => T.confirm("Botni to'xtatib turish", "Bot vaqtincha to'xtatiladi. Egasi uni qayta ishga tushira olmaydi — buni faqat admin qiladi.", async () => { await api(`/bots/${el.dataset.bsuspend}/suspend`, { method: 'POST' }); T.toast("Bot to'xtatildi", 'success'); await drawBots(); }, "To'xtatish", true));
    qa('[data-bresume]', el => { (async () => { const b = el; busy(b, true); try { const rr = await api(`/bots/${el.dataset.bresume}/resume`, { method: 'POST' }); T.toast(rr.started ? 'Bot ishga tushdi' : (rr.error || 'Bot ishga tushmadi'), rr.started ? 'success' : 'warning', 4200); await drawBots(); } catch (e) { T.toast(e.message, 'error'); busy(b, false); } })(); });
    qa('[data-bextend]', el => T.modal({ title: 'Obunani uzaytirish', body: `<div class="field"><label>Necha kun qo'shiladi?</label><input class="input" id="extDays" type="number" min="1" max="3650" value="30"></div><p class="small muted">Bot to'xtatilgan yoki muddati tugagan bo'lsa, qayta ishga tushiriladi.</p>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: "Qo'shish", className: 'btn-primary', onClick: async () => { const days = Number(document.querySelector('#extDays').value); const rr = await api(`/bots/${el.dataset.bextend}/extend`, { method: 'POST', body: { days } }); T.toast(`+${days} kun qo'shildi`, 'success'); await drawBots(); } }] }));
    qa('[data-bdel]', el => T.confirm("Botni o'chirish", "Bot butunlay o'chiriladi, token xavfsiz o'chiriladi. Bu amalni qaytarib bo'lmaydi.", async () => { await api('/bots/' + el.dataset.bdel, { method: 'DELETE' }); T.toast("Bot o'chirildi", 'success'); await drawBots(); }, "O'chirish", true));
  }

  // ----------------------------- PAYMENTS & ORDERS -----------------------------
  async function drawPayments() {
    T.skeleton(app, 3);
    let bodyHtml = '';
    if (state.payTab === 'payments') {
      const r = await api('/payments');
      bodyHtml = `<div class="ad-tbl">${r.payments.map(p => `<div class="ad-row"><div class="main"><div class="grow"><div class="t">#${p.id} · ${esc(p.description)}</div><div class="s">${esc(p.user_name || '')} ${p.username ? '@' + esc(p.username) : ''} · ID ${p.telegram_id} · ${dt(p.created_at)}</div></div><div style="text-align:right"><div class="amt">${money(p.amount_som)}</div>${badge(p.status)}</div></div><div class="foot"><span class="badge">${esc(p.purpose)}</span><span class="badge">${esc(p.provider)}</span>${p.stars ? `<span class="badge info">${p.stars} ⭐</span>` : ''}${p.bonus_som ? `<span class="badge ok">+${money(p.bonus_som)} bonus</span>` : ''}</div></div>`).join('') || '<div class="ad-empty">To\'lovlar yo\'q.</div>'}</div>`;
    } else {
      const r = await api('/orders', { params: { order_type: state.orderType } });
      bodyHtml = `<div class="ad-toolbar"><select class="select" id="ordType"><option value="">Barcha buyurtmalar</option>${[['donate', 'Donate'], ['payment', "To'lov"], ['smm', 'SMM']].map(([k, l]) => `<option value="${k}" ${state.orderType === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
        <div class="ad-tbl">${r.orders.map(o => `<div class="ad-row"><div class="main"><div class="grow"><div class="t">#${o.id} · ${esc(o.item_name)} ${o.quantity > 1 ? '× ' + o.quantity : ''}</div><div class="s">${esc(o.user_name || '')} ${o.username ? '@' + esc(o.username) : ''} · Bot: ${esc(o.bot_name)} (@${esc(o.bot_username)}) · ${dt(o.created_at)}</div>${o.link ? `<div class="s">Havola: ${esc(o.link)}</div>` : ''}${o.status_note ? `<div class="s">${esc(o.status_note)}</div>` : ''}</div><div style="text-align:right"><div class="amt">${money(o.total_som)}</div>${badge(o.status, o.status_label)}</div></div>
          <div class="foot"><span class="badge info">${esc(o.order_type)}</span><span class="badge">${o.stars} ⭐</span>${o.discount_som ? `<span class="badge ok">−${money(o.discount_som)}</span>` : ''}${o.category_name ? `<span class="badge">${esc(o.category_name)}</span>` : ''}</div>
          ${o.status !== 'pending_payment' ? `<div class="row wrap" style="margin-top:9px;gap:7px"><select class="select" style="flex:1;min-width:140px;padding:8px 30px 8px 10px;font-size:12.5px" data-ostatus="${o.id}">${Object.keys(STATUS_LABELS).filter(k => k !== 'pending_payment').map(k => `<option value="${k}" ${o.status === k ? 'selected' : ''}>${STATUS_LABELS[k]}</option>`).join('')}</select><button class="btn btn-ghost btn-sm" data-osave="${o.id}">${icon('check', 15)} Saqlash</button>${o.order_type === 'smm' ? `<button class="btn btn-soft btn-sm" data-oretry="${o.id}">${icon('refresh', 15)} API qayta yuborish</button>` : ''}</div>` : ''}</div>`).join('') || '<div class="ad-empty">Buyurtmalar yo\'q.</div>'}</div>`;
    }
    app.innerHTML = `${topbar("To'lovlar va buyurtmalar")}<div class="stack fade-in">${head("To'lovlar va buyurtmalar")}
      <div class="tabs"><button class="tab ${state.payTab === 'payments' ? 'active' : ''}" data-ptab="payments">Maker to'lovlari</button><button class="tab ${state.payTab === 'orders' ? 'active' : ''}" data-ptab="orders">Bot buyurtmalari</button></div>${bodyHtml}</div>`;
    hookTop();
    qa('[data-ptab]', el => { state.payTab = el.dataset.ptab; drawPayments(); });
    const ot = $$('ordType'); if (ot) ot.onchange = () => { state.orderType = ot.value; drawPayments(); };
    qa('[data-osave]', async el => { const id = el.dataset.osave, sel = app.querySelector(`[data-ostatus="${id}"]`); busy(el, true); try { await api(`/orders/${id}/status`, { method: 'POST', body: { status: sel.value } }); T.toast('Buyurtma holati yangilandi', 'success'); await drawPayments(); } catch (e) { busy(el, false); T.toast(e.message, 'error'); } });
    qa('[data-oretry]', async el => { busy(el, true); try { await api(`/orders/${el.dataset.oretry}/retry-smm`, { method: 'POST' }); T.toast('Buyurtma API orqali qayta yuborildi', 'success'); await drawPayments(); } catch (e) { busy(el, false); T.toast(e.message, 'error'); } });
  }

  // ----------------------------- CHANNELS -----------------------------
  const KIND_META = {
    mandatory: ['megaphone', 'Majburiy obuna kanallari', "Botdan foydalanishdan oldin foydalanuvchi shu kanallarga obuna bo'lishi shart. Bot kanalda administrator bo'lishi kerak."],
    promo: ['ticket', 'Promokod kanali', "Yangi promokod yaratilganda e'lon avtomatik shu kanalga yuboriladi."],
    orders: ['card', 'Buyurtmalar kanali', "Yangi buyurtmalar, to'lovlar va holat o'zgarishlari shu kanalga avtomatik yuboriladi."],
  };
  function scopeSelect(idSel) { return `<select class="select" id="${idSel}">${state.scopes.map(s => `<option value="${esc(s.scope)}" ${state.scope === s.scope ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select>`; }
  async function drawChannels() {
    T.skeleton(app, 3);
    const r = await api('/channels', { params: { scope: state.scope } }); state.scopes = r.scopes; state.channels = r.channels;
    const kind = state.channelKind, meta = KIND_META[kind], list = state.channels.filter(c => c.kind === kind);
    app.innerHTML = `${topbar('Kanallar sozlamalari')}<div class="stack fade-in">${head('Kanallar', 'Har bir bot uchun alohida sozlanadi')}
      <div class="ad-scope-row"><span class="small muted">Bot:</span>${scopeSelect('scopeSel')}</div>
      <div class="chips">${Object.keys(KIND_META).map(k => `<button class="chip ${k === kind ? 'active' : ''}" data-ckind2="${k}">${KIND_META[k][1].split(' ')[0]} (${state.channels.filter(c => c.kind === k).length})</button>`).join('')}</div>
      <div class="ad-row"><div class="row" style="align-items:flex-start"><div class="ad-bot-ico">${icon(meta[0], 20)}</div><div><div class="bold" style="font-size:14px">${meta[1]}</div><div class="small muted" style="line-height:1.5;margin-top:3px">${meta[2]}</div></div></div></div>
      <div class="stack sm">${list.map(c => `<div class="ad-row" style="${c.enabled ? '' : 'opacity:.6'}"><div class="main"><div class="grow"><div class="t">${esc(c.title || c.username || c.chat_id)}</div><div class="s">${c.username ? '@' + esc(c.username) + ' · ' : ''}ID: ${esc(c.chat_id)}${c.invite_link ? ' · shaxsiy taklif havolasi mavjud' : ''}</div></div>${badge(c.enabled ? 'ok' : 'stopped', c.enabled ? 'Yoqilgan' : "O'chirilgan")}</div>
        <div class="ad-actions"><button class="btn btn-ghost btn-sm" data-ctest2="${c.id}">${icon('refresh', 15)} Ulanishni tekshirish</button><button class="btn btn-ghost btn-sm" data-cedit2="${c.id}">${icon('edit', 15)} Tahrir</button><button class="btn btn-ghost btn-sm" data-ctoggle2="${c.id}">${c.enabled ? "O'chirish" : 'Yoqish'}</button><button class="btn btn-danger btn-sm" data-cdel2="${c.id}">${icon('trash', 15)}</button></div></div>`).join('') || '<div class="ad-empty">Bu turda kanal yo\'q.</div>'}</div>
      ${state.addingChannel ? `<div class="aw-form"><div class="field"><label>Kanal turi</label><select class="select" id="chKind"><option value="mandatory" ${kind === 'mandatory' ? 'selected' : ''}>Majburiy obuna</option><option value="promo" ${kind === 'promo' ? 'selected' : ''}>Promokod kanali</option><option value="orders" ${kind === 'orders' ? 'selected' : ''}>Buyurtmalar kanali</option></select></div><div class="field"><label>Kanal ID yoki @username</label><input class="input" id="chId" placeholder="-1001234567890 yoki @kanalim"></div><div class="row"><button class="btn btn-primary grow" id="chSave">${icon('check', 17)} Qo'shish va tekshirish</button><button class="btn btn-ghost" id="chCancel">Bekor</button></div><div class="ad-note">Botni kanalga qo'shib, administrator huquqlarini bering: kanalni boshqarish, foydalanuvchilarni taklif qilish. Ulanish avtomatik tekshiriladi.</div></div>` : `<button class="btn btn-primary btn-block" id="chAdd">${icon('plus', 18)} Kanal qo'shish</button>`}
    </div>`;
    hookTop();
    const ss = $$('scopeSel'); if (ss) ss.onchange = () => { state.scope = ss.value; state.addingChannel = false; drawChannels(); };
    qa('[data-ckind2]', el => { state.channelKind = el.dataset.ckind2; state.addingChannel = false; drawChannels(); });
    click('chAdd', () => { state.addingChannel = true; drawChannels(); }); click('chCancel', () => { state.addingChannel = false; drawChannels(); });
    click('chSave', async btn => { const chat = $$('chId').value.trim(), k = $$('chKind').value; if (!chat) return T.toast('Kanal ID yoki username kiriting', 'error'); busy(btn, true, 'Tekshirilmoqda...'); try { const rr = await api('/channels', { method: 'POST', body: { scope: state.scope, kind: k, chat_id: chat } }); T.toast('Kanal ulandi: ' + rr.channel.title, 'success'); state.channelKind = k; state.addingChannel = false; await drawChannels(); } catch (e) { T.toast(e.message, 'error', 4500); busy(btn, false); } });
    qa('[data-ctest2]', async el => { busy(el, true); try { const rr = await api(`/channels/${el.dataset.ctest2}/test`, { method: 'POST' }); T.toast(rr.message || 'Ulanish ishlaydi', 'success'); await drawChannels(); } catch (e) { busy(el, false); T.toast(e.message, 'error'); } });
    qa('[data-ctoggle2]', el => { const c = state.channels.find(x => x.id == el.dataset.ctoggle2); return api(`/channels/${c.id}`, { method: 'PATCH', body: { enabled: !c.enabled } }).then(drawChannels); });
    qa('[data-cedit2]', el => { const c = state.channels.find(x => x.id == el.dataset.cedit2); T.modal({ title: 'Kanalni tahrirlash', body: `<div class="field"><label>Yangi kanal ID yoki @username</label><input class="input" id="edCh" value="${esc(c.chat_id)}"></div>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: 'Saqlash va tekshirish', className: 'btn-primary', onClick: async () => { await api(`/channels/${c.id}`, { method: 'PATCH', body: { chat_id: document.querySelector('#edCh').value.trim() } }); T.toast('Kanal yangilandi', 'success'); await drawChannels(); } }] }); });
    qa('[data-cdel2]', el => T.confirm("Kanalni o'chirish", "Kanal sozlamasi o'chiriladi.", async () => { await api('/channels/' + el.dataset.cdel2, { method: 'DELETE' }); T.toast("Kanal o'chirildi", 'success'); await drawChannels(); }, "O'chirish", true));
  }

  // ----------------------------- PROMO CODES -----------------------------
  async function drawPromos() {
    T.skeleton(app, 3);
    const r = await api('/promo-codes', { params: { scope: state.scope } }); state.scopes = r.scopes; state.promos = r.promo_codes;
    app.innerHTML = `${topbar('Promokodlar')}<div class="stack fade-in">${head('Promokodlar', "Har bir bot uchun alohida, Promokod kanaliga avtomatik e'lon")}
      <div class="ad-scope-row"><span class="small muted">Bot:</span>${scopeSelect('scopeSel')}</div>
      <div class="aw-form"><div class="row"><div class="field grow"><label>Kod (bo'sh — avtomatik)</label><input class="input" id="pCode" placeholder="MASALAN: YOZ2026" maxlength="30"></div><div class="field" style="width:45%"><label>Turi</label><select class="select" id="pKind"><option value="percent">Chegirma %</option><option value="fixed">Chegirma so'm</option><option value="bonus">Bonus % (hisob to'ldirish)</option></select></div></div>
        <div class="row"><div class="field grow"><label>Qiymat</label><input class="input" id="pValue" type="number" min="1" placeholder="10"></div><div class="field grow"><label>Foydalanish limiti</label><input class="input" id="pLimit" type="number" min="1" value="100"></div></div>
        <div class="field"><label>Muddat (ixtiyoriy)</label><input class="input" id="pExpire" type="datetime-local"></div>
        <button class="btn btn-primary btn-block" id="pCreate">${icon('send', 17)} Yaratish va kanalga e'lon qilish</button><div class="ad-note">Percent/fixed — obuna va buyurtmalarga chegirma. Bonus — hisobni to'ldirishga qo'shimcha foiz. Yaratilgandan so'ng promokod tanlangan botning Promokod kanaliga avtomatik yuboriladi.</div></div>
      <div class="ad-tbl">${state.promos.map(p => `<div class="ad-row" style="${p.active ? '' : 'opacity:.6'}"><div class="main"><div class="grow"><div class="t" style="letter-spacing:.6px">${esc(p.code)}</div><div class="s">${esc(p.description)} · ${esc(p.scope === 'maker' ? 'Maker Bot' : p.scope)}</div></div>${badge(p.active ? 'ok' : 'stopped', p.active ? 'Faol' : "O'chirilgan")}</div>
        <div class="ad-actions"><button class="btn btn-ghost btn-sm" data-ptoggle2="${p.id}">${p.active ? "O'chirish" : 'Yoqish'}</button><button class="btn btn-ghost btn-sm" data-pedit2="${p.id}">${icon('edit', 15)} Limit</button><button class="btn btn-danger btn-sm" data-pdel2="${p.id}">${icon('trash', 15)} O'chirish</button></div></div>`).join('') || '<div class="ad-empty">Bu bot uchun promokodlar yo\'q.</div>'}</div>
    </div>`;
    hookTop();
    const ss = $$('scopeSel'); if (ss) ss.onchange = () => { state.scope = ss.value; drawPromos(); };
    click('pCreate', async btn => { const body = { scope: state.scope, code: $$('pCode').value.trim(), kind: $$('pKind').value, value: Number($$('pValue').value), max_uses: Number($$('pLimit').value || 100), expires_at: $$('pExpire').value ? new Date($$('pExpire').value).toISOString() : null }; if (!body.value) return T.toast('Qiymat kiriting', 'error'); busy(btn, true, 'Yaratilmoqda...'); try { const rr = await api('/promo-codes', { method: 'POST', body }); T.toast(rr.announcement_sent ? "Promokod yaratildi va kanalga e'lon qilindi" : "Promokod yaratildi. " + (rr.note || ''), rr.announcement_sent ? 'success' : 'warning', 4500); await drawPromos(); } catch (e) { T.toast(e.message, 'error', 4500); busy(btn, false); } });
    qa('[data-ptoggle2]', el => { const p = state.promos.find(x => x.id == el.dataset.ptoggle2); return api(`/promo-codes/${p.id}`, { method: 'PATCH', body: { active: !p.active } }).then(drawPromos); });
    qa('[data-pedit2]', el => { const p = state.promos.find(x => x.id == el.dataset.pedit2); T.modal({ title: 'Promokod limiti', body: `<div class="field"><label>Maksimal foydalanish (ishlatilgan: ${p.used_count})</label><input class="input" id="edPL" type="number" min="${p.used_count}" value="${p.max_uses}"></div>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: 'Saqlash', className: 'btn-primary', onClick: async () => { await api(`/promo-codes/${p.id}`, { method: 'PATCH', body: { max_uses: Number(document.querySelector('#edPL').value) } }); T.toast('Yangilandi', 'success'); await drawPromos(); } }] }); });
    qa('[data-pdel2]', el => T.confirm("Promokodni o'chirish", "Promokod o'chiriladi.", async () => { await api('/promo-codes/' + el.dataset.pdel2, { method: 'DELETE' }); T.toast("O'chirildi", 'success'); await drawPromos(); }, "O'chirish", true));
  }

  // ----------------------------- REFERRALS -----------------------------
  async function drawReferrals() {
    T.skeleton(app, 3);
    let r;
    try { r = await api('/referrals', { params: { scope: state.scope } }); } catch (e) { if (e.status === 404) { state.scope = 'maker'; r = await api('/referrals', { params: { scope: 'maker' } }); } else throw e; }
    state.scopes = r.scopes; state.referral = r; const s = r.setting, su = r.summary;
    app.innerHTML = `${topbar('Referal tizimi')}<div class="stack fade-in">${head('Referal tizimi', 'Har bir bot uchun alohida foiz va hisobot')}
      <div class="ad-scope-row"><span class="small muted">Bot:</span><select class="select" id="scopeSel">${r.scopes.map(x => `<option value="${esc(x.scope)}" ${state.scope === x.scope ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select></div>
      <div class="card"><div class="row between"><div><div class="bold" style="font-size:14px">Referal tizimi</div><div class="small muted">O'chirilsa yangi komissiyalar hisoblanmaydi</div></div><button class="switch ${s.enabled ? 'on' : ''}" id="refSwitch" aria-label="Yoqish"></button></div>
        <div class="split" style="margin-top:12px"><div class="field" style="margin:0"><label>Komissiya foizi (%)</label><input class="input" id="refPct" type="number" min="0" max="80" value="${s.percent}"></div><div class="field" style="margin:0"><label>Kutish soati</label><input class="input" id="refHold" type="number" min="0" max="720" value="${s.hold_hours}"></div></div>
        <button class="btn btn-primary btn-block" id="refSave" style="margin-top:11px">${icon('check', 17)} Saqlash</button><div class="small muted" style="margin-top:8px">Yangi botlar uchun standart foiz: ${cfg.settings.default_referral_percent}%. Har bir bot uchun bu yerda alohida belgilanadi.</div></div>
      <div class="ad-kpis"><div class="ad-kpi">${icon('gift', 20)}<div class="v">${money(su.total)}</div><div class="l">Jami komissiya (${su.count} ta)</div></div><div class="ad-kpi cyan">${icon('clock', 20)}<div class="v">${money(su.pending)}</div><div class="l">Kutilayotgan daromad</div></div><div class="ad-kpi indigo">${icon('check', 20)}<div class="v">${money(su.available)}</div><div class="l">Balansga qo'shilgan</div></div></div>
      <div class="ad-tbl">${(r.commissions || []).map(c => `<div class="ad-row"><div class="main"><div class="grow"><div class="t">${esc(c.description || 'Komissiya')}</div><div class="s">Referal egasi: ${esc(c.referrer)} ${c.referrer_username ? '@' + esc(c.referrer_username) : ''} → taklif qilingan: ${esc(c.referred)} · ${dt(c.created_at)}</div></div><div style="text-align:right"><div class="amt" style="color:#7dd3fc">${money(c.amount)}</div>${badge(c.status)}</div></div><div class="foot"><span class="badge">Baza: ${money(c.base_amount)}</span><span class="badge">${c.percent}%</span><span class="badge">Qo'shilish: ${dt(c.available_at)}</span></div></div>`).join('') || '<div class="ad-empty">Bu botda hozircha referal komissiyalari yo\'q.</div>'}</div>
    </div>`;
    hookTop();
    const ss = $$('scopeSel'); if (ss) ss.onchange = () => { state.scope = ss.value; drawReferrals(); };
    click('refSwitch', async () => { await api('/referrals/settings', { method: 'PUT', body: { scope: state.scope, enabled: !s.enabled } }); T.toast("Holat o'zgartirildi", 'success'); await drawReferrals(); });
    click('refSave', async btn => { busy(btn, true); try { await api('/referrals/settings', { method: 'PUT', body: { scope: state.scope, percent: Number($$('refPct').value), hold_hours: Number($$('refHold').value) } }); T.toast('Referal sozlamalari saqlandi', 'success'); await drawReferrals(); } catch (e) { busy(btn, false); T.toast(e.message, 'error'); } });
  }

  // ----------------------------- SUPPORT -----------------------------
  async function drawSupport() {
    T.skeleton(app, 3);
    const r = await api('/support'); state.support = r.tickets;
    app.innerHTML = `${topbar('Murojaatlar')}<div class="stack fade-in">${head('Adminga murojaatlar', `Ochiq: ${r.tickets.filter(t => t.status !== 'closed').length} ta`)}
      ${r.tickets.map(t => `<div class="card"><div class="row between"><div><b>#${t.id} · ${esc(t.user.full_name || t.user.first_name)}</b> <span class="small muted">${t.user.username ? '@' + esc(t.user.username) : ''} · ID ${t.user.telegram_id}</span></div>${badge(t.status, t.status === 'open' ? 'Yangi' : t.status === 'answered' ? 'Javob berilgan' : 'Yopilgan')}</div>
        <div class="small muted" style="margin-top:3px">${esc(t.subject)} · ${dt(t.updated_at)}</div>
        <div class="ad-thread">${(t.messages || []).map(m => `<div class="ad-msg ${m.sender === 'user' ? 'user' : 'admin'}">${esc(m.text)}<div class="tiny dim" style="margin-top:4px;text-align:${m.sender === 'user' ? 'right' : 'left'}">${m.sender === 'user' ? 'Foydalanuvchi' : 'Admin'} · ${dt(m.created_at)}</div></div>`).join('')}</div>
        ${t.status !== 'closed' ? `<div class="field" style="margin:0"><label>Javob yozish</label><textarea class="textarea" id="reply-${t.id}" placeholder="Javobingiz foydalanuvchiga bot chatida va Mini App'da yuboriladi..." style="min-height:70px"></textarea></div><div class="ad-actions"><button class="btn btn-primary btn-sm" data-sreply="${t.id}">${icon('send', 15)} Javob yuborish</button><button class="btn btn-ghost btn-sm" data-sclose="${t.id}">Murojaatni yopish</button></div>` : `<div class="small muted">Murojaat yopilgan. Tarix saqlangan.</div>`}</div>`).join('') || '<div class="ad-empty">Murojaatlar yo\'q.</div>'}
    </div>`;
    hookTop();
    qa('[data-sreply]', async btn => { const id = btn.dataset.sreply, ta = $$('reply-' + id), text = ta.value.trim(); if (!text) return T.toast('Javob yozing', 'error'); busy(btn, true); try { const rr = await api(`/support/${id}/reply`, { method: 'POST', body: { message: text } }); T.toast(rr.delivered ? 'Javob yuborildi' : "Javob saqlandi, lekin foydalanuvchiga yuborib bo'lmadi", rr.delivered ? 'success' : 'warning', 4200); await drawSupport(); } catch (e) { busy(btn, false); T.toast(e.message, 'error'); } });
    qa('[data-sclose]', el => T.confirm('Murojaatni yopish', "Murojaat yopiladi. Foydalanuvchi tarixni ko'ra oladi.", async () => { await api(`/support/${el.dataset.sclose}/close`, { method: 'POST' }); T.toast('Murojaat yopildi', 'success'); await drawSupport(); }, 'Yopish'));
  }

  // ----------------------------- BROADCAST -----------------------------
  async function drawBroadcast() {
    T.skeleton(app, 2);
    const r = await api('/broadcasts'); const st = state.stats || await api('/stats').catch(() => null);
    app.innerHTML = `${topbar("Ommaviy xabar")}<div class="stack fade-in">${head("Ommaviy xabar yuborish", "Barcha faol foydalanuvchilarga Maker bot orqali")}
      <div class="card"><textarea class="textarea" id="bcText" placeholder="Xabar matni (HTML formatlash: <b>, <i>, <a href='...'>...)" maxlength="4000" style="min-height:120px"></textarea><button class="btn btn-primary btn-block" id="bcSend" style="margin-top:11px">${icon('send', 17)} Yuborish${st ? ` (${fmt(st.users_total - st.users_blocked)} ta faol foydalanuvchi)` : ''}</button><div class="ad-note" style="margin-top:10px">Xabar bloklanmagan foydalanuvchilarga yuboriladi. Yuborish jarayoni fonda davom etadi, natijani quyida kuzatasiz.</div></div>
      <div class="stack sm">${(r.broadcasts || []).map(b => `<div class="ad-row"><div class="main"><div class="grow"><div class="t">${esc(b.text.slice(0, 90))}${b.text.length > 90 ? '…' : ''}</div><div class="s">${dt(b.created_at)} · ${b.sent} yuborildi · ${b.failed} xatolik · jami ${b.total}</div></div>${badge(b.status === 'done' ? 'ok' : b.status === 'running' ? 'warn' : 'err', b.status === 'done' ? 'Yakunlangan' : b.status === 'running' ? 'Yuborilmoqda' : 'Xatolik')}</div></div>`).join('') || '<div class="ad-empty">Hali ommaviy xabar yuborilmagan.</div>'}</div>
    </div>`;
    hookTop();
    click('bcSend', () => { const text = $$('bcText').value.trim(); if (!text) return T.toast('Xabar matnini kiriting', 'error'); T.confirm("Xabarni yuborish", "Xabar barcha bloklanmagan foydalanuvchilarga yuboriladi. Davom etamizmi?", async () => { const rr = await api('/broadcast', { method: 'POST', body: { text } }); T.toast(`Yuborish boshlandi: ${rr.total} ta foydalanuvchi`, 'success'); await drawBroadcast(); }, "Yuborish"); });
  }

  // ----------------------------- SETTINGS -----------------------------
  async function drawSettings() {
    T.skeleton(app, 3);
    const [c, t, sys] = await Promise.all([api('/config'), api('/bot-types'), api('/system')]); cfg = c;
    const s = c.settings;
    app.innerHTML = `${topbar('Narxlar va sozlamalar')}<div class="stack fade-in">${head('Narxlar va sozlamalar', 'Har bir bot narxi, sinov muddati, referal va texnik rejim')}
      <div class="card"><div class="card-title">${icon('card', 18)} Oylik obuna narxlari (30 kun)</div>
        ${t.bot_types.map(b => `<div class="ad-price-row"><div class="pe">${b.emoji}</div><div class="pn">${esc(b.name)}<small>${esc(b.key)}</small></div><input class="input" type="number" min="1000" max="10000000" step="500" value="${b.price}" data-price="${b.key}"><button class="btn btn-ghost btn-sm" data-psave="${b.key}">Saqlash</button></div>`).join('')}
        <div class="small muted" style="margin-top:10px">Narx o'zgarishi yangi to'lovlarga qo'llanadi. Amaldagi obunalar muddati o'zgarmaydi.</div></div>
      <div class="card"><div class="card-title">${icon('settings', 18)} Umumiy sozlamalar</div>
        <div class="split"><div class="field"><label>Bepul sinov (kun)</label><input class="input" id="setTrial" type="number" min="1" max="90" value="${s.trial_days}"></div><div class="field"><label>Obuna davri (kun)</label><input class="input" id="setSub" type="number" min="1" max="365" value="${s.subscription_days}"></div></div>
        <div class="split"><div class="field"><label>Standart referal foizi (%)</label><input class="input" id="setRef" type="number" min="0" max="80" value="${s.default_referral_percent}"></div><div class="field"><label>Komissiya kutish soati</label><input class="input" id="setHold" type="number" min="0" max="720" value="${s.referral_hold_hours}"></div></div>
        <div class="field"><label>1 Telegram Stars qiymati (so'm)</label><input class="input" id="setRate" type="number" min="50" max="1000" value="${s.star_rate_som}"><div class="small muted" style="margin-top:4px">Obuna va buyurtma narxini Stars'ga aylantirishda ishlatiladi. Topup paketlaridagi Stars miqdori alohida belgilangan.</div></div>
        <button class="btn btn-primary btn-block" id="genSave">${icon('check', 17)} Umumiy sozlamalarni saqlash</button></div>
      <div class="card"><div class="card-title">${icon('wrench', 18)} Texnik ish rejimi</div>
        <div class="row between" style="margin-bottom:10px"><div><div class="bold" style="font-size:14px">Texnik ish rejimi</div><div class="small muted">Yoqilsa foydalanuvchilar botlardan foydalana olmaydi (adminlar va bot egalari boshqaruvi ochiq)</div></div><button class="switch ${s.maintenance_mode ? 'on' : ''}" id="maintSwitch" aria-label="Texnik rejim"></button></div>
        <div class="field"><label>Foydalanuvchilarga ko'rsatiladigan xabar</label><textarea class="textarea" id="maintText" maxlength="500">${esc(s.maintenance_text || '')}</textarea></div>
        <button class="btn btn-primary btn-block" id="maintSave">${icon('check', 17)} Texnik rejim sozlamalarini saqlash</button></div>
      <div class="card"><div class="card-title">${icon('shield', 18)} Administratorlar</div><div class="small muted" style="margin-bottom:10px">Tizimda ${sys.live_instances} ta bot jarayoni ishlayapti. Admin qo'shish, o'chirish va huquqlarni boshqarish.</div><button class="btn btn-ghost btn-block" id="adminsBtn2">${icon('users', 17)} Adminlarni boshqarish</button></div>
      <button class="btn btn-ghost btn-block" id="openSystem">${icon('chart', 17)} Tizim holatini ko'rish</button>
    </div>`;
    hookTop();
    qa('[data-psave]', async btn => { const key = btn.dataset.psave, inp = app.querySelector(`[data-price="${key}"]`); busy(btn, true); try { await api('/bot-types/' + key, { method: 'PUT', body: { price: Number(inp.value) } }); T.toast('Narx saqlandi', 'success'); } catch (e) { T.toast(e.message, 'error'); } busy(btn, false); });
    click('genSave', async btn => { busy(btn, true); try { cfg = await api('/settings', { method: 'PUT', body: { trial_days: Number($$('setTrial').value), subscription_days: Number($$('setSub').value), default_referral_percent: Number($$('setRef').value), referral_hold_hours: Number($$('setHold').value), star_rate_som: Number($$('setRate').value) } }); T.toast('Sozlamalar saqlandi', 'success'); await drawSettings(); } catch (e) { busy(btn, false); T.toast(e.message, 'error'); } });
    click('maintSwitch', async () => { try { const rr = await api('/settings', { method: 'PUT', body: { maintenance_mode: !cfg.settings.maintenance_mode } }); cfg = rr; state.stats = null; T.toast(rr.settings.maintenance_mode ? 'Texnik rejim yoqildi' : "Texnik rejim o'chirildi", 'success'); await drawSettings(); } catch (e) { T.toast(e.message, 'error'); } });
    click('maintSave', async btn => { busy(btn, true); try { const rr = await api('/settings', { method: 'PUT', body: { maintenance_mode: cfg.settings.maintenance_mode, maintenance_text: $$('maintText').value.trim() } }); cfg = rr; T.toast('Texnik rejim matni saqlandi', 'success'); await drawSettings(); } catch (e) { busy(btn, false); T.toast(e.message, 'error'); } });
    click('adminsBtn2', openAdmins); click('openSystem', () => { section = 'system'; state.moreFrom = ''; renderNav(); draw(); });
  }

  // ----------------------------- SYSTEM -----------------------------
  async function drawSystem() {
    T.skeleton(app, 2);
    const sys = await api('/system');
    const item = (label, ok, text) => `<div class="ad-row"><div class="main"><div><div class="t">${esc(label)}</div><div class="s">${esc(text)}</div></div>${badge(ok ? 'ok' : 'err', ok ? 'Ishlayapti' : 'Muammo')}</div></div>`;
    app.innerHTML = `${topbar('Tizim holati')}${backBtn()}<div class="stack fade-in">${head('Tizim holati', `Versiya ${sys.version} · Baza: ${sys.database_dialect}`)}
      <div class="ad-kpis"><div class="ad-kpi">${icon('chart', 20)}<div class="v">${sys.live_instances}</div><div class="l">Tirik bot jarayonlari</div></div><div class="ad-kpi cyan">${icon('bots', 20)}<div class="v">${sys.bots_running} / ${sys.registered_bots}</div><div class="l">Ishlayotgan / ro'yxatdagi botlar</div></div><div class="ad-kpi indigo">${icon('shield', 20)}<div class="v">${sys.maker_bot_running ? 'Onlayn' : 'Oflayn'}</div><div class="l">Maker bot${sys.maker_username ? ' (@' + esc(sys.maker_username) + ')' : ''}</div></div></div>
      <div class="aw-note">Manzil: <b>${esc(sys.webapp_url)}</b>. Barcha maxfiy kalitlar faqat Railway Variables orqali beriladi. DEV_MODE production'da o'chirilgan bo'lishi shart.</div>
      <div class="ad-tbl">${item('Ma\'lumotlar bazasi', sys.db_ok, 'Ulanish va so\'rovlar ishlayapti')}${item('Maker bot', sys.maker_bot_running, sys.maker_bot_running ? 'Polling faol' : 'BOT_TOKEN yoki WEBAPP_URL ni tekshiring')}${item('Rejalashtiruvchi (scheduler)', sys.scheduler_running, 'Obuna muddati, komissiyalar va SMM holatini yangilaydi')}${item('AI integratsiyasi', sys.ai_configured, sys.ai_configured ? 'AI_API_KEY o\'rnatilgan' : 'AI_API_KEY o\'rnatilmagan — AI bot javob bera olmaydi')}${item('SMM integratsiyasi', sys.smm_configured, sys.smm_configured ? 'SMM_API_URL va SMM_API_KEY o\'rnatilgan' : 'SMM API sozlanmagan — avtomatik buyurtmalar qo\'lda bajariladi')}${item('Token shifrlash kaliti', sys.encryption_key_set, sys.encryption_key_set ? 'TOKEN_ENCRYPTION_KEY o\'rnatilgan' : 'TOKEN_ENCRYPTION_KEY yo\'q')}${item('Maker bot tokeni', sys.bot_token_set, sys.bot_token_set ? 'BOT_TOKEN o\'rnatilgan' : 'BOT_TOKEN yo\'q')}${item('DEV_MODE', !sys.dev_mode, sys.dev_mode ? 'Yoqilgan — faqat lokal test uchun, production\'da o\'chiring!' : 'O\'chirilgan (xavfsiz)')}</div>
      <div class="card"><div class="card-title">${icon('settings', 18)} Muhim eslatmalar</div><div class="small muted" style="line-height:1.7">• Railway'da <b>WEBAPP_URL</b> HTTPS manzil bo'lishi shart, aks holda Telegram Mini App va menyu tugmasi ishlamaydi.<br>• <b>TOKEN_ENCRYPTION_KEY</b> ni keyin o'zgartirsangiz, mavjud bot tokenlari ochilmaydi.<br>• Botlar polling rejimida ishlaydi; bitta botdagi xato boshqa botlarga ta'sir qilmaydi.<br>• To'lovlar Telegram Stars orqali serverda tekshiriladi.</div></div>
    </div>`;
    hookTop();
  }

  renderNav && renderNav();
  draw();
})();
