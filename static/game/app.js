(function () {
  const T = window.TG, { icon, esc, fmt, dt } = T;
  const app = document.getElementById('app'), navEl = document.getElementById('nav');
  const api = (p, o = {}) => T.api('/api/apps/game' + p, Object.assign({}, o, { params: Object.assign({ bot: T.botId }, o.params || {}) }));
  let cfg = null, view = T.page === 'profile' ? 'profile' : T.page === 'admin' ? 'admin' : T.page === 'leaderboard' ? 'leaderboard' : 'home';
  const st = { games: [], leaderboard: [], session: null, current: null, result: null, answering: false, answerIndex: null, correctIndex: null, feedback: null, adminTab: 'content', gamesAdmin: [], settings: null, timer: null, profileInit: 'main' };
  const $$ = id => app.querySelector('#' + id);
  T.initTelegram();
  function clearTimer() { if (st.timer) { clearInterval(st.timer); st.timer = null; } }
  function navItems() { const n = [['home', 'game', "O'yinlar"], ['leaderboard', 'crown', 'Reyting'], ['profile', 'user', 'Profil']]; if (cfg && cfg.is_manager) n.push(['admin', 'shield', 'Admin']); return n; }
  function renderNav() { if (!cfg) return; navEl.classList.remove('hidden'); const active = view === 'play' || view === 'result' ? 'home' : view; navEl.innerHTML = navItems().map(([k, ic, l]) => `<button class="nav-item ${active === k ? 'active' : ''}" data-nav="${k}">${icon(ic, 21)}<span>${l}</span></button>`).join(''); }
  navEl.addEventListener('click', async e => { const b = e.target.closest('[data-nav]'); if (!b) return; clearTimer(); T.haptic('light'); view = b.dataset.nav; if (view === 'profile') st.profileInit = 'main'; renderNav(); await draw(); });
  function top(sub = '') { return `<div class="topbar"><div class="brand"><div class="brand-mark">🎮</div><div><h1>${esc({ home: "O'yinlar", leaderboard: 'Reyting', profile: 'Profil', admin: 'Admin panel', play: 'O\'yin', result: 'Natija' }[view] || cfg.title)}</h1><div class="sub">${esc(sub || cfg.bot.name)}</div></div></div><button class="icon-btn" id="topProf">${T.avatar(cfg.user, 32)}</button></div>`; }
  function hookTop() { const b = $$('topProf'); if (b) b.onclick = async () => { clearTimer(); view = 'profile'; st.profileInit = 'main'; renderNav(); await draw(); }; }

  async function loadCfg() { cfg = await api('/config'); st.games = cfg.games; renderNav(); }
  async function draw() {
    try {
      if (!cfg) await loadCfg();
      if (view === 'home') await drawHome(); else if (view === 'leaderboard') await drawLeaderboard(); else if (view === 'profile') await drawProfile(); else if (view === 'admin') await drawAdmin();
    } catch (e) { clearTimer(); if (cfg) T.errorBlock(app, e, draw); else T.errorBlock(app, e, () => location.reload()); }
  }

  async function drawHome() {
    await loadCfg();
    app.innerHTML = `${top("Ball to'plang va reytingda birinchi bo'ling")}<div class="stack fade-in">
      <section class="gm-hero"><div class="lbl">Sizning ballaringiz</div><div class="gm-score"><b>${fmt(cfg.profile.points)}</b><span>ball</span></div><p>${cfg.profile.games_played} ta o'yin · ${cfg.profile.correct_answers}/${cfg.profile.total_answers} to'g'ri javob</p><div class="gm-hero-actions"><button class="btn btn-primary btn-sm" id="bonusBtn" ${cfg.profile.bonus_available ? '' : 'disabled'}>${icon('gift', 16)} ${cfg.profile.bonus_available ? `Kunlik bonus +${cfg.daily_bonus}` : 'Bonus olingan'}</button><button class="btn btn-ghost btn-sm" id="goBoard">${icon('crown', 16)} Reyting</button></div></section>
      <div class="gm-quick"><div class="gm-q"><b>${cfg.profile.games_played}</b><span>O'yinlar</span></div><div class="gm-q"><b>${cfg.profile.correct_answers}</b><span>To'g'ri</span></div><div class="gm-q"><b>${cfg.profile.last_bonus_date ? '✅' : '🎁'}</b><span>Kunlik bonus</span></div></div>
      <div class="row between"><h2 style="font-size:18px">Mavjud o'yinlar</h2><span class="badge info">${st.games.length} ta</span></div>
      ${st.games.map(g => `<button class="gm-game" data-game="${g.id}"><div class="gi">${g.emoji}</div><div class="grow"><div class="gt">${esc(g.title)}</div><div class="gd">${esc(g.description || "Qiziqarli savollar")}</div><div class="gmeta"><span class="badge">${icon('clock', 12)} ${g.time_per_question}s</span><span class="badge ok">+${g.points_per_correct} ball</span><span class="badge info">${g.questions_count} savol</span></div></div><div class="play">${icon('play', 17)}</div></button>`).join('') || T.empty('game', "Hozircha o'yinlar yo'q", "Bot egasi Admin bo'limida o'yin qo'shishi mumkin.")}
    </div>`;
    hookTop();
    $$('goBoard').onclick = async () => { view = 'leaderboard'; renderNav(); draw(); };
    $$('bonusBtn').onclick = async () => { const b = $$('bonusBtn'); T.asyncButton(b, async () => { const r = await api('/bonus', { method: 'POST' }); T.toast(`Kunlik bonus: +${r.bonus} ball!`, 'success'); await drawHome(); }); };
    app.querySelectorAll('[data-game]').forEach(el => el.onclick = async () => { el.disabled = true; try { const g = st.games.find(x => x.id == el.dataset.game); st.session = await api(`/games/${g.id}/session`, { method: 'POST' }); st.game = g; st.current = await api('/sessions/' + st.session.session_id); st.answering = false; st.feedback = null; st.answerIndex = null; st.correctIndex = null; view = 'play'; renderNav(); drawPlay(); } catch (e) { el.disabled = false; T.toast(e.message, 'error', 4200); } });
  }

  function drawPlay() {
    clearTimer();
    const c = st.current, g = st.game, total = c.total || st.session.total;
    app.innerHTML = `${top(g.title)}<div class="card gm-play fade-in">
      <div class="gm-topline"><button class="btn btn-ghost btn-sm" id="quitGame">${icon('back', 15)} Chiqish</button><span class="badge info">Savol ${c.index + 1} / ${total}</span><span class="badge ok">${c.score || 0} ball</span></div>
      <div class="gm-progress"><i style="width:${Math.round(((c.index) / total) * 100)}%"></i></div>
      <div class="gm-timer"><i id="timerBar" style="width:100%"></i></div>
      <div class="gm-question">${esc(c.question.text)}</div>
      <div class="gm-options">${c.question.options.map((o, i) => `<button class="gm-opt" data-opt="${i}" ${st.answering ? 'disabled' : ''}><span class="k">${String.fromCharCode(65 + i)}</span><span>${esc(o)}</span></button>`).join('')}</div>
      <div id="feedback"></div>
      <div class="small muted center" style="margin-top:12px">Har bir to'g'ri javob: +${g.points_per_correct} ball</div>
    </div>`;
    hookTop();
    $$('quitGame').onclick = () => { clearTimer(); view = 'home'; renderNav(); drawHome(); };
    app.querySelectorAll('[data-opt]').forEach(el => el.onclick = () => submitAnswer(+el.dataset.opt));
    if (st.answering) { showAnswerState(); return; }
    let remain = g.time_per_question;
    const bar = $$('timerBar');
    st.timer = setInterval(() => { remain -= 1; if (bar) bar.style.width = Math.max(0, (remain / g.time_per_question) * 100) + '%'; if (remain <= 0) { clearTimer(); if (!st.answering) submitAnswer(-1); } }, 1000);
  }
  function showAnswerState() {
    app.querySelectorAll('[data-opt]').forEach(el => { el.disabled = true; const i = +el.dataset.opt; if (i === st.correctIndex) el.classList.add('correct'); else if (i === st.answerIndex) el.classList.add('wrong'); });
    const fb = $$('feedback'); if (fb) fb.innerHTML = `<div class="gm-feedback ${st.feedback === 'ok' ? 'ok' : 'no'}">${st.feedback === 'ok' ? "✅ To'g'ri javob! +" + st.game.points_per_correct + ' ball' : (st.answerIndex === -1 ? "⏰ Vaqt tugadi!" : "❌ Noto'g'ri javob")}</div>`;
  }
  async function submitAnswer(index) {
    if (st.answering) return; clearTimer(); st.answering = true; st.answerIndex = index;
    app.querySelectorAll('[data-opt]').forEach(el => el.disabled = true);
    try {
      const r = await api(`/sessions/${st.session.session_id}/answer`, { method: 'POST', body: { option_index: index } });
      st.correctIndex = r.correct_index; st.feedback = r.correct ? 'ok' : 'no'; showAnswerState();
      T.haptic(r.correct ? 'medium' : 'light');
      await new Promise(res => setTimeout(res, 1050));
      if (r.finished) { st.result = { score: r.score, correct: r.correct_count, total: r.total, points_awarded: r.points_awarded, profile_points: r.profile_points }; view = 'result'; renderNav(); drawResult(); }
      else { st.current = r; st.answering = false; st.answerIndex = null; st.correctIndex = null; st.feedback = null; drawPlay(); }
    } catch (e) { st.answering = false; T.toast(e.message, 'error', 4200); drawPlay(); }
  }
  function drawResult() {
    const r = st.result, pct = Math.round((r.correct / Math.max(1, r.total)) * 100);
    app.innerHTML = `${top("O'yin yakunlandi")}<div class="card fade-in"><div class="gm-result"><div class="ring" style="--p:${pct}%"><b>${pct}%</b></div><h2>${pct >= 80 ? '🎉 Ajoyib natija!' : pct >= 50 ? '👏 Yaxshi harakat!' : '💪 Yana urinib ko\'ring!'}</h2><p>${r.total} savoldan ${r.correct} tasiga to'g'ri javob berdingiz. Ball: <b style="color:#bef264">+${r.points_awarded}</b></p><div class="split"><button class="btn btn-ghost" id="resHome">${icon('home', 17)} Bosh sahifa</button><button class="btn btn-primary" id="resAgain">${icon('refresh', 17)} Yana o'ynash</button></div></div></div>`;
    hookTop();
    $$('resHome').onclick = async () => { view = 'home'; renderNav(); await drawHome(); };
    $$('resAgain').onclick = async () => { view = 'home'; renderNav(); await drawHome(); const el = app.querySelector(`[data-game="${st.game.id}"]`); if (el) el.click(); };
  }

  async function drawLeaderboard() {
    T.skeleton(app, 3); const r = await api('/leaderboard'); st.leaderboard = r.leaderboard;
    app.innerHTML = `${top("Eng ko'p ball to'plagan o'yinchilar")}<div class="stack fade-in"><div class="card glow"><div class="card-title">${icon('crown', 18)} Reyting — Top 50</div><div class="small muted">Ballarni o'yinlarda va kunlik bonusdan to'plang.</div></div>${r.leaderboard.map(x => `<div class="gm-rank ${x.is_me ? 'me' : ''}"><div class="pos ${x.rank <= 3 ? 'top' : ''}">${x.rank}</div><div class="grow"><div class="semibold">${esc(x.name)} ${x.is_me ? '<span class="badge info">Siz</span>' : ''}</div><div class="tiny muted">${x.username ? '@' + esc(x.username) + ' · ' : ''}${x.games_played} o'yin</div></div><b style="color:#bef264">${fmt(x.points)} ball</b></div>`).join('') || T.empty('crown', "Reyting hozircha bo'sh", "Birinchi bo'lib o'yin o'ynang va ro'yxatga kiring!")}</div>`;
    hookTop();
  }
  async function drawProfile() { app.innerHTML = top('Profil'); hookTop(); await ChildWidgets.renderProfile($$('bodyBox') || app, cfg, { initialView: st.profileInit, openAdmin: async () => { view = 'admin'; renderNav(); draw(); } }); }
  // renderProfile replaces container content, so profile needs its own wrapper that keeps top bar:
  async function drawProfile() { app.innerHTML = `${top('Profil')}<div id="profileBox"></div>`; hookTop(); await ChildWidgets.renderProfile($$('profileBox'), cfg, { initialView: st.profileInit, openAdmin: async () => { view = 'admin'; renderNav(); draw(); } }); }

  // ----------------------------- ADMIN -----------------------------
  function questionsToText(qs) { return (qs || []).map(q => [q.q, ...(q.options || []), q.answer].join(' | ')).join('\n'); }
  function textToQuestions(text) {
    const out = [];
    (text || '').split('\n').map(l => l.trim()).filter(Boolean).forEach((line, idx) => {
      const parts = line.split('|').map(p => p.trim()); if (parts.length < 4) throw new Error(`${idx + 1}-qatorda kamida 4 qism kerak: savol | A | B | to'g'ri indeks`);
      const answer = Number(parts[parts.length - 1]); const opts = parts.slice(1, -1);
      if (opts.length < 2 || opts.length > 4 || !Number.isInteger(answer) || answer < 0 || answer >= opts.length) throw new Error(`${idx + 1}-qator: 2-4 variant va to'g'ri indeks (0 dan boshlab) kiriting`);
      out.push({ q: parts[0], options: opts, answer });
    });
    if (!out.length) throw new Error('Kamida bitta savol kiriting');
    return out;
  }
  function gameForm(g) {
    const isNew = !g; g = g || { title: '', emoji: '🧠', description: '', time_per_question: 20, points_per_correct: 10, active: true, questions: [] };
    T.modal({ title: isNew ? "Yangi o'yin qo'shish" : "O'yinni tahrirlash", wide: true, body: `<div class="split"><div class="field"><label>Nomi *</label><input class="input" id="gTitle" maxlength="120" value="${esc(g.title)}"></div><div class="field" style="max-width:96px"><label>Emoji</label><input class="input" id="gEmoji" maxlength="8" value="${esc(g.emoji)}"></div></div><div class="field"><label>Tavsif</label><textarea class="textarea" id="gDesc" maxlength="1000">${esc(g.description)}</textarea></div><div class="split"><div class="field"><label>Savol vaqti (soniya)</label><input class="input" id="gTime" type="number" min="5" max="120" value="${g.time_per_question}"></div><div class="field"><label>To'g'ri javob balli</label><input class="input" id="gPoints" type="number" min="1" max="100" value="${g.points_per_correct}"></div></div><div class="field"><label>Savollar (har bir qatorda bittasi)</label><textarea class="textarea" id="gQuestions" style="min-height:150px;font-size:12.5px" spellcheck="false" placeholder="5 + 5 qancha? | 8 | 10 | 12 | 1">${esc(questionsToText(g.questions))}</textarea><div class="gm-qedit-hint">Format: <b>Savol | Variant A | Variant B | ... | to'g'ri javob indeksi</b>. Variantlar 2-4 ta, indeks 0 dan boshlanadi (birinchi variant = 0). Har bir savol yangi qatorda.</div></div><label class="row small" style="gap:8px"><input type="checkbox" id="gActive" ${g.active ? 'checked' : ''}> O'yin faol (foydalanuvchilarga ko'rinadi)</label>`, actions: [{ text: 'Bekor', className: 'btn-ghost' }, { text: 'Saqlash', className: 'btn-primary', onClick: async () => {
      try {
        const body = { title: document.querySelector('#gTitle').value.trim(), emoji: document.querySelector('#gEmoji').value.trim() || '🎮', description: document.querySelector('#gDesc').value.trim(), time_per_question: Number(document.querySelector('#gTime').value), points_per_correct: Number(document.querySelector('#gPoints').value), active: document.querySelector('#gActive').checked, questions: textToQuestions(document.querySelector('#gQuestions').value) };
        if (!body.title) throw new Error('Nomi kiriting');
        if (isNew) await api('/admin/games', { method: 'POST', body }); else await api('/admin/games/' + g.id, { method: 'PUT', body });
        T.toast(isNew ? "O'yin qo'shildi" : "O'yin yangilandi", 'success'); await drawAdmin();
      } catch (e) { T.toast(e.message, 'error', 4500); throw e; }
    } }] });
  }
  async function drawAdmin() {
    if (!cfg.is_manager) { T.errorBlock(app, { message: "Bu bo'lim faqat bot egasi uchun." }, draw); return; }
    app.innerHTML = `${top('Admin panel')}<div class="tabs"><button class="tab ${st.adminTab === 'content' ? 'active' : ''}" data-atab="content">Kontent va sozlamalar</button><button class="tab ${st.adminTab === 'manage' ? 'active' : ''}" data-atab="manage">Kanallar, promokod, referal</button></div><div id="adminBody"></div>`;
    hookTop(); app.querySelectorAll('[data-atab]').forEach(b => b.onclick = () => { st.adminTab = b.dataset.atab; drawAdmin(); });
    const box = $$('adminBody');
    if (st.adminTab === 'manage') { await ChildWidgets.renderAdmin(box, cfg); return; }
    T.loading(box, 'Yuklanmoqda...');
    const r = await api('/admin/games'); st.gamesAdmin = r.games; st.settings = r.settings;
    box.innerHTML = `<div class="stack sm fade-in"><button class="btn btn-primary btn-block" id="addGame">${icon('plus', 18)} Yangi o'yin qo'shish</button>
      ${r.games.map(g => `<div class="ad-row"><div class="main"><div class="grow"><div class="t">${g.emoji} ${esc(g.title)} ${g.active ? '' : '<span class="badge stopped">O\'chirilgan</span>'}</div><div class="s">${esc(g.description || '')} · ${g.questions_count} savol · ${g.time_per_question}s · +${g.points_per_correct} ball</div></div></div><div class="ad-actions"><button class="btn btn-ghost btn-sm" data-gedit="${g.id}">${icon('edit', 15)} Tahrir</button><button class="btn btn-danger btn-sm" data-gdel="${g.id}">${icon('trash', 15)} O'chirish</button></div></div>`).join('') || '<div class="ad-empty">O\'yinlar yo\'q. Yangi o\'yin qo\'shing.</div>'}
      <div class="card" style="margin-top:6px"><div class="card-title">${icon('settings', 18)} O'yin sozlamalari</div><div class="split"><div class="field"><label>Kunlik bonus (ball)</label><input class="input" id="setBonus" type="number" min="0" max="10000" value="${st.settings.daily_bonus}"></div><div class="field"><label>O'yindagi savollar soni</label><input class="input" id="setQ" type="number" min="1" max="20" value="${st.settings.questions_per_game}"></div></div><button class="btn btn-primary btn-block" id="saveGameSettings">${icon('check', 17)} Saqlash</button></div></div>`;
    const add = $$('addGame'); if (add) add.onclick = () => gameForm(null);
    app.querySelectorAll('[data-gedit]').forEach(el => el.onclick = () => gameForm(st.gamesAdmin.find(g => g.id == el.dataset.gedit)));
    app.querySelectorAll('[data-gdel]').forEach(el => el.onclick = () => T.confirm("O'yinni o'chirish", "O'yin va uning savollari o'chiriladi. O'yinchilarning ballari saqlanadi.", async () => { await api('/admin/games/' + el.dataset.gdel, { method: 'DELETE' }); T.toast("O'yin o'chirildi", 'success'); await drawAdmin(); }, "O'chirish", true));
    const save = $$('saveGameSettings'); if (save) save.onclick = async () => { T.asyncButton(save, async () => { await api('/admin/settings', { method: 'PUT', body: { daily_bonus: Number($$('setBonus').value), questions_per_game: Number($$('setQ').value) } }); T.toast('Sozlamalar saqlandi', 'success'); await drawAdmin(); }); };
  }

  (async function init() { try { await loadCfg(); if (view === 'profile') st.profileInit = T.page === 'referral' ? 'referral' : 'main'; if (view === 'admin' && !cfg.is_manager) view = 'home'; renderNav(); await draw(); } catch (e) { T.errorBlock(app, e, () => location.reload()); } })();
})();
