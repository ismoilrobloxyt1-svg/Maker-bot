(function () {
  const T = window.TG;
  const { icon, esc, money, fmt, dt, day } = T;
  const app = document.getElementById('app'), navEl = document.getElementById('nav');
  const api = (path, opts = {}) => T.api('/api/maker' + path, opts);
  let cfg = null, view = 'home', profileView = 'main';
  const state = { bots: [], account: null, profile: null, referral: null, tickets: [], selectedType: null, draft: null, created: null, detail: null, replyTicket: null, promoCode: '', busy: false };

  T.initTelegram();
  const $$ = id => app.querySelector('#' + id);
  function setBusy(btn, busy, text) {
    if (!btn) return; if (busy) { btn.dataset.old = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="btn-spinner"></span> ' + (text || 'Biroz kuting...'); }
    else { btn.disabled = false; if (btn.dataset.old) btn.innerHTML = btn.dataset.old; }
  }
  function topbar(sub = '') {
    return `<div class="topbar"><div class="brand"><div class="brand-mark">${icon('bots', 22)}</div><div><h1>${esc({ home: 'Maker Bot', bots: 'Mening botlarim', create: 'Bot yaratish', account: 'Hisobim', profile: 'Profil', bot: 'Bot boshqaruvi', created: 'Bot tayyor!' }[view] || 'Maker Bot')}</h1><div class="sub">${esc(sub)}</div></div></div><button class="icon-btn" id="topProfile" aria-label="Profil">${T.avatar(cfg.user, 32)}</button></div>`;
  }
  function navItems() {
    return [ ['home', 'home', 'Bosh'], ['bots', 'bots', 'Botlarim'], ['create', 'plus', 'Yaratish'], ['account', 'wallet', 'Hisobim'], ['profile', 'user', 'Profil'] ];
  }
  function renderNav() {
    if (!cfg) return;
    navEl.classList.toggle('hidden', view === 'created');
    navEl.innerHTML = navItems().map(([k, ic, label]) => `<button class="nav-item ${view === k || (view === 'bot' && k === 'bots') ? 'active' : ''}" data-nav="${k}">${icon(ic, 21)}<span>${label}</span></button>`).join('');
  }
  async function refreshCfg() { cfg = await api('/config'); renderNav(); }
  async function go(next, extra = {}) {
    view = next; if (extra.profileView) profileView = extra.profileView;
    T.haptic('light'); renderNav(); await draw();
  }
  navEl.addEventListener('click', e => { const b = e.target.closest('[data-nav]'); if (b) go(b.dataset.nav); });

  async function draw() {
    try {
      if (view === 'home') await drawHome();
      else if (view === 'bots') await drawBots();
      else if (view === 'bot') await drawBot();
      else if (view === 'create') await drawCreate();
      else if (view === 'created') drawCreated();
      else if (view === 'account') await drawAccount();
      else if (view === 'profile') await drawProfile();
    } catch (e) { T.errorBlock(app, e, draw); }
  }

  // ----------------------------- HOME -----------------------------
  async function drawHome() {
    T.skeleton(app, 3);
    const [c, b] = await Promise.all([api('/config'), api('/bots')]);
    cfg = c; state.bots = b.bots; renderNav();
    const recent = state.bots.slice(0, 2);
    app.innerHTML = `${topbar(cfg.maker_url ? 'Rasmiy bot: ' + cfg.maker_url.replace('https://t.me/', '@') : 'Sizning botlaringiz markazi')}
      <div class="stack fade-in">
        <section class="mk-hero"><div class="hello">Xush kelibsiz, ${esc(cfg.user.first_name || 'do\'stim')}</div><h2>O'z Telegram botingizni<br><span class="grad-text">daqiqalarda yarating</span></h2><p>10 xil bot turi, har biri uchun alohida Mini App, majburiy obuna, promokodlar, referal tizimi va admin panel — barchasi bitta joyda.</p><span class="hero-badge">${icon(cfg.trial_eligible ? 'gift' : 'star', 15)} ${cfg.trial_eligible ? `Birinchi botingiz ${cfg.trial_days} kun bepul` : `${cfg.subscription_days} kunlik obuna — ${money(cfg.bot_types[0] ? 5000 : 0)} dan`}</span></section>
        <div class="mk-stats"><div class="mk-stat green"><div class="v">${cfg.bots_count}</div><div class="l">Botlarim</div></div><div class="mk-stat blue"><div class="v" style="font-size:15px;line-height:1.5">${money(cfg.user.balance)}</div><div class="l">Balans</div></div><div class="mk-stat"><div class="v">${cfg.referral_percent}%</div><div class="l">Referal</div></div></div>
        <div class="mk-quick"><button class="qbtn" id="qCreate"><div class="qico">${icon('plus', 21)}</div><div><div class="qt">Yangi bot yaratish</div><div class="qs">Tur tanlang, token yuboring — qolganini biz qilamiz</div></div></button>
          <button class="qbtn" id="qBots"><div class="qico">${icon('bots', 21)}</div><div><div class="qt">Botlarni boshqarish</div><div class="qs">To'xtatish, yoqish, obunani yangilash</div></div></button></div>
        ${recent.length ? `<div class="row between" style="margin-top:4px"><h3 style="font-size:15px">So'nggi botlaringiz</h3><button class="btn btn-ghost btn-sm" id="allBots">Barchasi ${icon('chevron', 14)}</button></div>${recent.map(botCard).join('')}` : `<div class="card glow"><div class="card-title">${icon('sparkles', 18)} Birinchi botni yarating</div><p class="small muted" style="line-height:1.6;margin-bottom:12px">@BotFather'dan token oling, turni tanlang va botingiz 7 kunlik bepul sinov bilan ishga tushadi. Har bir bot uchun alohida Mini App avtomatik ulanadi.</p><button class="btn btn-primary btn-block" id="emptyCreate">${icon('plus', 18)} Bot yaratish</button></div>`}
        <div class="card"><div class="card-title">${icon('shield', 18)} Muhim ma'lumot</div><div class="small muted" style="line-height:1.65">Tokenlar shifrlangan holda saqlanadi. Referal daromadi faqat <b style="color:var(--text)">Profil → Referal orqali pul ishlash</b> bo'limida. Pul yechish funksiyasi mavjud emas — daromad obuna va xizmatlarga ishlatiladi.</div></div>
      </div>`;
    hookCommon();
    const qc = $$('qCreate') || $$('emptyCreate'); if (qc) qc.onclick = () => go('create');
    const qb = $$('qBots'); if (qb) qb.onclick = () => go('bots');
    const ab = $$('allBots'); if (ab) ab.onclick = () => go('bots');
    app.querySelectorAll('[data-bot]').forEach(el => el.onclick = () => openBot(+el.dataset.bot));
  }
  function hookCommon() {
    const tp = $$('topProfile'); if (tp) tp.onclick = () => go('profile', { profileView: 'main' });
    app.querySelectorAll('[data-copy]').forEach(el => el.onclick = e => { e.stopPropagation(); T.copy(el.dataset.copy); });
    app.querySelectorAll('[data-tg]').forEach(el => el.onclick = e => { e.stopPropagation(); try { T.tg.openTelegramLink(el.dataset.tg); } catch (err) { window.open(el.dataset.tg, '_blank'); } });
  }
  const STATUS = { running: ['ok', 'Ishlamoqda'], stopped: ['stopped', "To'xtatilgan"], expired: ['expired', 'Obuna tugagan'], error: ['error', 'Xatolik'], suspended: ['suspended', 'Admin to\'xtatgan'] };
  function statusBadge(s) { const m = STATUS[s] || ['info', s]; return `<span class="badge ${m[0]}">${esc(m[1])}</span>`; }
  function botCard(b) {
    const pct = Math.max(0, Math.min(100, Math.round((b.days_left / 30) * 100)));
    return `<div class="mk-bot" data-bot="${b.id}"><div class="top"><div class="bico">${b.type_emoji}</div><div class="grow"><div class="bname">${esc(b.name)}</div><div class="buser">@${esc(b.username)} · ${esc(b.type_name)}</div></div>${statusBadge(b.effective_status)}</div>
      <div class="meta"><span class="badge">${icon('clock', 12)} ${b.days_left} kun qoldi</span><span class="badge">${b.is_trial ? '🎁 Sinov' : '💳 Oylik'}</span></div>
      <div class="daysbar"><i style="width:${pct}%"></i></div>
      <div class="urlrow"><code>${esc(b.mini_app_url || '')}</code><button class="icon-btn" style="width:32px;height:32px;border-radius:10px" data-copy="${esc(b.mini_app_url || '')}" aria-label="Nusxa">${icon('copy', 15)}</button></div></div>`;
  }

  // ----------------------------- BOTS -----------------------------
  async function drawBots() {
    T.skeleton(app, 3);
    const r = await api('/bots'); state.bots = r.bots;
    app.innerHTML = `${topbar(state.bots.length + ' ta bot')}<div class="stack fade-in">
      <div class="row between"><h2 style="font-size:19px">Botlar ro'yxati</h2><button class="btn btn-primary btn-sm" id="addBot">${icon('plus', 16)} Yangi bot</button></div>
      ${state.bots.length ? state.bots.map(botCard).join('') : T.empty('bots', "Hozircha botlaringiz yo'q", 'Birinchi botni yarating — 7 kunlik bepul sinov bilan.')}
    </div>`;
    hookCommon(); $$('addBot').onclick = () => go('create');
    app.querySelectorAll('[data-bot]').forEach(el => el.onclick = () => openBot(+el.dataset.bot));
  }
  async function openBot(id) { state.detail = null; view = 'bot'; state.detailId = id; renderNav(); await draw(); }
  async function drawBot() {
    T.skeleton(app, 2);
    const b = await api('/bots/' + state.detailId); state.detail = b; renderNav();
    const pct = Math.max(0, Math.min(100, Math.round((b.days_left / 30) * 100)));
    app.innerHTML = `${topbar('@' + b.username)}<div class="stack fade-in">
      <div class="card glow"><div class="row"><div class="mk-bot" style="padding:0;border:0;background:none;flex:1"><div class="bico" style="width:52px;height:52px;font-size:25px">${b.type_emoji}</div></div><div class="grow"><div style="font-size:18px;font-weight:760">${esc(b.name)}</div><div class="small" style="color:#7dd3fc">@${esc(b.username)}</div></div>${statusBadge(b.effective_status)}</div>
        <div class="urlrow"><code>${esc(b.mini_app_url || '')}</code><button class="icon-btn" style="width:32px;height:32px;border-radius:10px" id="copyUrl" aria-label="Nusxa">${icon('copy', 15)}</button></div>
        <div class="mk-stats"><div class="mk-stat green"><div class="v">${b.days_left}</div><div class="l">Kun qoldi</div></div><div class="mk-stat blue"><div class="v" style="font-size:14px;line-height:1.6">${money(b.monthly_price)}</div><div class="l">Oylik narx</div></div><div class="mk-stat"><div class="v">${b.is_trial ? 'Sinov' : 'Oylik'}</div><div class="l">Tarif</div></div></div>
        <div class="daysbar"><i style="width:${pct}%"></i></div>
        <div class="row between small muted" style="margin-top:7px"><span>Obuna: ${b.is_trial ? 'Sinov' : 'Oylik'}</span><span>Tugash: ${dt(b.subscription_end)}</span></div>
        ${b.status_note ? `<div class="aw-note" style="margin-top:10px">${esc(b.status_note)}</div>` : ''}
      </div>
      <div class="split"><button class="btn btn-ghost" id="openTg">${icon('send', 17)} Telegram'da ochish</button><button class="btn btn-ghost" id="copyUrl2">${icon('link', 17)} URL nusxasi</button></div>
      <div class="split">
        ${b.effective_status === 'running' ? `<button class="btn btn-ghost" id="stopBot">${icon('pause', 17)} To'xtatish</button>` : `<button class="btn btn-primary" id="startBot">${icon('play', 17)} Ishga tushirish</button>`}
        <button class="btn btn-soft" id="renewBot">${icon('refresh', 17)} Obunani yangilash</button>
      </div>
      <button class="btn btn-ghost btn-block" id="settingsBot">${icon('settings', 17)} Sozlamalar va Admin panel</button>
      <div class="card"><div class="card-title">${icon('card', 18)} Obuna to'lovlari tarixi</div>
        ${(b.subscription.history || []).map(p => `<div class="mk-hrow"><div class="hi">${icon('star', 16)}</div><div class="grow"><div class="ht">${esc(p.description)}</div><div class="hs">${dt(p.paid_at)}</div></div><div class="ha">${money(p.amount_som)}</div></div>`).join('') || '<div class="aw-empty">To\'lovlar tarixi hozircha bo\'sh. Sinov davri tugagach obunani yangilaysiz.</div>'}</div>
      <button class="btn btn-danger btn-block" id="deleteBot">${icon('trash', 17)} Botni o'chirish</button>
      <p class="tiny dim center">O'chirishdan oldin tasdiqlash so'raladi. Token xavfsiz o'chiriladi, boshqa botlarga ta'sir qilmaydi.</p>
    </div>`;
    hookCommon();
    const copy = () => T.copy(b.mini_app_url || ''); $$('copyUrl').onclick = copy; $$('copyUrl2').onclick = copy;
    $$('openTg').onclick = () => { const u = 'https://t.me/' + b.username; try { T.tg.openTelegramLink(u); } catch (e) { window.open(u, '_blank'); } T.toast('Bot chatida «🚀 Mini App» tugmasini bosing', 'info'); };
    const stop = $$('stopBot'); if (stop) stop.onclick = () => T.confirm("Botni to'xtatish", "Bot vaqtincha to'xtaydi. Istalgan vaqtda qayta ishga tushirishingiz mumkin.", async () => { try { await api(`/bots/${b.id}/stop`, { method: 'POST' }); T.toast("Bot to'xtatildi", 'success'); await drawBot(); } catch (e) { T.toast(e.message, 'error'); } }, "To'xtatish", true);
    const start = $$('startBot'); if (start) start.onclick = async () => { setBusy(start, true); try { await api(`/bots/${b.id}/start`, { method: 'POST' }); T.toast('Bot ishga tushdi', 'success'); await drawBot(); } catch (e) { T.toast(e.message, 'error', 4200); setBusy(start, false); } };
    $$('renewBot').onclick = () => openRenew(b);
    $$('settingsBot').onclick = () => T.modal({ title: 'Sozlamalar va Admin panel', body: `<p class="modal-text">Kontent, majburiy obuna kanallari, promokod kanali, buyurtmalar kanali, referal foizi va boshqa sozlamalar botning shaxsiy Mini App'idagi <b>Admin</b> bo'limida boshqariladi.</p><div class="aw-note" style="margin-top:12px">1. @${esc(b.username)} botini oching.<br>2. «🚀 Mini App» tugmasini bosing.<br>3. Pastdagi «Admin» bo'limiga o'ting.</div>`, actions: [{ text: 'Tushunarli', className: 'btn-primary' }] });
    $$('deleteBot').onclick = () => T.confirm("Botni o'chirish", `${b.name} boti butunlay o'chiriladi. Jarayon to'xtatiladi va token xavfsiz o'chiriladi. Boshqa botlaringizga ta'sir qilmaydi.`, async () => { try { await api(`/bots/${b.id}`, { method: 'DELETE' }); T.toast("Bot o'chirildi", 'success'); await go('bots'); } catch (e) { T.toast(e.message, 'error'); } }, "Ha, o'chirish", true);
  }
  function openRenew(b) {
    const w = T.modal({ title: 'Obunani yangilash', body: `<p class="modal-text" style="margin-bottom:12px">${esc(b.name)} uchun +30 kun. Narx: <b>${money(b.monthly_price)}</b> yoki Stars orqali.</p><div class="field"><label>Promokod (ixtiyoriy)</label><input class="input" id="renewPromo" placeholder="PROMOKOD" maxlength="30"></div>`, actions: [
      { text: 'Bekor', className: 'btn-ghost' },
      { text: 'Stars orqali', className: 'btn-ghost', onClick: async () => renewPay(b, 'stars') },
      { text: "Balansdan", className: 'btn-primary', onClick: async () => renewPay(b, 'balance') },
    ] });
  }
  async function renewPay(b, method) {
    const promo = (document.querySelector('#renewPromo') && document.querySelector('#renewPromo').value.trim()) || null;
    const r = await api(`/bots/${b.id}/renew`, { method: 'POST', body: { method, promo_code: promo } });
    if (r.status === 'completed') { T.toast('Obuna yangilandi!', 'success'); await drawBot(); return; }
    T.toast('To\'lov oynasi ochildi...', 'info');
    const res = await T.openPayment(r.invoice_url, async () => { const p = await api('/payments/' + r.payment_id); return { paid: p.payment.status === 'paid' }; });
    if (res === 'paid') { T.toast('Obuna yangilandi va bot qayta ishga tushdi!', 'success'); await drawBot(); }
    else if (res === 'timeout') T.toast("To'lov hali tasdiqlanmadi. Birozdan so'ng botni yangilab tekshiring.", 'warning', 4200);
  }

  // ----------------------------- CREATE -----------------------------
  async function drawCreate() {
    if (!cfg.bot_types) await refreshCfg();
    if (state.created) { view = 'created'; return drawCreated(); }
    if (state.draft) return drawDraftPayment();
    app.innerHTML = `${topbar('10 xil bot turi mavjud')}<div class="stack fade-in">
      <div class="card glow"><div class="card-title">${icon(cfg.trial_eligible ? 'gift' : 'card', 18)} ${cfg.trial_eligible ? '7 kunlik bepul sinov' : 'Oylik obuna'}</div><p class="small muted" style="line-height:1.6">${cfg.trial_eligible ? `Birinchi botingiz ${cfg.trial_days} kun butunlay bepul ishlaydi. Keyingi botlar uchun 30 kunlik obuna to'lanadi.` : `Har bir yangi bot uchun ${cfg.subscription_days} kunlik obuna to'lanadi. To'lov balansdan yoki Telegram Stars orqali amalga oshiriladi.`}</p></div>
      <h2 style="font-size:18px">Bot turini tanlang</h2>
      <div class="mk-types">${cfg.bot_types.filter(t => t.active).map(t => `<button class="mk-type" data-type="${t.key}"><div class="tico">${t.emoji}</div><div class="grow"><div class="tname">${esc(t.name)}</div><div class="tdesc">${esc(t.tagline)}</div></div><div class="tprice">${money(t.price)}<small>30 kun</small></div></button>`).join('')}</div>
    </div>`;
    hookCommon();
    app.querySelectorAll('[data-type]').forEach(el => el.onclick = () => { state.selectedType = el.dataset.type; state.draft = null; drawCreateForm(); });
  }
  function drawCreateForm() {
    const t = cfg.bot_types.find(x => x.key === state.selectedType);
    app.innerHTML = `${topbar(t.emoji + ' ' + t.name)}<div class="stack fade-in">
      <button class="btn btn-ghost btn-sm" id="backTypes" style="align-self:flex-start">${icon('back', 16)} Tur tanlashga qaytish</button>
      <div class="card mk-form-card"><div class="card-title">${icon('settings', 18)} Bot ma'lumotlari</div>
        <div class="field"><label>1. BotFather tokeni *</label><input class="input" id="fToken" placeholder="123456789:AAH..." autocomplete="off" spellcheck="false"><div class="mk-field-hint">@BotFather → /newbot → token. Token serverda shifrlanadi. Token darhol Telegram orqali tekshiriladi.</div></div>
        <div class="field"><label>2. Bot nomi *</label><input class="input" id="fName" placeholder="Masalan: Mening do'konim" maxlength="64"></div>
        <div class="field"><label>3. Tavsif</label><textarea class="textarea" id="fDesc" placeholder="Bot nima qiladi? (ixtiyoriy)" maxlength="2000"></textarea></div>
        <div class="field"><label>4. Start xabari</label><textarea class="textarea" id="fStart" placeholder="Foydalanuvchi /start bosganda ko'radigan xabar (ixtiyoriy)" maxlength="2000"></textarea></div>
        <div class="field"><label>5. Tugmalar (har bir qatorda bittasi)</label><textarea class="textarea" id="fButtons" placeholder="Sayt - https://example.com&#10;Kanal - https://t.me/kanalim" spellcheck="false"></textarea><div class="mk-field-hint">Format: <b>Tugma nomi - https://havola</b>. Bo'sh qoldirsangiz, standart «Mini App» va «Profil» tugmalari ishlaydi.</div></div>
      </div>
      <button class="btn btn-primary btn-block" id="createSubmit">${icon('sparkles', 18)} ${cfg.trial_eligible ? 'Bepul yaratish' : 'Davom etish'}</button>
    </div>`;
    hookCommon(); $$('backTypes').onclick = () => { state.selectedType = null; drawCreate(); };
    $$('createSubmit').onclick = async () => {
      const btn = $$('createSubmit'); const body = { bot_type: state.selectedType, token: $$('fToken').value.trim(), name: $$('fName').value.trim(), description: $$('fDesc').value.trim(), start_message: $$('fStart').value.trim(), buttons: $$('fButtons').value.trim() };
      if (!body.token) { T.toast('BotFather tokenini kiriting', 'error'); return; }
      if (!body.name) { T.toast('Bot nomini kiriting', 'error'); return; }
      setBusy(btn, true, 'Token tekshirilmoqda...');
      try {
        const r = await api('/bots', { method: 'POST', body });
        if (r.status === 'completed') { state.created = r.bot; state.selectedType = null; state.draft = null; await refreshCfg().catch(() => {}); view = 'created'; renderNav(); drawCreated(); }
        else { state.draft = r.draft; drawDraftPayment(); }
      } catch (e) { T.toast(e.message, 'error', 5000); setBusy(btn, false); }
    };
  }
  function drawDraftPayment() {
    const d = state.draft;
    app.innerHTML = `${topbar('To\'lovni yakunlang')}<div class="stack fade-in">
      <div class="card glow"><div class="row"><div class="bico" style="width:48px;height:48px;font-size:24px;border-radius:15px;display:grid;place-items:center;background:rgba(255,255,255,.06)">${d.type_emoji}</div><div class="grow"><div class="bold" style="font-size:16px">${esc(d.name)}</div><div class="small" style="color:#7dd3fc">@${esc(d.username || '')}</div></div><span class="badge warn">To'lov kutilmoqda</span></div></div>
      <div class="mk-paybox"><div class="mk-price-row"><span class="muted">${esc(d.type_name)} · 30 kun</span><span>${money(d.base_price)}</span></div>${d.discount_som ? `<div class="mk-price-row"><span class="muted">Promokod chegirmasi</span><span style="color:#4ade80">−${money(d.discount_som)}</span></div>` : ''}<div class="mk-price-row total"><span>To'lanadi</span><span>${money(d.amount_som)} <span class="small muted">(${d.stars} ⭐)</span></span></div><div class="small muted" style="line-height:1.55;margin-top:6px">To'lovdan keyin bot avtomatik ishga tushadi. Mini App URL bot menyusiga avtomatik qo'shiladi.</div></div>
      <div class="card"><div class="card-title">${icon('ticket', 18)} Promokod</div><div class="input-group"><input class="input" id="dPromo" placeholder="PROMOKOD" maxlength="30" value="${esc(state.promoCode || '')}"><button class="btn btn-ghost" id="applyPromo">Qo'llash</button></div><div class="small muted" style="margin-top:7px">Chegirma yoki bonus kodini kiriting.</div></div>
      <button class="btn btn-primary btn-block" id="payBalance">${icon('wallet', 18)} Balansdan to'lash — ${money(d.amount_som)}</button>
      <button class="btn btn-soft btn-block" id="payStars">${icon('star', 18)} Telegram Stars orqali to'lash — ${d.stars} ⭐</button>
      <p class="tiny dim center">Hisobingiz balansi: ${money(cfg.user.balance)}. Yetarli bo'lmasa, Hisobim bo'limida to'ldiring.</p>
      <button class="btn btn-ghost btn-sm" id="cancelDraft" style="align-self:center">Loyihani bekor qilish</button>
    </div>`;
    hookCommon();
    $$('applyPromo').onclick = async () => {
      const code = $$('dPromo').value.trim(); if (!code) { T.toast('Promokodni kiriting', 'error'); return; }
      setBusy($$('applyPromo'), true);
      try { const r = await api(`/drafts/${d.id}/promo`, { method: 'POST', body: { code, purpose: 'subscription' } }); state.draft = r.draft; state.promoCode = ''; T.toast(r.message, 'success'); drawDraftPayment(); }
      catch (e) { T.toast(e.message, 'error', 4200); setBusy($$('applyPromo'), false); }
    };
    $$('payBalance').onclick = async () => {
      const btn = $$('payBalance'); setBusy(btn, true, "To'lov amalga oshirilmoqda...");
      try { const r = await api(`/drafts/${d.id}/pay`, { method: 'POST', body: { method: 'balance' } }); if (r.status === 'completed') { onCreated(r.bot); } else { setBusy(btn, false); } }
      catch (e) { T.toast(e.message, 'error', 4500); setBusy(btn, false); }
    };
    $$('payStars').onclick = async () => {
      const btn = $$('payStars'); setBusy(btn, true, 'Hisob-faktura yaratilmoqda...');
      try {
        const r = await api(`/drafts/${d.id}/pay`, { method: 'POST', body: { method: 'stars' } });
        if (r.status === 'completed') { onCreated(r.bot); return; }
        setBusy(btn, false);
        T.toast('Stars to\'lov oynasi ochildi...', 'info');
        const res = await T.openPayment(r.invoice_url, async () => { const x = await api('/drafts/' + d.id); return { paid: x.draft.status === 'completed', bot: x.bot }; });
        if (res === 'paid') { await waitDraftBot(d.id); }
        else if (res === 'timeout') { T.toast("To'lov tasdiqlanishi kutilmoqda. «Holatni tekshirish» tugmasini bosing.", 'warning', 4200); }
      } catch (e) { T.toast(e.message, 'error', 4500); setBusy(btn, false); }
    };
    $$('cancelDraft').onclick = () => T.confirm('Loyihani bekor qilish', "Loyiha va token o'chiriladi.", async () => { try { await api(`/drafts/${d.id}/cancel`, { method: 'POST' }); state.draft = null; state.selectedType = null; T.toast('Loyiha bekor qilindi', 'success'); drawCreate(); } catch (e) { T.toast(e.message, 'error'); } }, 'Bekor qilish', true);
  }
  async function waitDraftBot(id) {
    const r = await T.poll(async () => { const x = await api('/drafts/' + id); return { done: x.draft.status === 'completed' && !!x.bot, bot: x.bot }; }, x => x.done, 30000, 2000);
    if (r && r.bot) onCreated(r.bot); else T.toast("To'lov qabul qilindi, lekin bot hali tayyor emas. Botlarim bo'limini yangilang.", 'warning', 4200);
  }
  async function onCreated(bot) { state.created = bot; state.draft = null; state.selectedType = null; view = 'created'; try { await refreshCfg(); } catch (e) {} renderNav(); drawCreated(); }
  function drawCreated() {
    const b = state.created; navEl.classList.add('hidden');
    app.innerHTML = `<div class="page no-nav" style="padding-top:26px"><div class="mk-success fade-in"><div class="ok-ico">${icon('check', 38)}</div><h2>🎉 ${esc(b.name)} tayyor!</h2><p>Bot ishga tushdi. @${esc(b.username)} botini ochib <b>/start</b> bosing — Mini App menyusi avtomatik ulangan.</p></div>
      <div class="card glow" style="margin-top:16px"><div class="urlrow"><code>${esc(b.mini_app_url || '')}</code><button class="icon-btn" style="width:34px;height:34px;border-radius:10px" id="copyCreated">${icon('copy', 16)}</button></div><div class="row between small muted" style="margin-top:10px"><span>Obuna tugashi</span><b>${dt(b.subscription_end)}</b></div><div class="row between small muted" style="margin-top:6px"><span>Qolgan kunlar</span><b>${b.days_left} kun</b></div></div>
      <div class="stack" style="margin-top:14px"><button class="btn btn-primary btn-block" id="openCreated">${icon('send', 18)} Telegram'da botni ochish</button><button class="btn btn-ghost btn-block" id="toBots">${icon('bots', 18)} Botlarimga o'tish</button><button class="btn btn-ghost btn-block" id="toHome">Bosh sahifaga</button></div></div>`;
    $$('copyCreated').onclick = () => T.copy(b.mini_app_url || '');
    $$('openCreated').onclick = () => { try { T.tg.openTelegramLink('https://t.me/' + b.username); } catch (e) { window.open('https://t.me/' + b.username, '_blank'); } };
    $$('toBots').onclick = () => { state.created = null; go('bots'); }; $$('toHome').onclick = () => { state.created = null; go('home'); };
  }

  // ----------------------------- ACCOUNT -----------------------------
  async function drawAccount() {
    T.skeleton(app, 3);
    const a = await api('/account'); state.account = a;
    app.innerHTML = `${topbar("Balans va to'lovlar")}<div class="stack fade-in">
      <section class="mk-balance"><div class="lbl">JORIY BALANS</div><div class="amount">${money(a.balance)}</div><div class="sub">Telegram ID: ${a.user.telegram_id} · Hisob: ${a.user.is_blocked ? '🚫 Bloklangan' : '🟢 Faol'}</div><div class="bal-actions"><span class="badge ok">${icon('gift', 13)} Referal daromadi: ${money(a.referral_income)}</span></div></section>
      <div class="card"><div class="card-title">${icon('plus', 18)} Hisobni to'ldirish</div><div class="mk-pkgs">${a.topup_packages.map((p, i) => `<button class="mk-pkg" data-pkg="${i}"><div class="pico">${icon('card', 18)}</div><div><div class="pt">${fmt(p.som)} so'm${p.bonus ? ` <span style="color:#4ade80">+${fmt(p.bonus)} bonus</span>` : ''}</div><div class="ps">Balansga ${fmt(p.som + p.bonus)} so'm tushadi</div></div><span class="stars">${p.stars} ⭐</span></button>`).join('')}</div>
        <div class="input-group" style="margin-top:11px"><input class="input" id="topPromo" placeholder="Bonus promokod (ixtiyoriy)" maxlength="30"><button class="btn btn-ghost" id="topPromoBtn">Qo'llash</button></div><div class="small muted" style="margin-top:7px">To'lov Telegram Stars orqali. Har bir to'lov serverda tekshiriladi, ikki marta hisoblanmaydi.</div></div>
      <div class="ref-stats"><div class="ref-stat"><div class="l">Referal daromadi</div><div class="v">${money(a.referral_income)}</div></div><div class="ref-stat hl"><div class="l">Kutilayotgan</div><div class="v">${money(a.referral_pending)}</div></div></div>
      <div class="card"><div class="card-title">${icon('card', 18)} To'lovlar tarixi</div><div class="mk-history">${(a.payments || []).map(p => `<div class="mk-hrow"><div class="hi">${icon(p.purpose === 'topup' ? 'plus' : 'refresh', 16)}</div><div class="grow"><div class="ht">${esc(p.description)}</div><div class="hs">${dt(p.created_at)} · ${esc(p.provider)}</div></div><div style="text-align:right"><div class="ha">${money(p.amount_som)}</div><span class="badge ${p.status}">${esc(p.status)}</span></div></div>`).join('') || '<div class="aw-empty">Hali to\'lovlar yo\'q.</div>'}</div></div>
      <div class="card"><div class="card-title">${icon('chart', 18)} Tranzaksiyalar</div><div class="mk-history">${(a.transactions || []).map(t => `<div class="mk-hrow"><div class="hi">${icon(t.amount >= 0 ? 'plus' : 'card', 16)}</div><div class="grow"><div class="ht">${esc(t.description)}</div><div class="hs">${dt(t.created_at)} · ${esc(t.type)}</div></div><div class="ha ${t.amount >= 0 ? 'plus' : 'minus'}">${t.amount >= 0 ? '+' : '−'}${money(Math.abs(t.amount))}</div></div>`).join('') || '<div class="aw-empty">Tranzaksiyalar hozircha bo\'sh.</div>'}</div></div>
      <p class="tiny dim center">Pul yechish (Withdraw/Cashout) funksiyasi mavjud emas. Balans faqat xizmat va obunalarga ishlatiladi.</p>
    </div>`;
    hookCommon();
    let promoCode = '';
    $$('topPromoBtn').onclick = async () => { const code = $$('topPromo').value.trim(); if (!code) return T.toast('Promokodni kiriting', 'error'); try { const r = await api('/promo/validate', { method: 'POST', body: { code, purpose: 'topup' } }); promoCode = code; T.toast(`Promokod qabul qilindi: ${r.promo.description}. Endi paketni tanlang.`, 'success', 4000); } catch (e) { T.toast(e.message, 'error', 4200); } };
    app.querySelectorAll('[data-pkg]').forEach(el => el.onclick = async () => {
      const i = +el.dataset.pkg; setBusy(el, true, 'Hisob-faktura...');
      try {
        const r = await api('/topup', { method: 'POST', body: { package_index: i, promo_code: promoCode || null } });
        setBusy(el, false); T.toast('Stars to\'lov oynasi ochildi...', 'info');
        const res = await T.openPayment(r.invoice_url, async () => { const p = await api('/payments/' + r.payment_id); return { paid: p.payment.status === 'paid' }; });
        if (res === 'paid') { T.toast(`Hisob to'ldirildi! +${money(r.amount_som + r.bonus_som)}`, 'success', 4000); promoCode = ''; await drawAccount(); }
        else if (res === 'timeout') T.toast("To'lov tasdiqlanishi kutilmoqda. Hisobim bo'limini yangilang.", 'warning', 4200);
      } catch (e) { T.toast(e.message, 'error', 4500); setBusy(el, false); }
    });
  }

  // ----------------------------- PROFILE -----------------------------
  async function drawProfile() {
    T.skeleton(app, 3);
    const p = await api('/profile'); state.profile = p;
    if (profileView === 'referral') { const r = await api('/referral'); state.referral = r; return drawReferral(); }
    if (profileView === 'support') { const s = await api('/support'); state.tickets = s.tickets; return drawSupport(); }
    if (profileView === 'help') return drawHelp();
    const u = p.user, rs = p.referral_summary;
    app.innerHTML = `${topbar('Profil va sozlamalar')}<div class="stack fade-in">
      <div class="prof-head">${T.avatar(u, 68)}<div class="grow"><div class="prof-name">${esc(u.full_name || u.first_name)}</div><div class="prof-user">${u.username ? '@' + esc(u.username) : 'username yo\'q'}</div><div class="row wrap" style="margin-top:8px;gap:6px"><span class="badge info">ID: ${u.telegram_id}</span><span class="badge">${day(u.created_at)} dan beri</span></div></div></div>
      <div class="mk-stats"><div class="mk-stat green"><div class="v">${p.bots_count}</div><div class="l">Yaratilgan botlar</div></div><div class="mk-stat blue"><div class="v" style="font-size:15px;line-height:1.5">${money(u.balance)}</div><div class="l">Balans</div></div><div class="mk-stat"><div class="v">${rs.invited_count}</div><div class="l">Takliflar</div></div></div>
      <div class="prof-menu">
        <button class="pm" id="pReferral"><div class="pm-ico">${icon('gift', 20)}</div><div class="grow"><div class="pm-t">💰 Referal orqali pul ishlash</div><div class="pm-s">Havola, takliflar, daromad, tarix va reyting</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
        <button class="pm" id="pStats"><div class="pm-ico">${icon('chart', 20)}</div><div class="grow"><div class="pm-t">📊 Referal statistikasi</div><div class="pm-s">${rs.percent}% komissiya · Reyting #${rs.rating}</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
        <button class="pm" id="pHelp"><div class="pm-ico">${icon('info', 20)}</div><div class="grow"><div class="pm-t">🆘 Yordam</div><div class="pm-s">Ko'rsatmalar va tez-tez so'raladigan savollar</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
        <button class="pm" id="pSupport"><div class="pm-ico">${icon('send', 20)}</div><div class="grow"><div class="pm-t">✉️ Adminga murojaat</div><div class="pm-s">Savol yuboring — javob shu yerda va bot chatida keladi</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
        ${cfg.is_admin ? `<button class="pm" id="pAdmin"><div class="pm-ico">${icon('shield', 20)}</div><div class="grow"><div class="pm-t">🛡 Admin Panel</div><div class="pm-s">Foydalanuvchilar, botlar, to'lovlar, kanallar, statistika</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>` : ''}
      </div>
      <div class="card"><div class="card-title">${icon('user', 18)} Profil ma'lumotlari</div><div class="row between small" style="padding:4px 0"><span class="muted">Ism</span><b>${esc(u.full_name || u.first_name)}</b></div><div class="row between small" style="padding:4px 0"><span class="muted">Username</span><b>${u.username ? '@' + esc(u.username) : '—'}</b></div><div class="row between small" style="padding:4px 0"><span class="muted">Telegram ID</span><b>${u.telegram_id}</b></div><div class="row between small" style="padding:4px 0"><span class="muted">Ro'yxatdan o'tgan</span><b>${day(u.created_at)}</b></div><div class="row between small" style="padding:4px 0"><span class="muted">Yaratilgan botlar</span><b>${p.created_bots_count} ta</b></div></div>
    </div>`;
    hookCommon();
    $$('pReferral').onclick = $$('pStats').onclick = () => go('profile', { profileView: 'referral' });
    $$('pHelp').onclick = () => go('profile', { profileView: 'help' });
    $$('pSupport').onclick = () => go('profile', { profileView: 'support' });
    const pa = $$('pAdmin'); if (pa) pa.onclick = () => { location.href = '/app/admin'; };
  }
  function drawReferral() {
    const r = state.referral;
    app.innerHTML = `${topbar('Profil → Referal')}<div class="stack fade-in">
      <div class="row between"><button class="btn btn-ghost btn-sm" id="rBack">${icon('back', 16)} Profilga qaytish</button><span class="badge info">Faqat Profil ichida</span></div>
      <div class="mk-referral-card"><div class="row between" style="margin-bottom:10px"><div><div class="bold" style="font-size:16px">💰 Referal orqali pul ishlash</div><div class="small muted">${r.enabled ? `Har bir to'lovdan ${r.percent}% komissiya` : "Referal tizimi vaqtincha o'chirilgan"}</div></div><span class="badge ${r.enabled ? 'ok' : 'stopped'}">${r.enabled ? 'Faol' : "O'chirilgan"}</span></div>
        <div class="ref-link"><code>${esc(r.link || "Havola bot ishga tushgach paydo bo'ladi")}</code><button class="icon-btn" id="rCopy">${icon('copy', 17)}</button><button class="icon-btn" id="rShare">${icon('send', 17)}</button></div>
        <div class="tiny muted" style="margin-top:8px;line-height:1.55">Do'stlaringiz havola orqali kelib pullik obuna sotib olsa, sizga ${r.percent}% komissiya yoziladi. Komissiya ${r.hold_hours} soatdan keyin ichki balansga qo'shiladi. Pul yechish funksiyasi yo'q — daromad obuna va xizmatlarga ishlatiladi.</div></div>
      <div class="mk-ref-grid"><div class="mk-ref-stat"><div class="l">Taklif qilinganlar</div><div class="v">${r.invited_count}</div></div><div class="mk-ref-stat"><div class="l">Jami daromad</div><div class="v" style="color:#4ade80">${money(r.total_earned)}</div></div><div class="mk-ref-stat"><div class="l">Kutilayotgan daromad</div><div class="v" style="color:#fbbf24">${money(r.pending)}</div></div><div class="mk-ref-stat"><div class="l">Balansga qo'shilgan</div><div class="v">${money(r.available)}</div></div><div class="mk-ref-stat"><div class="l">Reyting</div><div class="v">#${r.rating} <span class="small muted">/ ${r.rating_total}</span></div></div><div class="mk-ref-stat"><div class="l">Komissiya foizi</div><div class="v">${r.percent}%</div></div></div>
      <div class="card"><div class="card-title">${icon('users', 18)} Taklif qilinganlar ro'yxati</div>${(r.invited || []).map(i => `<div class="ref-list-item"><div class="ref-rank">${esc((i.name || 'U').charAt(0))}</div><div class="grow"><div class="semibold">${esc(i.name)}</div><div class="tiny muted">${i.username ? '@' + esc(i.username) + ' · ' : ''}${day(i.joined_at)}</div></div></div>`).join('') || '<div class="aw-empty">Hali hech kim taklif qilinmagan. Havolani ulashing!</div>'}</div>
      <div class="card"><div class="card-title">${icon('chart', 18)} Referal tarixi</div>${(r.history || []).map(h => `<div class="ref-list-item"><div class="grow"><div class="semibold">${esc(h.description || 'Komissiya')}</div><div class="tiny muted">${dt(h.created_at)} · ${h.percent}%</div></div><div style="text-align:right"><div class="bold" style="color:#4ade80">+${money(h.amount)}</div><span class="badge ${h.status}">${h.status === 'pending' ? 'kutilmoqda' : h.status === 'available' ? 'balansda' : 'rad etilgan'}</span></div></div>`).join('') || '<div class="aw-empty">Daromad tarixi hozircha bo\'sh.</div>'}</div>
      <div class="card"><div class="card-title">${icon('crown', 18)} Referal reytingi</div>${(r.top || []).map(t => `<div class="ref-list-item"><div class="ref-rank ${t.rank <= 3 ? 'top' : ''}">${t.rank}</div><div class="grow"><div class="semibold">${esc(t.name)} ${t.is_me ? '<span class="badge info">Siz</span>' : ''}</div><div class="tiny muted">${t.username ? '@' + esc(t.username) : ''}</div></div><b>${money(t.total)}</b></div>`).join('') || '<div class="aw-empty">Reyting hali shakllanmagan.</div>'}</div>
      <div class="split"><button class="btn btn-ghost" id="rLeaders">${icon('crown', 16)} Reyting</button><button class="btn btn-ghost" id="rHelp">${icon('info', 16)} Yordam</button></div>
    </div>`;
    hookCommon();
    $$('rBack').onclick = () => go('profile', { profileView: 'main' });
    $$('rCopy').onclick = () => r.link ? T.copy(r.link) : T.toast("Havola hali mavjud emas", 'warning');
    $$('rShare').onclick = () => { if (!r.link) return T.toast("Havola hali mavjud emas", 'warning'); const u = `https://t.me/share/url?url=${encodeURIComponent(r.link)}&text=${encodeURIComponent("🚀 Telegram Maker Bot — o'z botingizni yarating!")}`; try { T.tg.openTelegramLink(u); } catch (e) { T.copy(r.link); } };
    $$('rLeaders').scrollIntoView && ($$('rLeaders').onclick = () => app.querySelectorAll('.card')[2].scrollIntoView({ behavior: 'smooth' }));
    $$('rHelp').onclick = () => go('profile', { profileView: 'help' });
  }
  async function drawSupport() {
    app.innerHTML = `${topbar('Adminga murojaat')}<div class="stack fade-in">
      <button class="btn btn-ghost btn-sm" id="sBack" style="align-self:flex-start">${icon('back', 16)} Profilga qaytish</button>
      <div class="card"><div class="card-title">${icon('send', 18)} Yangi murojaat</div><textarea class="textarea" id="sMessage" placeholder="Savolingiz yoki muammoingizni batafsil yozing..." maxlength="4000"></textarea><button class="btn btn-primary btn-block" id="sSend" style="margin-top:10px">${icon('send', 17)} Yuborish</button><div class="small muted" style="margin-top:8px">Admin javobi shu bo'limda va Maker bot chatida keladi. Barcha yozishmalar tarixi saqlanadi.</div></div>
      ${(state.tickets || []).map(t => `<div class="mk-ticket"><div class="thead"><div><b>Murojaat #${t.id}</b> <span class="tiny muted">· ${dt(t.updated_at)}</span></div><span class="badge ${t.status}">${t.status === 'open' ? 'Yangi' : t.status === 'answered' ? 'Javob berilgan' : 'Yopilgan'}</span></div><div class="tmsgs">${(t.messages || []).map(m => `<div class="mk-support-msg ${m.sender === 'user' ? 'user' : 'admin'}">${esc(m.text)}<div class="tiny dim" style="margin-top:4px;text-align:${m.sender === 'user' ? 'right' : 'left'}">${m.sender === 'user' ? 'Siz' : 'Admin'} · ${dt(m.created_at)}</div></div>`).join('')}</div><button class="btn btn-ghost btn-sm" data-reply="${t.id}">${icon('send', 15)} Javob yozish</button></div>`).join('') || '<div class="aw-empty">Hozircha murojaatlar yo\'q.</div>'}
    </div>`;
    hookCommon();
    $$('sBack').onclick = () => go('profile', { profileView: 'main' });
    $$('sSend').onclick = async () => { const text = $$('sMessage').value.trim(); if (!text) return T.toast('Xabar yozing', 'error'); const btn = $$('sSend'); setBusy(btn, true); try { await api('/support', { method: 'POST', body: { message: text } }); T.toast("Murojaat yuborildi. Admin javobi tez orada keladi.", 'success'); await drawProfile(); } catch (e) { T.toast(e.message, 'error'); setBusy(btn, false); } };
    app.querySelectorAll('[data-reply]').forEach(el => el.onclick = () => {
      T.modal({ title: 'Murojaatga javob', body: `<textarea class="textarea" id="replyText" placeholder="Qo'shimcha xabar yoki javobingiz..." maxlength="4000"></textarea>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: 'Yuborish', className: 'btn-primary', onClick: async () => { const v = document.querySelector('#replyText').value.trim(); if (!v) { T.toast('Xabar yozing', 'error'); return; } await api('/support', { method: 'POST', body: { message: v, ticket_id: +el.dataset.reply } }); T.toast('Xabar yuborildi', 'success'); await drawProfile(); } }] });
    });
  }
  function drawHelp() {
    app.innerHTML = `${topbar('Yordam markazi')}<div class="stack fade-in">
      <button class="btn btn-ghost btn-sm" id="hBack" style="align-self:flex-start">${icon('back', 16)} Profilga qaytish</button>
      <div class="card"><div class="card-title">${icon('info', 18)} Ko'rsatmalar</div>
        <div class="mk-help-item"><b>1. BotFather tokeni qanday olinadi?</b>@BotFather → /newbot → nom va username kiriting → token oling. Tokenni Maker Botdagi «Bot yaratish» bo'limiga yuboring.</div>
        <div class="mk-help-item"><b>2. Birinchi bot bepulmi?</b>Ha, har bir foydalanuvchiga birinchi bot uchun ${cfg.trial_days} kunlik bepul sinov beriladi. Sinov faqat bir marta. Keyingi botlar oylik obuna asosida ishlaydi.</div>
        <div class="mk-help-item"><b>3. Obuna tugasa nima bo'ladi?</b>Bot vaqtincha to'xtaydi. «Mening botlarim» → bot → «Obunani yangilash» orqali to'lov qilsangiz, avtomatik qayta ishga tushadi.</div>
        <div class="mk-help-item"><b>4. Mini App qanday ulanadi?</b>Har bir yaratilgan bot uchun alohida Mini App URL avtomatik tayyorlanadi va botning menyusiga «🚀 Mini App» tugmasi sifatida qo'shiladi.</div>
        <div class="mk-help-item"><b>5. Majburiy obuna, promokod va buyurtmalar kanali qayerda sozlanadi?</b>Har bir botning shaxsiy Mini App'idagi Admin bo'limida. Maker botning o'zi uchun kanallar Admin Panel'da sozlanadi.</div>
        <div class="mk-help-item"><b>6. Referal daromad qanday ishlaydi?</b>Profil → «Referal orqali pul ishlash». Havoladan kelgan foydalanuvchi pullik obuna sotib olsa, sizga admin belgilagan foizda komissiya yoziladi. Pul yechish yo'q.</div>
        <div class="mk-help-item"><b>7. To'lov qanday tekshiriladi?</b>To'lovlar Telegram Stars orqali amalga oshiriladi. Telegram to'lovni serverga tasdiqlaydi; bir to'lov ikki marta hisoblanmaydi.</div>
      </div>
      <button class="btn btn-primary btn-block" id="hSupport">${icon('send', 18)} Adminga murojaat qilish</button>
    </div>`;
    hookCommon(); $$('hBack').onclick = () => go('profile', { profileView: 'main' }); $$('hSupport').onclick = () => go('profile', { profileView: 'support' });
  }

  // ----------------------------- INIT -----------------------------
  (async function init() {
    try {
      cfg = await api('/config');
      const page = T.page;
      if (page === 'referral') { view = 'profile'; profileView = 'referral'; }
      else if (page === 'profile') view = 'profile';
      else if (page === 'bots') view = 'bots';
      else if (page === 'account') view = 'account';
      else if (page === 'create') view = 'create';
      renderNav(); await draw();
    } catch (e) { T.errorBlock(app, e, () => location.reload()); }
  })();
})();
