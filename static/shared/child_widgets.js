/* Reusable child-bot Admin panel and Profile/Referral widgets. Each app wraps these with its own layout. */
(function () {
  const T = window.TG;
  const esc = T.esc, money = T.money, icon = T.icon, dt = T.dt, day = T.day;

  function appApi(slug, botId) {
    return (path, opts = {}) => {
      const params = Object.assign({ bot: botId }, opts.params || {});
      return T.api(`/api/apps/${slug}${path}`, Object.assign({}, opts, { params }));
    };
  }

  const KIND_META = {
    mandatory: { title: 'Majburiy obuna kanallari', emoji: 'megaphone', desc: "Foydalanuvchi botdan foydalanishdan oldin shu kanallarga obuna bo'lishi shart. Bot kanalda administrator bo'lishi kerak." },
    promo: { title: 'Promokod kanali', emoji: 'ticket', desc: "Yangi promokod yaratilganda e'lon avtomatik shu kanalga yuboriladi." },
    orders: { title: 'Buyurtmalar kanali', emoji: 'card', desc: "Yangi buyurtmalar, to'lovlar va holat o'zgarishlari shu kanalga avtomatik yuboriladi." },
  };

  async function renderAdmin(container, cfg, opts = {}) {
    const slug = cfg.app, botId = cfg.bot.id;
    const api = appApi(slug, botId);
    const state = { tab: opts.tab || 'channels', channels: [], channelKind: '', adding: false, promos: [], referral: null, overview: null, loading: true };

    container.innerHTML = `<div class="aw-wrap"><div class="tabs aw-tabs">
      <button class="tab" data-awtab="channels">Kanallar</button><button class="tab" data-awtab="promos">Promokodlar</button>
      <button class="tab" data-awtab="referral">Referal</button><button class="tab" data-awtab="subscription">Obuna</button></div>
      <div id="awBody">${''}</div></div>`;
    const body = container.querySelector('#awBody');

    async function load() {
      body.innerHTML = `<div class="loading-wrap"><div class="spinner"></div><p>Yuklanmoqda...</p></div>`;
      try {
        if (state.tab === 'channels') state.channels = (await api('/admin/channels')).channels || [];
        if (state.tab === 'promos') state.promos = (await api('/admin/promo-codes')).promo_codes || [];
        if (state.tab === 'referral') state.referral = await api('/admin/referral');
        if (state.tab === 'subscription') state.overview = await api('/admin/overview');
        state.loading = false; draw();
      } catch (e) { T.errorBlock(body, e, load); }
    }

    function draw() {
      container.querySelectorAll('[data-awtab]').forEach(b => b.classList.toggle('active', b.dataset.awtab === state.tab));
      if (state.tab === 'channels') drawChannels();
      else if (state.tab === 'promos') drawPromos();
      else if (state.tab === 'referral') drawReferral();
      else drawSubscription();
    }

    function drawChannels() {
      const kind = state.channelKind || 'mandatory';
      const meta = KIND_META[kind];
      const list = state.channels.filter(c => c.kind === kind);
      body.innerHTML = `<div class="stack sm">
        <div class="chips">${Object.keys(KIND_META).map(k => `<button class="chip ${k === kind ? 'active' : ''}" data-ckind="${k}">${KIND_META[k].title.split(' ')[0]} (${state.channels.filter(c => c.kind === k).length})</button>`).join('')}</div>
        <div class="aw-kind"><div class="kico">${icon(meta.emoji, 19)}</div><div><div class="kname">${meta.title}</div><div class="kdesc">${meta.desc}</div></div></div>
        ${list.map(c => `<div class="aw-item ${c.enabled ? '' : 'off'}">
          <div class="row between"><div class="grow"><div class="t">${esc(c.title || c.username || c.chat_id)}</div><div class="s">${c.username ? '@' + esc(c.username) + ' · ' : ''}ID: ${esc(c.chat_id)}</div></div><span class="badge ${c.enabled ? 'ok' : 'stopped'}">${c.enabled ? 'Yoqilgan' : "O'chirilgan"}</span></div>
          <div class="aw-actions"><button class="btn btn-ghost btn-sm" data-ctest="${c.id}">${icon('refresh', 15)} Test</button><button class="btn btn-ghost btn-sm" data-cedit="${c.id}">${icon('edit', 15)} Tahrir</button><button class="btn btn-ghost btn-sm" data-ctoggle="${c.id}">${c.enabled ? 'O\'chirish' : 'Yoqish'}</button><button class="btn btn-danger btn-sm" data-cdel="${c.id}">${icon('trash', 15)}</button></div>
        </div>`).join('') || `<div class="aw-empty">Bu turda kanal yo'q. Quyida qo'shing.</div>`}
        ${state.adding ? `<div class="aw-form"><div class="field"><label>Kanal turi</label><select class="select" id="newChKind">${Object.keys(KIND_META).map(k => `<option value="${k}" ${k === kind ? 'selected' : ''}>${KIND_META[k].title}</option>`).join('')}</select></div>
          <div class="field"><label>Kanal ID yoki @username</label><input class="input" id="newChId" placeholder="-1001234567890 yoki @kanalim"></div>
          <div class="row"><button class="btn btn-primary grow" id="newChSave">${icon('check', 17)} Qo'shish</button><button class="btn btn-ghost" id="newChCancel">Bekor</button></div>
          <div class="aw-note">Botni kanalga qo'shing va administrator huquqlarini bering. Qo'shishdan oldin ulanish tekshiriladi.</div></div>`
          : `<button class="btn btn-primary btn-block" id="chAdd">${icon('plus', 18)} Kanal qo'shish</button>`}
      </div>`;
    }

    function drawPromos() {
      body.innerHTML = `<div class="stack sm">
        <div class="aw-form"><div class="row"><div class="field grow"><label>Promokod (bo'sh — avtomatik)</label><input class="input" id="prCode" placeholder="MASALAN: YOZ2026" maxlength="30"></div>
          <div class="field" style="width:44%"><label>Turi</label><select class="select" id="prKind"><option value="percent">Chegirma %</option><option value="fixed">Chegirma so'm</option><option value="bonus">Bonus % (hisob to'ldirish)</option></select></div></div>
          <div class="row"><div class="field grow"><label>Qiymat</label><input class="input" id="prValue" type="number" min="1" placeholder="10"></div><div class="field grow"><label>Limit</label><input class="input" id="prLimit" type="number" min="1" value="100"></div></div>
          <div class="field"><label>Muddat (ixtiyoriy)</label><input class="input" id="prExpire" type="datetime-local"></div>
          <button class="btn btn-primary btn-block" id="prCreate">${icon('send', 17)} Yaratish va kanalga e'lon qilish</button>
          <div class="aw-note">Percent/fixed — buyurtma va obunalarga chegirma. Bonus — hisobni to'ldirishga qo'shimcha foiz. Promokod Promokod kanaliga avtomatik e'lon qilinadi.</div></div>
        ${state.promos.map(p => `<div class="aw-item ${p.active ? '' : 'off'}">
          <div class="row between"><div class="grow"><div class="t" style="letter-spacing:.5px">${esc(p.code)}</div><div class="s">${esc(p.description)}</div></div><span class="badge ${p.active ? 'ok' : 'stopped'}">${p.active ? 'Faol' : "O'chirilgan"}</span></div>
          <div class="aw-actions"><button class="btn btn-ghost btn-sm" data-ptoggle="${p.id}">${p.active ? 'O\'chirish' : 'Yoqish'}</button><button class="btn btn-ghost btn-sm" data-pedit="${p.id}">${icon('edit', 15)} Limit</button><button class="btn btn-danger btn-sm" data-pdel="${p.id}">${icon('trash', 15)} O'chirish</button></div></div>`).join('') || `<div class="aw-empty">Hozircha promokodlar yo'q.</div>`}
      </div>`;
    }

    function drawReferral() {
      const r = state.referral, s = r.setting, su = r.summary;
      body.innerHTML = `<div class="stack sm">
        <div class="card"><div class="card-title">${icon('users', 18)} Referal sozlamalari</div>
          <div class="row between" style="margin-bottom:10px"><div><div class="bold" style="font-size:14px">Referal tizimi</div><div class="small muted">O'chirilsa, yangi komissiyalar hisoblanmaydi</div></div><button class="switch ${s.enabled ? 'on' : ''}" id="refToggle" aria-label="Yoqish"></button></div>
          <div class="split"><div class="field"><label>Komissiya foizi (%)</label><input class="input" id="refPercent" type="number" min="0" max="80" value="${s.percent}"></div><div class="field"><label>Kutish soati</label><input class="input" id="refHold" type="number" min="0" max="720" value="${s.hold_hours}"></div></div>
          <button class="btn btn-primary btn-block" id="refSave">${icon('check', 17)} Sozlamalarni saqlash</button></div>
        <div class="split-3"><div class="ref-stat"><div class="l">Jami komissiya</div><div class="v">${money(su.total)}</div></div><div class="ref-stat hl"><div class="l">Kutilmoqda</div><div class="v">${money(su.pending)}</div></div><div class="ref-stat"><div class="l">Balansda</div><div class="v">${money(su.available)}</div></div></div>
        ${r.commissions.map(c => `<div class="aw-comm"><div class="row between"><span class="bold">${esc(c.description || 'Komissiya')}</span><span class="badge ${c.status}">${c.status}</span></div><div class="small muted" style="margin-top:4px">Baza: ${money(c.base_amount)} · ${c.percent}% = <b style="color:var(--accent)">${money(c.amount)}</b> · ${dt(c.created_at)}</div></div>`).join('') || `<div class="aw-empty">Hozircha referal komissiyalari yo'q. Foydalanuvchilar pullik xizmat sotib olganda komissiya shu yerda paydo bo'ladi.</div>`}
      </div>`;
    }

    function drawSubscription() {
      const o = state.overview;
      body.innerHTML = `<div class="card"><div class="card-title">${icon('calendar', 18)} Obuna holati</div>
        <div class="row between" style="margin-bottom:8px"><span class="muted small">Bot</span><b>${esc(o.name)} · @${esc(o.username)}</b></div>
        <div class="row between" style="margin-bottom:8px"><span class="muted small">Holat</span><span class="badge ${o.effective_status}">${esc(o.effective_status)}</span></div>
        <div class="row between" style="margin-bottom:8px"><span class="muted small">Obuna tugashi</span><b>${dt(o.subscription_end)}</b></div>
        <div class="row between" style="margin-bottom:8px"><span class="muted small">Qolgan kunlar</span><b>${o.days_left} kun</b></div>
        <div class="row between"><span class="muted small">Tarif</span><b>${o.is_trial ? '7 kunlik bepul sinov' : 'Oylik obuna'}</b></div>
        <div class="aw-note" style="margin-top:12px">Obunani yangilash, to'xtatish yoki qayta ishga tushirish uchun Maker Bot ichidagi <b>📂 Mening botlarim</b> bo'limidan foydalaning. Muddat tugasa bot vaqtincha to'xtaydi, to'lovdan keyin avtomatik qayta ishga tushadi.</div></div>
        <div class="split"><div class="ref-stat"><div class="l">A'zolar</div><div class="v">${o.members_count}</div></div><div class="ref-stat"><div class="l">Kanallar</div><div class="v">${o.channels_count}</div></div><div class="ref-stat"><div class="l">Buyurtmalar</div><div class="v">${o.orders_count}</div></div><div class="ref-stat hl"><div class="l">Tushum</div><div class="v">${money(o.orders_revenue)}</div></div></div>
        ${(o.subscription.history || []).map(p => `<div class="aw-comm"><div class="row between"><span>${esc(p.description)}</span><b>${money(p.amount_som)}</b></div><div class="tiny muted">${dt(p.paid_at)}</div></div>`).join('')}`;
    }

    container.addEventListener('click', async e => {
      const tabBtn = e.target.closest('[data-awtab]');
      if (tabBtn) { state.tab = tabBtn.dataset.awtab; state.adding = false; load(); return; }
      const ck = e.target.closest('[data-ckind]'); if (ck) { state.channelKind = ck.dataset.ckind; state.adding = false; draw(); return; }
      try {
        if (e.target.closest('#chAdd')) { state.adding = true; draw(); return; }
        if (e.target.closest('#newChCancel')) { state.adding = false; draw(); return; }
        if (e.target.closest('#newChSave')) {
          const k = container.querySelector('#newChKind').value, chat = container.querySelector('#newChId').value.trim();
          if (!chat) throw new Error('Kanal ID yoki username kiriting');
          const r = await api('/admin/channels', { method: 'POST', body: { kind: k, chat_id: chat } });
          T.toast('Kanal ulandi: ' + r.channel.title, 'success'); state.channelKind = k; state.adding = false; await load(); return;
        }
        const ctest = e.target.closest('[data-ctest]');
        if (ctest) { const r = await api(`/admin/channels/${ctest.dataset.ctest}/test`, { method: 'POST' }); T.toast(r.message || 'Ulanish ishlaydi', 'success'); await load(); return; }
        const ctoggle = e.target.closest('[data-ctoggle]');
        if (ctoggle) { const c = state.channels.find(x => x.id == ctoggle.dataset.ctoggle); await api(`/admin/channels/${c.id}`, { method: 'PATCH', body: { enabled: !c.enabled } }); await load(); return; }
        const cedit = e.target.closest('[data-cedit]');
        if (cedit) {
          const c = state.channels.find(x => x.id == cedit.dataset.cedit);
          T.modal({ title: 'Kanalni tahrirlash', body: `<div class="field"><label>Yangi kanal ID yoki @username</label><input class="input" id="edChId" value="${esc(c.chat_id)}"></div><p class="small muted">Ulanish qayta tekshiriladi.</p>`, actions: [
            { text: 'Bekor qilish', className: 'btn-ghost' },
            { text: 'Saqlash', className: 'btn-primary', onClick: async () => {
              const val = document.querySelector('#edChId').value.trim(); if (!val) { T.toast('ID kiriting', 'error'); return; }
              await api(`/admin/channels/${c.id}`, { method: 'PATCH', body: { chat_id: val } }); T.toast('Kanal yangilandi', 'success'); await load();
            } }] }); return;
        }
        const cdel = e.target.closest('[data-cdel]');
        if (cdel) { T.confirm("Kanalni o'chirish", "Bu kanal sozlamasi o'chiriladi. Majburiy obuna bo'lsa foydalanuvchilar endi undan tekshirilmaydi.", async () => { await api(`/admin/channels/${cdel.dataset.cdel}`, { method: 'DELETE' }); T.toast("Kanal o'chirildi", 'success'); await load(); }, "O'chirish", true); return; }
        if (e.target.closest('#prCreate')) {
          const body = { code: container.querySelector('#prCode').value.trim(), kind: container.querySelector('#prKind').value, value: Number(container.querySelector('#prValue').value), max_uses: Number(container.querySelector('#prLimit').value || 100), expires_at: container.querySelector('#prExpire').value ? new Date(container.querySelector('#prExpire').value).toISOString() : null };
          if (!body.value) throw new Error('Promokod qiymatini kiriting');
          const r = await api('/admin/promo-codes', { method: 'POST', body });
          T.toast(r.announcement_sent ? `Promokod yaratildi va kanalga e'lon qilindi` : `Promokod yaratildi. ${r.note || ''}`, r.announcement_sent ? 'success' : 'warning', 4200); await load(); return;
        }
        const ptoggle = e.target.closest('[data-ptoggle]');
        if (ptoggle) { const p = state.promos.find(x => x.id == ptoggle.dataset.ptoggle); await api(`/admin/promo-codes/${p.id}`, { method: 'PATCH', body: { active: !p.active } }); await load(); return; }
        const pdel = e.target.closest('[data-pdel]');
        if (pdel) { T.confirm("Promokodni o'chirish", "Promokod o'chiriladi. Avval ishlatilganlar tarixi saqlanadi.", async () => { await api(`/admin/promo-codes/${pdel.dataset.pdel}`, { method: 'DELETE' }); T.toast("O'chirildi", 'success'); await load(); }, "O'chirish", true); return; }
        const pedit = e.target.closest('[data-pedit]');
        if (pedit) {
          const p = state.promos.find(x => x.id == pedit.dataset.pedit);
          T.modal({ title: 'Promokod limiti', body: `<div class="field"><label>Maksimal foydalanish (hozir ${p.used_count})</label><input class="input" id="edPLimit" type="number" min="${p.used_count}" value="${p.max_uses}"></div>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: 'Saqlash', className: 'btn-primary', onClick: async () => { await api(`/admin/promo-codes/${p.id}`, { method: 'PATCH', body: { max_uses: Number(document.querySelector('#edPLimit').value) } }); T.toast('Yangilandi', 'success'); await load(); } }] }); return;
        }
        if (e.target.closest('#refToggle')) { const s = state.referral.setting; await api('/admin/referral', { method: 'PUT', body: { enabled: !s.enabled } }); T.toast('Holat o\'zgartirildi', 'success'); await load(); return; }
        if (e.target.closest('#refSave')) {
          const body = { percent: Number(container.querySelector('#refPercent').value), hold_hours: Number(container.querySelector('#refHold').value) };
          await api('/admin/referral', { method: 'PUT', body }); T.toast('Referal sozlamalari saqlandi', 'success'); await load(); return;
        }
      } catch (err) { T.toast(err.message || 'Xatolik', 'error', 4200); }
    });
    await load();
  }

  async function renderProfile(container, cfg, opts = {}) {
    const slug = cfg.app, botId = cfg.bot.id, api = appApi(slug, botId);
    let view = opts.initialView || 'main';
    let profile = null, referral = null;

    async function load() {
      T.loading(container, 'Profil yuklanmoqda...');
      try {
        profile = await api('/profile');
        if (view === 'referral') referral = await api('/referral');
        draw();
      } catch (e) { T.errorBlock(container, e, load); }
    }

    function draw() {
      const u = profile.user;
      if (view === 'referral') {
        const r = referral;
        container.innerHTML = `<div class="stack fade-in">
          <div class="row between"><button class="btn btn-ghost btn-sm" id="refBack">${icon('back', 16)} Profilga qaytish</button><span class="badge info">Profil → Referal</span></div>
          <div class="card glow"><div class="row between" style="margin-bottom:10px"><div><div class="bold" style="font-size:16px">💰 Referal orqali pul ishlash</div><div class="small muted">${r.enabled ? `Har bir to'lovdan ${r.percent}% komissiya` : 'Referal tizimi vaqtincha o\'chirilgan'}</div></div><span class="badge ${r.enabled ? 'ok' : 'stopped'}">${r.enabled ? 'Faol' : "O'chirilgan"}</span></div>
            <div class="ref-link"><code>${esc(r.link || 'Havola bot ishga tushgach paydo bo\'ladi')}</code><button class="icon-btn" id="refCopy" ${r.link ? '' : 'disabled'}>${icon('copy', 17)}</button><button class="icon-btn" id="refShare" ${r.link ? '' : 'disabled'}>${icon('send', 17)}</button></div>
            <div class="tiny muted" style="margin-top:8px">Havolani do'stlaringizga yuboring. Ular ro'yxatdan o'tib pullik xizmat sotib olsa, sizga ${r.percent}% komissiya yoziladi. Daromad ${r.hold_hours} soatdan keyin ichki balansga qo'shiladi. Pul yechish funksiyasi mavjud emas.</div></div>
          <div class="ref-stats"><div class="ref-stat"><div class="l">Taklif qilinganlar</div><div class="v">${r.invited_count}</div></div><div class="ref-stat hl"><div class="l">Jami daromad</div><div class="v">${money(r.total_earned)}</div></div><div class="ref-stat"><div class="l">Kutilayotgan</div><div class="v">${money(r.pending)}</div></div><div class="ref-stat"><div class="l">Balansga qo'shilgan</div><div class="v">${money(r.available)}</div></div><div class="ref-stat"><div class="l">Reyting</div><div class="v">#${r.rating} <span class="small muted">/ ${r.rating_total}</span></div></div><div class="ref-stat"><div class="l">Komissiya</div><div class="v">${r.percent}%</div></div></div>
          <div class="card"><div class="card-title">${icon('users', 18)} Taklif qilinganlar (${r.invited_count})</div>
            ${(r.invited || []).map(i => `<div class="ref-list-item"><div class="li-ico" style="width:32px;height:32px;border-radius:50%;font-size:12px">${esc((i.name || 'U').charAt(0))}</div><div class="grow"><div class="semibold">${esc(i.name)}</div><div class="tiny muted">${i.username ? '@' + esc(i.username) + ' · ' : ''}${day(i.joined_at)}</div></div></div>`).join('') || `<div class="aw-empty">Hali hech kim taklif qilinmagan. Havolani ulashing!</div>`}</div>
          <div class="card"><div class="card-title">${icon('chart', 18)} Daromad tarixi</div>
            ${(r.history || []).map(h => `<div class="ref-list-item"><div class="grow"><div class="semibold">${esc(h.description || 'Komissiya')}</div><div class="tiny muted">${dt(h.created_at)} · ${h.percent}%</div></div><div style="text-align:right"><div class="bold" style="color:var(--accent)">+${money(h.amount)}</div><span class="badge ${h.status}">${h.status === 'pending' ? 'kutilmoqda' : h.status === 'available' ? 'balansda' : 'rad etilgan'}</span></div></div>`).join('') || `<div class="aw-empty">Daromad tarixi hozircha bo'sh.</div>`}</div>
          <div class="card"><div class="card-title">${icon('crown', 18)} Referal reytingi</div>
            ${(r.top || []).map(t => `<div class="ref-list-item"><div class="ref-rank ${t.rank <= 3 ? 'top' : ''}">${t.rank}</div><div class="grow"><div class="semibold">${esc(t.name)} ${t.is_me ? '<span class="badge info">Siz</span>' : ''}</div><div class="tiny muted">${t.username ? '@' + esc(t.username) : ''}</div></div><b>${money(t.total)}</b></div>`).join('') || `<div class="aw-empty">Reyting hali shakllanmagan.</div>`}</div>
        </div>`;
        return;
      }
      container.innerHTML = `<div class="stack fade-in">
        <div class="prof-head">${T.avatar(u, 68)}<div class="grow"><div class="prof-name">${esc(u.full_name || u.first_name)}</div><div class="prof-user">${u.username ? '@' + esc(u.username) : 'username yo\'q'}</div><div class="row wrap" style="margin-top:8px;gap:6px"><span class="badge info">ID: ${u.telegram_id}</span><span class="badge">${day(profile.joined_at)} dan beri</span></div></div></div>
        <div class="prof-menu">
          <button class="pm" id="openReferral"><div class="pm-ico">${icon('gift', 20)}</div><div class="grow"><div class="pm-t">💰 Referal orqali pul ishlash</div><div class="pm-s">${profile.referral_summary.invited_count} ta taklif · ${money(profile.referral_summary.total_earned)} daromad</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
          <button class="pm" id="openRefStats"><div class="pm-ico">${icon('chart', 20)}</div><div class="grow"><div class="pm-t">📊 Referal statistikasi</div><div class="pm-s">Reyting: #${profile.referral_summary.rating} · ${profile.referral_summary.percent}% komissiya</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
          ${profile.is_manager ? `<button class="pm" id="openAdminFromProfile"><div class="pm-ico">${icon('shield', 20)}</div><div class="grow"><div class="pm-t">🛠 Admin panel</div><div class="pm-s">Kanallar, promokodlar, referal va obuna</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>` : ''}
          <button class="pm" id="openSettings"><div class="pm-ico">${icon('settings', 20)}</div><div class="grow"><div class="pm-t">⚙️ Sozlamalar</div><div class="pm-s">Bot ma'lumotlari va ilova sozlamalari</div></div><span class="pm-arrow">${icon('chevron', 18)}</span></button>
        </div>
        <div class="card"><div class="card-title">${icon('bots', 18)} Bot</div><div class="row between"><div><div class="bold">${esc(profile.bot.name)}</div><div class="small muted">@${esc(profile.bot.username)}</div></div><span class="badge ok">${esc((cfg.bot.type_name || 'Bot'))}</span></div></div>
      </div>`;
    }

    container.addEventListener('click', e => {
      if (e.target.closest('#openReferral') || e.target.closest('#openRefStats')) { view = 'referral'; load(); return; }
      if (e.target.closest('#refBack')) { view = 'main'; draw(); return; }
      if (e.target.closest('#refCopy') && referral && referral.link) { T.copy(referral.link); return; }
      if (e.target.closest('#refShare') && referral && referral.link) {
        const share = `https://t.me/share/url?url=${encodeURIComponent(referral.link)}&text=${encodeURIComponent('🎁 ' + cfg.bot.name + ' — menga qo\'shiling!')}`;
        try { if (T.tg && T.tg.openTelegramLink) T.tg.openTelegramLink(share); else window.open(share, '_blank'); } catch (err) { T.copy(referral.link); }
        return;
      }
      if (e.target.closest('#openAdminFromProfile')) { if (opts.openAdmin) opts.openAdmin(); return; }
      if (e.target.closest('#openSettings')) {
        T.modal({ title: 'Sozlamalar', body: `<div class="stack sm"><div class="row between"><span class="muted">Ilova</span><b>${esc(cfg.title)}</b></div><div class="row between"><span class="muted">Bot</span><b>@${esc(cfg.bot.username)}</b></div><div class="row between"><span class="muted">Foydalanuvchi</span><b>${esc(u.first_name)}</b></div><div class="row between"><span class="muted">Til</span><b>O'zbekcha</b></div><div class="row between"><span class="muted">Versiya</span><b>1.0.0</b></div></div><p class="small muted" style="margin-top:12px">Profil rasmi, ism va username Telegram hisobingizdan avtomatik yangilanadi. Referal sozlamalari va daromadlar Profil → Referal bo'limida.</p>`, actions: [{ text: 'Yopish', className: 'btn-primary' }] });
      }
    });
    await load();
  }

  window.ChildWidgets = { appApi, renderAdmin, renderProfile, KIND_META };
})();
