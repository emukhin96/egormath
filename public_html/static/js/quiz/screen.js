/* Общий экран: сбор, вопрос, разбор, таблица, пьедестал. Состояние — payload.screen */
(function () {
  'use strict';
  const T = window.QuizText, D = window.QuizDraw, V = window.QuizView;
  const tx = T.render, esc = T.esc, box = document.getElementById('view');
  const config = JSON.parse(document.getElementById('config').textContent);
  const invite = document.getElementById('invite').innerHTML;
  let state = null;

  const some = (names, max) => names.slice(0, max).map(esc).join(', ') + (names.length > max ? ` и ещё ${names.length - max}` : '');
  const top = (title, text) => `<p class="mid">${title}</p><p>${tx(text)}</p>`;

  function lobby(s) {
    return ['ap', invite.replace('<p id="door"></p>', s.entry_open ? '' : '<p>Вход закрыт</p>')
      + `<div class="names mt">${s.names.map(name => `<span>${esc(name)}</span>`).join('')}</div>`];
  }

  const REVIEW = {
    err: (q, a, r) => top(`Ошибка в строке ${a.answer + 1}`, a.explanation)
      + `<div class="lns rv">${q.options.map((o, i) => `<div class="${i === a.answer ? 'bad' : ''}"><b>${i + 1}</b><span class="o">${tx(o)}</span><span>${r.counts[i] || ''}</span></div>`).join('')}</div>`,
    ctr: (q, a, r) => top(r.found.length ? 'Опровергли' : `Подходит, например, ${V.right(q, a)}`, a.explanation)
      + `<div class="ct mida">${r.found.map(f => `<b>${T.format(f.value)}</b><span>${some(f.names, 6)}</span>`).join('')}</div>`,
    hint: (q, a, r) => `<div class="${V.masked(q) ? 'big blank' : 'num'}">${V.right(q, a)}</div><p>${tx(a.explanation)}</p>`
      + `<div class="ct h mida">${a.hints.map((h, i) => `<b>${r.hints[i].price}</b><span>${tx(h)}</span><i>${some(r.hints[i].names, 3)}</i>`).join('')}</div>`,
    num: (q, a, r) => `<div class="mida"><p class="num">${V.right(q, a)}</p><p>${tx(a.explanation)}</p></div><p class="mid">Верно ${r.right} из ${r.total}</p>`,
    mask: (q, a, r) => `<div class="mida"><div class="big blank">${a.answer}</div><p>${tx(a.explanation)}</p></div><p class="mid">Верно ${r.right} из ${r.total}</p>`,
    near: (q, a, r) => top(V.right(q, a), a.explanation)
      + `<div class="lead mida">${r.best.map((p, i) => `<b>${i + 1}</b><span>${esc(p.name)}</span><span>${T.format(p.value, 6)}</span><span>+${p.points}</span>`).join('')}</div>`,
    est: (q, a, r) => top(r.best.length ? `Точнее всех ${esc(r.best[0].name)}` : 'Ответов нет', a.explanation) + (q.view === 'glass'
      ? `<div class="gs">${r.best.map(p => `<div>${D.glass(q, p.value, {w: 60, h: 190, exact: a.answer, fit: true})}<b>${esc(p.name)}</b><span>+${p.points}</span></div>`).join('')}</div>`
      : `<div class="mida">${D.ruler(q, null, {all: r.all, exact: a.answer})}</div><div class="names">${r.best.slice(0, 3).map(p => `<span>${esc(p.name)} +${p.points}</span>`).join('')}</div>`),
    choice(q, a, r) {
      const most = Math.max(1, ...r.counts), tf = q.kind === 'tf';
      const title = a.answer == null ? tx(q.text) : (tf ? '' : D.LETTERS[a.answer] + ': ') + V.right(q, a);
      const bars = q.options.map((o, i) => `<div class="bar ${a.answer != null && i !== a.answer ? 'dim' : ''}"><b>${tf ? o : D.LETTERS[i]}</b><i class="a${tf ? (i ? 0 : 2) : i}" style="width:${r.counts[i] / most * 100}%"></i><span>${r.counts[i]}</span></div>`).join('');
      return top(title, a.explanation) + (q.image ? `<div class="pb h"><div class="pic">${D.picture(q.image)}</div><div class="bars ${q.options.length > 4 ? 'many' : ''}">${bars}</div></div>` : `<div class="mt bars ${q.options.length > 4 ? 'many' : ''}">${bars}</div>`);
    },
  };

  const table = s => `<p class="mid">${s.round_no} из ${s.rounds}</p><div class="lead mida">${s.table.map(p =>
    `<b>${p.place}</b><span>${esc(p.name)}</span><span>${p.up ? `<span class="up">↑ ${p.up}</span>` : ''}</span><span>${T.format(p.score)}</span>`).join('')}</div>`;

  function podium(s) {
    const step = (p, height, color) => p ? `<div class="a${color}" style="height:${height}cqw"><b>${p.place}</b>${esc(p.name)}<br>${T.format(p.score)}</div>` : '<span></span>';
    const [first, second, third] = s.podium;
    return `<p class="mid c">${esc(s.title)}</p><div class="pod">${step(second, 25, 1)}${step(first, 34, 0)}${step(third, 20, 2)}</div>`;
  }

  function view(s) {
    if (s.phase === 'lobby') return lobby(s);
    if (s.phase === 'cancelled') return ['ap', '<p class="big mida c">Игра отменена</p>'];
    if (V.waiting(s)) return ['ap', `<p class="big mida c">${s.round_no} из ${s.rounds}</p>`];
    if (s.phase === 'question') return D.screen(s.question, V.at(s));
    if (s.phase === 'review') return [s.question.image ? 'wh' : 'ap', (V.masked(s.question) && s.question.kind !== 'hint' ? REVIEW.mask : REVIEW[s.question.kind] || REVIEW.choice)(s.question, s.answer, s.review)];
    if (s.phase === 'table') return ['ap', table(s)];
    return ['ap', podium(s)];
  }

  function draw() {
    if (!state) return;
    V.put(box, ...view(state));
    V.tick(box, state);
  }
  setInterval(() => { if (state?.phase === 'question') draw(); }, 100);
  addEventListener('resize', () => T.fit(box));
  document.fonts?.addEventListener('loadingdone', () => T.fit(box));
  T.loadFonts();
  // Нажатие разворачивает экран на весь проектор
  document.addEventListener('dblclick', () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.());
  window.QuizNet.start({liveUrl: config.live, stateUrl: () => config.state, onState(next) { state = next; draw(); }});
})();
