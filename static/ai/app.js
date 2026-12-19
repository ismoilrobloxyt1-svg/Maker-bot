(function () {
  const T = window.TG, { icon, esc, dt } = T;
  const app = document.getElementById('app'), navEl = document.getElementById('nav');
  const api = (p, o = {}) => T.api('/api/apps/ai' + p, Object.assign({}, o, { params: Object.assign({ bot: T.botId }, o.params || {}) }));
  let cfg = null, view = T.page === 'chats' ? 'home' : T.page === 'profile' ? 'profile' : T.page === 'admin' ? 'admin' : 'home';
  const st = { conv: null, messages: [], sending: false, adminTab: 'info', profileInit: T.page === 'referral' ? 'referral' : 'main' };
  const $$ = id => app.querySelector('#' + id);
  T.initTelegram();
  function renderNav() { if (!cfg) return; navEl.classList.remove('hidden'); navEl.innerHTML = [['home', 'sparkles', 'AI'], ['profile', 'user', 'Profil']].concat(cfg.is_manager ? [['admin', 'shield', 'Admin']] : []).map(([k, ic, l]) => `<button class="nav-item ${view === k ? 'active' : ''}" data-nav="${k}">${icon(ic, 21)}<span>${l}</span></button>`).join(''); }
  navEl.addEventListener('click', async e => { const b = e.target.closest('[data-nav]'); if (!b) return; T.haptic('light'); view = b.dataset.nav; if (view === 'profile') st.profileInit = 'main'; if (view === 'home') st.conv = null; renderNav(); await draw(); });
  function top(title, sub = '', back = false) { return `<div class="topbar"><div class="brand">${back ? `<button class="icon-btn" id="topBack">${icon('back', 20)}</button>` : `<div class="brand-mark">🤖</div>`}<div><h1>${esc(title)}</h1><div class="sub">${esc(sub || cfg.bot.name)}</div></div></div>${back ? '' : `<button class="icon-btn" id="topProf">${T.avatar(cfg.user, 32)}</button>`}</div>`; }
  function hookTop(back) { const b = $$('topProf'); if (b) b.onclick = async () => { view = 'profile'; st.profileInit = 'main'; renderNav(); await draw(); }; const bk = $$('topBack'); if (bk) bk.onclick = back; }
  async function loadCfg() { cfg = await api('/config'); renderNav(); }
  async function draw() { try { if (!cfg) await loadCfg(); if (view === 'chat' && st.conv) drawChat(); else if (view === 'home' || view === 'chats') await drawHome(); else if (view === 'profile') { app.innerHTML = `${top('Profil')}<div id="profileBox"></div>`; hookTop(); await ChildWidgets.renderProfile($$('profileBox'), cfg, { initialView: st.profileInit, openAdmin: async () => { view = 'admin'; renderNav(); draw(); } }); } else if (view === 'admin') await drawAdmin(); } catch (e) { if (cfg) T.errorBlock(app, e, draw); else T.errorBlock(app, e, () => location.reload()); } }

  async function drawHome() {
    await loadCfg();
    app.innerHTML = `${top('AI yordamchi')}<div class="stack fade-in"><section class="ai-hero"><div class="orb a"></div><div class="orb b"></div><span class="sp">${icon('sparkles', 13)} Sun'iy intellekt yordamchi</span><h2>Har qanday savolingizga<br>aqlli javob oling</h2><p>Suhbatlashing, matn yozing, tarjima qiling, matnni tahrirlang yoki rasmni tahlil qiling — barchasi bir joyda.</p></section>
      ${!cfg.configured ? `<div class="ai-banner">${icon('info', 18)}<div><b>AI hali sozlanmagan.</b><br>Bot egasi Railway Variables bo'limida <code>AI_API_KEY</code> (va kerak bo'lsa <code>AI_API_URL</code>, <code>AI_MODEL</code>) ni kiritishi kerak. Sozlanmaguncha xabarlarga javob berilmaydi.</div></div>` : ''}
      <div><div class="row between" style="margin-bottom:9px"><h3 style="font-size:15px">Rejimni tanlang</h3><span class="badge ${cfg.configured ? 'ok' : 'warn'}">${cfg.configured ? 'AI ulangan' : 'Sozlanmagan'}</span></div><div class="ai-modes">${cfg.modes.map(m => `<button class="ai-mode" data-mode="${m.key}"><div class="mi">${m.emoji}</div><div><b>${esc(m.title)}</b><span>${esc(m.hint)}</span></div></button>`).join('')}</div></div>
      <div><div class="row between" style="margin-bottom:9px"><h3 style="font-size:15px">Suhbatlar tarixi</h3><span class="badge info">${cfg.conversations.length} ta</span></div>${cfg.conversations.map(c => `<div class="ai-conv"><div class="ci">${(cfg.modes.find(m => m.key === c.mode) || {}).emoji || '💬'}</div><div class="grow" data-openconv="${c.id}"><div class="ct">${esc(c.title)}</div><div class="cm">${dt(c.updated_at)}</div></div><button class="icon-btn" data-delconv="${c.id}">${icon('trash', 16)}</button></div>`).join('') || '<div class="ad-empty">Suhbatlar yo\'q. Yuqoridan rejim tanlab boshlang.</div>'}</div>
      <p class="tiny dim center">AI javoblari xato bo'lishi mumkin. Muhim ma'lumotlarni tekshirib oling.</p></div>`;
    hookTop();
    app.querySelectorAll('[data-mode]').forEach(el => el.onclick = async () => { T.haptic('light'); try { const r = await api('/conversations', { method: 'POST', body: { mode: el.dataset.mode } }); st.conv = r.conversation; st.messages = []; view = 'chat'; await openConv(r.conversation.id, false); } catch (e) { T.toast(e.message, 'error'); } });
    app.querySelectorAll('[data-openconv]').forEach(el => el.onclick = async () => { try { T.loading(app, 'Suhbat ochilmoqda...'); await openConv(+el.dataset.openconv, true); } catch (e) { T.toast(e.message, 'error'); await drawHome(); } });
    app.querySelectorAll('[data-delconv]').forEach(el => el.onclick = e => { e.stopPropagation(); T.confirm("Suhbatni o'chirish", "Barcha xabarlar o'chiriladi.", async () => { try { await api('/conversations/' + el.dataset.delconv, { method: 'DELETE' }); T.toast("O'chirildi", 'success'); await drawHome(); } catch (e2) { T.toast(e2.message, 'error'); } }, "O'chirish", true); });
  }
  async function openConv(id, withMessages) {
    const r = await api('/conversations/' + id); st.conv = r.conversation; cfg.configured = r.configured; st.messages = r.messages; view = 'chat'; window.scrollTo(0, 0);
    if (!withMessages) { drawChat(); return; }
    drawChat();
  }
  function msgHtml(m) { const img = m.image_url && !m.image_url.startsWith('[') ? `<img class="mimg" src="${esc(m.image_url)}" alt="" onerror="this.style.display='none'">` : ''; return `<div class="ai-msg ${m.role}">${img}${esc(m.content)}</div>`; }
  function drawChat() {
    const c = st.conv, mode = cfg.modes.find(m => m.key === c.mode) || { emoji: '💬', title: c.title, hint: '' };
    app.innerHTML = `${top(c.title, mode.emoji + ' ' + mode.title, true)}<div class="stack fade-in" style="min-height:calc(100vh - 200px)"><span class="ai-chipm">${mode.emoji} ${esc(mode.title)}</span><div class="ai-chat" id="aiChat">${st.messages.map(msgHtml).join('') || `<div class="empty" style="padding:26px 12px">${T.icon(mode.emoji.length <= 2 ? 'sparkles' : 'sparkles', 26).replace('sparkles', 'sparkles')}<h3 style="font-size:15px">${esc(mode.title)}</h3><p>${esc(mode.hint)}</p></div>`}</div>
      ${!cfg.configured ? `<div class="ai-banner">${icon('info', 18)}<div>AI sozlanmagan. Bot egasi <code>AI_API_KEY</code> kalitini kiritishi kerak.</div></div>` : ''}
      ${c.mode === 'analyze' ? `<div class="field" style="margin:0"><label>Rasm havolasi (URL)</label><input class="input" id="aiImgUrl" placeholder="https://example.com/rasm.jpg" value="${esc(st.imgUrl || '')}"></div>` : ''}
      <div class="ai-composer"><textarea id="aiInput" rows="1" placeholder="${c.mode === 'analyze' ? "Rasm haqida savol (ixtiyoriy)..." : 'Xabaringizni yozing...'}" maxlength="8000"></textarea><button class="send" id="aiSend" ${st.sending ? 'disabled' : ''}>${icon('send', 19)}</button></div>
      <p class="tiny dim center">Xabarlar AI provayderiga yuboriladi. Shaxsiy maxfiy ma'lumotlarni yozmang.</p></div>`;
    hookTop(async () => { view = 'home'; renderNav(); await drawHome(); });
    const chat = $$('aiChat'), input = $$('aiInput'), imgUrl = $$('aiImgUrl');
    const scroll = () => window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });
    scroll();
    const autoGrow = () => { input.style.height = 'auto'; input.style.height = Math.min(120, input.scrollHeight) + 'px'; };
    input.oninput = autoGrow; input.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } };
    if (imgUrl) imgUrl.oninput = () => { st.imgUrl = imgUrl.value; };
    async function send() {
      const text = input.value.trim(), image = c.mode === 'analyze' ? (imgUrl ? imgUrl.value.trim() : '') : '';
      if (c.mode === 'analyze' && !image) { T.toast('Rasm havolasini kiriting', 'warning'); return; }
      if (!text && !(c.mode === 'analyze' && image)) { T.toast('Xabar yozing', 'warning'); return; }
      if (st.sending) return;
      if (!cfg.configured) { T.toast("AI hozircha sozlanmagan. Bot egasi AI_API_KEY kiritishi kerak.", 'warning', 4200); return; }
      st.sending = true; input.disabled = true; $$('aiSend').disabled = true;
      const temp = { id: 'tmp' + Date.now(), role: 'user', content: text || 'Bu rasmni tahlil qilib bering.', image_url: c.mode === 'analyze' ? image : null };
      st.messages.push(temp); chat.insertAdjacentHTML('beforeend', msgHtml(temp));
      const typing = document.createElement('div'); typing.className = 'ai-typing'; typing.innerHTML = '<i></i><i></i><i></i>'; chat.appendChild(typing); input.value = ''; autoGrow(); scroll();
      try {
        const r = await api(`/conversations/${c.id}/messages`, { method: 'POST', body: { message: text, image_url: image || null } });
        st.messages[st.messages.length - 1] = r.user_message; st.messages.push(r.assistant_message); typing.remove(); chat.insertAdjacentHTML('beforeend', msgHtml(r.assistant_message)); if (st.messages.length <= 2) { c.title = (text ? text.slice(0, 60) : 'Rasm tahlili'); const h = app.querySelector('.topbar h1'); if (h) h.textContent = c.title; } scroll();
      } catch (e) { typing.remove(); if (st.messages[st.messages.length - 1] === temp) st.messages.pop(); chat.insertAdjacentHTML('beforeend', `<div class="aw-note" style="color:#fda4af;border-color:rgba(251,113,133,.3);background:rgba(251,113,133,.08)">${esc(e.message)}</div>`); T.toast(e.message, 'error', 4500); scroll(); }
      finally { st.sending = false; input.disabled = false; $$('aiSend').disabled = false; input.focus(); }
    }
    $$('aiSend').onclick = send;
  }

  // ----------------------------- ADMIN -----------------------------
  async function drawAdmin() {
    if (!cfg.is_manager) { T.errorBlock(app, { message: "Bu bo'lim faqat bot egasi uchun." }, draw); return; }
    app.innerHTML = `${top('Admin panel')}<div class="tabs"><button class="tab ${st.adminTab === 'info' ? 'active' : ''}" data-atab="info">AI holati</button><button class="tab ${st.adminTab === 'manage' ? 'active' : ''}" data-atab="manage">Kanallar, promokod, referal</button></div><div id="adminBody"></div>`;
    hookTop();
    app.querySelectorAll('[data-atab]').forEach(b => b.onclick = () => { st.adminTab = b.dataset.atab; drawAdmin(); });
    const box = $$('adminBody'); if (st.adminTab === 'manage') { await ChildWidgets.renderAdmin(box, cfg); return; }
    await loadCfg();
    box.innerHTML = `<div class="stack sm fade-in"><div class="card"><div class="row between"><div class="card-title" style="margin:0">${icon('sparkles', 18)} AI ulanish holati</div><span class="badge ${cfg.configured ? 'ok' : 'err'}">${cfg.configured ? 'Ulangan' : 'Sozlanmagan'}</span></div><p class="small muted" style="margin-top:10px;line-height:1.6">AI provayder kaliti xavfsizlik uchun faqat server muhit o'zgaruvchilarida saqlanadi. Uni Railway → Variables bo'limida quyidagi nomlar bilan kiriting:</p><div class="ad-note" style="margin-top:10px"><b>AI_API_KEY</b> — OpenAI-mos API kaliti (majburiy)<br><b>AI_API_URL</b> — API bazaviy manzili (standart: https://api.openai.com/v1)<br><b>AI_MODEL</b> — model nomi (standart: gpt-4o-mini)</div><p class="small muted" style="margin-top:10px;line-height:1.6">Kalit kiritilmaguncha foydalanuvchilarga xabar yuborilganda halol xatolik ko'rsatiladi — soxta javob berilmaydi. Kalitni keyin kiritganingizda botni qayta ishga tushiring.</p></div><div class="card"><div class="card-title">${icon('info', 18)} Rejimlar</div>${cfg.modes.map(m => `<div class="row between" style="padding:8px 0;border-bottom:1px solid var(--line)"><span class="small">${m.emoji} ${esc(m.title)}</span><span class="tiny muted">${esc(m.key)}</span></div>`).join('')}</div></div>`;
  }
  (async function init() { try { await loadCfg(); if (view === 'admin' && !cfg.is_manager) view = 'home'; renderNav(); await draw(); } catch (e) { T.errorBlock(app, e, () => location.reload()); } })();
})();
