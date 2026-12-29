/* Пульт ведущего. Команда содержит состояние, которое ведущий видел: повтор и
   нажатие с отставшего окна ничего не меняют (quiz/engine.py, command) */
(function () {
  'use strict';
  const T = window.QuizText, D = window.QuizDraw, V = window.QuizView, Net = window.QuizNet;
  const tx = T.render, esc = T.esc, $ = s => document.querySelector(s), box = $('#view');
  const config = JSON.parse($('#config').textContent);
  let state = null, busy = false, net = null, copied = false;

  /* Ответ участника и сразу верно или неверно (explanation.md, «Кто что видит») */
  function given(p, q) {
    if (!p.answered) return '';
    const v = p.value;
    const shown = q.kind === 'err' ? `<span class="chip ink">${v + 1}</span>`
      : q.options ? `<span class="chip a${q.kind === 'tf' ? (v ? 0 : 2) : v}">${q.kind === 'tf' ? q.options[v] : D.LETTERS[v]}</span>` : V.given(q, v);
    return shown + (p.correct == null ? '' : p.correct ? '<span class="ok" role="img" aria-label="верно">✓</span>' : '<span class="no" role="img" aria-label="неверно">✕</span>');
  }
  const list = (s, right) => `<ul class="pl">${s.people.map(p => `<li><span>${esc(p.name)}</span><span>${p.online ? '' : '<span class="s">нет связи</span> '}${right(p)}</span></li>`).join('')}</ul>`;
  const removal = p => `<button class="lk" data-remove="${p.id}" aria-label="Удалить: ${esc(p.name)}">Удалить</button>`;
  const button = (name, label, cls = '', off = false) => `<button class="btn ${cls}" data-command="${name}" ${off ? 'disabled' : ''}>${label}</button>`;
  const door = s => button(s.entry_open ? 'close_entry' : 'open_entry', s.entry_open ? 'Закрыть вход' : 'Открыть вход', 'o');
  const ends = '<button class="btn o" data-do="people">Участники</button><button class="btn x" data-ask="finish">Завершить игру</button>';
  const links = () => `<div class="btns links"><button class="btn o" data-do="copy">${copied ? 'Скопировано' : 'Скопировать ссылку'}</button><a class="btn o" href="${esc(config.screen)}" target="_blank" rel="noopener">Общий экран</a></div>`;
  const answer = (q, a) => (q.kind === 'one' ? D.LETTERS[a.answer] + ': ' : '') + (q.kind === 'tf' ? `«${V.right(q, a)}»` : V.right(q, a));

  function lobby(s) {
    return `<p class="mid">${esc(config.link.split('://')[1])}</p>${links()}<p class="mid gap">${s.people.length} из 30</p>${list(s, removal)}
      <div class="btns">${button('start', 'Начать', '', !s.can_start)}${door(s)}<button class="btn x" data-ask="cancel">Отменить игру</button></div>
      ${s.can_start ? '' : '<p>Нужны два участника</p>'}`;
  }
  function question(s) {
    const q = s.question;
    return `<div class="row"><span>${s.round_no} из ${s.rounds}</span><span class="mid" data-left></span></div><p>${tx(q.text)}</p>
      ${q.kind === 'poll' ? '' : `<p>${V.rightLabel(q)} <b>${answer(q, s.answer)}</b></p>`}${list(s, p => given(p, q))}
      <div class="btns">${button('close', 'Закрыть приём')}${ends}</div>`;
  }
  function review(s) {
    const q = s.question, right = s.people.filter(p => p.correct).length;
    const title = V.exact(q) ? `Верно ${right} из ${s.people.length}` : q.kind === 'poll' ? 'Опрос' : `${V.rightLabel(q)} ${answer(q, s.answer)}`;
    return `<p class="mid">${title}</p>${list(s, p => p.answered ? given(p, q) + (V.exact(q) || q.kind === 'poll' ? '' : ` <b>+${p.points}</b>`) : '–')}
      <div class="btns">${button('next', 'Дальше')}${ends}</div>`;
  }
  const table = s => `<p class="mid">Следующий вопрос</p><p>${tx(s.next.text)}</p>
    <p class="s">${s.next.label}, ${s.next.seconds} с${s.next.double ? ', очки вдвое' : ''}</p><div class="btns">${button('next', 'Дальше')}${ends}</div>`;
  const again = () => config.set ? '<div class="btns"><button class="btn" data-do="again">Запустить ещё раз</button></div>' : '';
  const results = s => `<p class="mid">Итоги</p>${s.shares.length ? `<p>Доля верных ответов</p><ul class="pl one">${s.shares.map(r =>
    `<li><span>${tx(r.text)}</span><span>${r.share}%</span></li>`).join('')}</ul>` : ''}${again()}`;

  const VIEWS = {lobby, question, review, table, finished: results, cancelled: () => `<p class="mid">Игра отменена</p>${again()}`};

  function draw() {
    if (!state) return;
    V.put(box, '', VIEWS[state.phase](state));
    if (V.waiting(state)) box.querySelector('[data-left]').textContent = state.question.seconds;
    V.tick(box, state);
    if ($('#people').open) paintPeople();
  }
  function paintPeople() {
    if (['finished', 'cancelled'].includes(state.phase)) return $('#people').close();
    V.put($('#people > div'), '', `<p class="mid">${state.people.length} из 30</p>${list(state, removal)}<div class="btns">${door(state)}${links()}</div>`);
  }

  async function command(name, more = {}) {
    if (busy) return;
    busy = true;
    try {
      const next = await Net.request(config.base + 'command/', {name, phase: state.phase, round_no: state.round_no, ...more});
      if (next.phase) { state = next; draw(); }
      net.refresh();
    } catch { offline(true); }
    busy = false;
  }
  const offline = is => { $('#offline').hidden = !is; };

  /* Действие, которое не вернуть, подтверждают */
  const ASK = {
    finish: () => ['Завершить игру?', state.phase === 'question' ? `Вопрос ${state.round_no} не будет засчитан` : 'Вернуться в игру будет нельзя', 'Завершить'],
    cancel: () => ['Отменить игру?', 'Ссылка перестанет работать', 'Отменить игру'],
  };
  let yes = null;
  function ask([title, text, label], action) {
    const dialog = $('#ask');
    dialog.querySelector('h2').textContent = title;
    dialog.querySelector('p').textContent = text;
    dialog.querySelector('[data-do=yes]').textContent = label;
    yes = action;
    dialog.showModal();
  }

  const DO = {
    yes() { $('#ask').close(); yes?.(); yes = null; },
    no() { $('#ask').close(); },
    people() { paintPeople(); $('#people').showModal(); },
    shut() { $('#people').close(); },
    async copy() {
      try { await navigator.clipboard.writeText(config.link); copied = true; draw(); setTimeout(() => { copied = false; draw(); }, 2000); } catch { prompt('Ссылка на игру', config.link); }
    },
    again() { const form = $('#post'); form.action = config.set; form.submit(); },
  };
  document.addEventListener('click', e => {
    const hit = e.target.closest('button');
    if (!hit || hit.disabled || !state) return;
    const {command: name, ask: question, remove, do: action} = hit.dataset;
    if (name) command(name);
    else if (question) { const seen = {phase: state.phase, round_no: state.round_no}; ask(ASK[question](), () => command(question, seen)); }
    else if (remove) {
      const p = state.people.find(x => x.id === +remove), go = () => command('remove', {participant: +remove});
      if (state.phase === 'lobby') go(); else ask([`Удалить: ${p.name}?`, 'Ответы и очки исчезнут', 'Удалить'], go);
    } else if (action) DO[action]();
  });
  setInterval(() => { if (state?.phase === 'question') draw(); }, 100);
  net = Net.start({liveUrl: config.live, stateUrl: () => config.base + 'state/', everyMs: 9000,
    onState(next) { state = next; draw(); }, onOffline: offline});
})();
