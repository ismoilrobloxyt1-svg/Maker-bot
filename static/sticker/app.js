(function () {
  const T = window.TG, { icon, esc, dt } = T;
  const app = document.getElementById('app'), navEl = document.getElementById('nav');
  const api = (p, o = {}) => T.api('/api/apps/sticker' + p, Object.assign({}, o, { params: Object.assign({ bot: T.botId }, o.params || {}) }));
  let cfg = null, view = T.page === 'packs' ? 'packs' : T.page === 'profile' ? 'profile' : T.page === 'admin' ? 'admin' : 'create';
  const st = { mode: 'image', imageData: null, emoji: '😀', style: 'dark', packId: '', packTitle: '', text: '', profileInit: T.page === 'referral' ? 'referral' : 'main' };
  const $$ = id => app.querySelector('#' + id);
  T.initTelegram();
  function renderNav() { if (!cfg) return; navEl.classList.remove('hidden'); const items = [['create', 'palette', 'Stiker yasash'], ['packs', 'gift', "To'plamlarim"], ['profile', 'user', 'Profil']]; if (cfg.is_manager) items.push(['admin', 'shield', 'Admin']); navEl.innerHTML = items.map(([k, ic, l]) => `<button class="nav-item ${view === k ? 'active' : ''}" data-nav="${k}">${icon(ic, 21)}<span>${l}</span></button>`).join(''); }
  navEl.addEventListener('click', async e => { const b = e.target.closest('[data-nav]'); if (!b) return; T.haptic('light'); view = b.dataset.nav; if (view === 'profile') st.profileInit = 'main'; renderNav(); await draw(); });
  function top(sub = '') { return `<div class="topbar"><div class="brand"><div class="brand-mark">🎨</div><div><h1>${esc({ create: 'Stiker yasash', packs: "Stiker to'plamlarim", profile: 'Profil', admin: 'Admin panel' }[view] || cfg.title)}</h1><div class="sub">${esc(sub || cfg.bot.name)}</div></div></div><button class="icon-btn" id="topProf">${T.avatar(cfg.user, 32)}</button></div>`; }
  function hookTop() { const b = $$('topProf'); if (b) b.onclick = async () => { view = 'profile'; st.profileInit = 'main'; renderNav(); await draw(); }; }
  async function loadCfg() { cfg = await api('/config'); renderNav(); }
  async function draw() { try { if (!cfg) await loadCfg(); if (view === 'create') drawCreate(); else if (view === 'packs') drawPacks(); else if (view === 'profile') { app.innerHTML = `${top('Profil')}<div id="profileBox"></div>`; hookTop(); await ChildWidgets.renderProfile($$('profileBox'), cfg, { initialView: st.profileInit, openAdmin: async () => { view = 'admin'; renderNav(); draw(); } }); } else if (view === 'admin') await drawAdmin(); } catch (e) { if (cfg) T.errorBlock(app, e, draw); else T.errorBlock(app, e, () => location.reload()); } }

  function drawCreate() {
    const isImg = st.mode === 'image', stl = cfg.styles.find(s => s.key === st.style) || cfg.styles[0];
    app.innerHTML = `${top('Telegram stiker yasash')}<div class="stack fade-in"><section class="sk-hero"><h2>O'z stikeringizni yarating</h2><p>Rasm yuklang yoki matn yozing — 512×512 WebP stiker tayyorlanadi va Telegram to'plamiga qo'shiladi.</p></section>
      <div class="sk-modes"><button class="sk-mode ${isImg ? 'on' : ''}" data-mode="image"><div class="mi">${icon('palette', 19)}</div><b>Rasmdan stiker</b><span>PNG, JPG yoki WEBP yuklang</span></button><button class="sk-mode ${!isImg ? 'on' : ''}" data-mode="text"><div class="mi">${icon('edit', 19)}</div><b>Matnli stiker</b><span>So'z yozing, fon va uslub tanlang</span></button></div>
      <div class="card"><div class="card-title">${icon(isImg ? 'palette' : 'edit', 18)} ${isImg ? 'Rasm yuklash' : 'Matn va uslub'}</div>
        ${isImg ? `<div class="sk-drop" id="skDrop">${st.imageData ? `<div class="sk-preview"><img src="${st.imageData}" alt=""><span class="emo">${st.emoji}</span></div><b>Rasm tanlandi</b><span>Boshqa rasm tanlash uchun bosing</span>` : `<div class="di">${icon('plus', 26)}</div><b>Rasm tanlang</b><span>PNG, JPG yoki WEBP · kamida 100×100 · markazga moslashtiriladi</span>`}<input type="file" id="skFile" accept="image/png,image/jpeg,image/webp"></div>`
        : `<div class="sk-preview" style="background:linear-gradient(160deg,${stl.colors[0]},${stl.colors[1]})"><span style="font-size:17px;font-weight:800;color:#fff;padding:10px;text-align:center;word-break:break-word;line-height:1.2">${esc(st.text || 'Matningiz')}</span><span class="emo">${st.emoji}</span></div><div class="field"><label>Matn (maks. 120 belgi)</label><input class="input" id="skText" maxlength="120" placeholder="Masalan: Salom!" value="${esc(st.text)}"></div><div class="field"><label>Uslub</label><div class="sk-styles">${cfg.styles.map(s => `<button class="sk-style ${st.style === s.key ? 'on' : ''}" data-style="${s.key}" style="background:linear-gradient(150deg,${s.colors[0]},${s.colors[1]})"><span>${esc(s.title)}</span></button>`).join('')}</div></div>`}
        <div class="field" style="margin-top:11px"><label>Emoji (stiker uchun)</label><div class="sk-emojis">${cfg.emojis.map(e => `<button class="sk-emoji ${st.emoji === e ? 'on' : ''}" data-emoji="${e}" type="button">${e}</button>`).join('')}</div></div>
      </div>
      <div class="card"><div class="card-title">${icon('gift', 18)} Qaysi to'plamga qo'shiladi?</div><div class="field"><label>To'plam</label><select class="select" id="skPack"><option value="">➕ Yangi to'plam yaratish</option>${cfg.packs.map(p => `<option value="${p.id}" ${String(st.packId) === String(p.id) ? 'selected' : ''}>${esc(p.title)} (${p.count} ta stiker)</option>`).join('')}</select></div><div class="field ${st.packId ? 'hidden' : ''}" id="skTitleWrap"><label>Yangi to'plam nomi</label><input class="input" id="skPackTitle" maxlength="64" placeholder="Masalan: Mening stikerlarim" value="${esc(st.packTitle)}"></div><p class="tiny muted">Har bir to'plamda ko'pi bilan 120 ta stiker bo'ladi. Yangi to'plam birinchi stikeringiz bilan birga yaratiladi.</p></div>
      <button class="btn btn-primary btn-block" id="skGo">${icon('sparkles', 19)} Stiker yaratish</button>
      <p class="tiny dim center">Botni Telegram'da ochib /start bosgan bo'lishingiz kerak — aks holda Telegram stikerni qabul qilmaydi.</p></div>`;
    hookTop();
    app.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => { st.mode = b.dataset.mode; drawCreate(); });
    app.querySelectorAll('[data-emoji]').forEach(b => b.onclick = () => { st.emoji = b.dataset.emoji; drawCreate(); });
    app.querySelectorAll('[data-style]').forEach(b => b.onclick = () => { st.style = b.dataset.style; drawCreate(); });
    const tx = $$('skText'); if (tx) { tx.oninput = () => { st.text = tx.value; const pv = app.querySelector('.sk-preview span'); if (pv) pv.textContent = st.text || 'Matningiz'; }; }
    const fl = $$('skFile'); if (fl) fl.onchange = () => { const f = fl.files[0]; if (!f) return; if (f.size > 8 * 1024 * 1024) { T.toast('Rasm 8 MB dan kichik bo\'lsin', 'error'); return; } const fr = new FileReader(); fr.onload = () => { const im = new Image(); im.onload = () => { try { const c = document.createElement('canvas'); c.width = 512; c.height = 512; const g = c.getContext('2d'); const scale = Math.max(512 / im.width, 512 / im.height); const w = im.width * scale, h = im.height * scale; g.drawImage(im, (512 - w) / 2, (512 - h) / 2, w, h); st.imageData = c.toDataURL('image/png'); T.toast('Rasm tayyor', 'success'); drawCreate(); } catch (e) { T.toast('Rasmni o\'qib bo\'lmadi', 'error'); } }; im.onerror = () => T.toast('Rasmni o\'qib bo\'lmadi. Boshqa fayl tanlang.', 'error'); im.src = fr.result; }; fr.readAsDataURL(f); };
    const pk = $$('skPack'); if (pk) pk.onchange = () => { st.packId = pk.value; const tw = $$('skTitleWrap'); if (tw) tw.classList.toggle('hidden', !!st.packId); };
    T.asyncButton($$('skGo'), async () => {
      st.packTitle = ($$('skPackTitle') || {}).value || st.packTitle;
      let body;
      if (st.mode === 'image') { if (!st.imageData) throw new Error('Avval rasm yuklang'); body = { image_base64: st.imageData, emoji: st.emoji, pack_id: st.packId ? Number(st.packId) : null, pack_title: st.packId ? '' : st.packTitle.trim() }; }
      else { if (!st.text.trim()) throw new Error('Matn kiriting'); body = { text: st.text.trim(), emoji: st.emoji, style: st.style, pack_id: st.packId ? Number(st.packId) : null, pack_title: st.packId ? '' : st.packTitle.trim() }; }
      const r = await api(st.mode === 'image' ? '/stickers/image' : '/stickers/text', { method: 'POST', body });
      await loadCfg(); st.packId = r.pack.id; st.imageData = null; st.text = '';
      T.modal({ title: 'Stiker tayyor! 🎉', body: `<div class="sk-result"><div class="ok">${icon('check', 30)}</div><h3>${esc(r.message || 'Stiker tayyor')}</h3><p>«${esc(r.pack.title)}» to'plamida ${r.pack.count} ta stiker bor. Quyidagi tugma orqali Telegram'da ochib ko'ring.</p><div class="rs-ref" style="margin-top:11px;text-align:left"><code>${esc(r.pack.link)}</code><button class="icon-btn" id="skResCopy">${icon('copy', 16)}</button></div></div>`, actions: [{ text: 'Yana yasash', className: 'btn-ghost' }, { text: `${icon('send', 16)} Telegram'da ochish`, className: 'btn-primary', onClick: () => { try { if (T.tg && T.tg.openTelegramLink) T.tg.openTelegramLink(r.pack.link); else window.open(r.pack.link, '_blank'); } catch (e) { window.open(r.pack.link, '_blank'); } } }] });
      const cp = document.querySelector('#skResCopy'); if (cp) cp.onclick = () => T.copy(r.pack.link);
      await drawCreate();
    });
  }
  function drawPacks() {
    app.innerHTML = `${top("Yaratgan stikerlaringiz")}<div class="stack fade-in"><div class="row between"><h2 style="font-size:18px">To'plamlarim</h2><span class="badge info">${cfg.packs.length} ta</span></div>${cfg.packs.map(p => `<div class="sk-pack"><div class="pi">${p.emoji || '🎨'}</div><div class="grow"><div class="pn">${esc(p.title)}</div><div class="pm">${p.count} ta stiker · ${dt(p.created_at)}</div></div><button class="btn btn-primary btn-sm" data-open="${enc(p.link)}">${icon('send', 14)} Ochish</button></div>`).join('') || T.empty('gift', "To'plamlar yo'q", "«Stiker yasash» bo'limida birinchi stikeringizni yarating.")}</div>`;
    hookTop(); app.querySelectorAll('[data-open]').forEach(el => el.onclick = () => { const u = dec(el.dataset.open); try { if (T.tg && T.tg.openTelegramLink) T.tg.openTelegramLink(u); else window.open(u, '_blank'); } catch (e) { window.open(u, '_blank'); } });
  }
  function enc(s) { return encodeURIComponent(s); } function dec(s) { return decodeURIComponent(s); }

  async function drawAdmin() {
    if (!cfg.is_manager) { T.errorBlock(app, { message: "Bu bo'lim faqat bot egasi uchun." }, draw); return; }
    app.innerHTML = `${top('Admin panel')}<div id="adminBody"></div>`; hookTop();
    await ChildWidgets.renderAdmin($$('adminBody'), cfg);
  }
  (async function init() { try { await loadCfg(); if (view === 'admin' && !cfg.is_manager) view = 'create'; renderNav(); await draw(); } catch (e) { T.errorBlock(app, e, () => location.reload()); } })();
})();
