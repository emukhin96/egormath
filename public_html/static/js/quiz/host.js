/* Пульт ведущего. Команда содержит состояние, которое ведущий видел: повтор и
   нажатие с отставшего окна ничего не меняют (quiz/engine.py, command) */
(function () {
  'use strict';
  const T = window.QuizText, D = window.QuizDraw, V = window.QuizView, Net = window.QuizNet;
  const tx = T.render, esc = T.esc, $ = s => document.querySelector(s), box = $('#view');
  const config = JSON.parse($('#config').textContent);
  let state = null, net = null, copied = false, firstOpen = false;
  // Что нарисовано: нажатие относится к тому, что ведущий видел
  let drawn = null, pressed = false, running = 0, calm = 0, queue = Promise.resolve();
  const ENDED = ['finished', 'cancelled'];

  /* Ответ участника и сразу верно или неверно (explanation.md, «Кто что видит») */
  function given(p, q) {
    if (!p.answered) return unlock(p);
    const v = p.value;
    const shown = q.kind === 'err' ? `<span class="chip ink">${v + 1}</span>`
      : q.options ? `<span class="chip a${q.kind === 'tf' ? (v ? 0 : 2) : v}">${q.kind === 'tf' ? q.options[v] : D.LETTERS[v]}</span>` : V.given(q, v);
    return shown + (p.correct == null ? '' : p.correct ? '<span class="ok" role="img" aria-label="верно">✓</span>' : '<span class="no" role="img" aria-label="неверно">✕</span>');
  }
  /* Что заметил контроль: «2 копирования, 1 уход» */
  const NAMES = {copy: ['копирование', 'копирования', 'копирований'], leave: ['уход', 'ухода', 'уходов']};
  const noticed = signals => ['copy', 'leave'].map(kind => [kind, signals.filter(x => x.kind === kind).length]).filter(([, n]) => n)
    .map(([kind, n]) => `${n} ${T.plural(n, ...NAMES[kind])}`).join(', ');
  const unlock = p => p.locked ? `<button class="lk" id="unlock-${p.id}" data-unlock="${p.id}" aria-label="Разблокировать: ${esc(p.name)}">Разблокировать</button>` : '';
  const list = (s, right) => `<ul class="pl ${s.question && V.masked(s.question) ? 'tall' : ''}">${s.people.map(p => `<li><span><button class="lk" id="person-${p.id}" data-person="${p.id}" aria-label="Изменить: ${esc(p.name)}">${esc(p.name)}</button>${p.signals.length ? ` <span class="s seen">${noticed(p.signals)}</span>` : ''}</span><span>${p.online ? '' : '<span class="s">нет связи</span> '}${right(p)}</span></li>`).join('')}</ul>`;
  const removal = p => `<button class="lk" id="remove-${p.id}" data-remove="${p.id}" aria-label="Удалить: ${esc(p.name)}">Удалить</button>`;
  const button = (name, label, cls = '', off = false) => `<button class="btn ${cls}" id="do-${name}" data-command="${name}" ${off ? 'disabled' : ''}>${label}</button>`;
  const door = s => button(s.entry_open ? 'close_entry' : 'open_entry', s.entry_open ? 'Закрыть вход' : 'Открыть вход', 'o');
  const ends = '<button class="btn o" id="do-people" data-do="people">Участники</button><button class="btn x" id="ask-finish" data-ask="finish">Завершить игру</button>';
  const links = () => `<div class="btns links"><button class="btn o" id="do-copy" data-do="copy">${copied ? 'Скопировано' : 'Скопировать ссылку'}</button><a class="btn o" href="${esc(config.screen)}" target="_blank" rel="noopener">Общий экран</a></div>`;
  const answer = (q, a) => (q.kind === 'one' ? D.LETTERS[a.answer] + ': ' : '') + (q.kind === 'tf' ? `«${V.right(q, a)}»` : V.right(q, a));

  /* Вопрос целиком, верный ответ и решение: ведущий видит их сразу, участники — на разборе */
  function task(q, a) {
    const items = q.options && q.kind !== 'tf' ? `<ul class="opts">${q.options.map((o, i) => `<li><span class="chip ${q.kind === 'err' ? 'ink' : 'a' + i}">${q.kind === 'err' ? i + 1 : D.LETTERS[i]}</span> ${tx(o)}</li>`).join('')}</ul>`
      : a.hints ? `<ol class="opts">${a.hints.map(h => `<li>${tx(h)}</li>`).join('')}</ol>` : '';
    return `<div class="task"><p>${tx(q.text)}</p>${q.image ? `<img src="${esc(q.image.url)}" alt="Картинка к вопросу">` : ''}${items}
      ${q.kind === 'poll' ? '' : `<div class="para">${V.rightLabel(q)} <b>${answer(q, a)}</b></div>`}
      ${a.explanation.trim() ? `<div class="para">Решение<div class="sol">${tx(a.explanation)}</div></div>` : ''}</div>`;
  }

  function lobby(s) {
    return `<p class="mid">${esc(config.link.split('://')[1])}</p>${links()}<p class="mid gap">${s.people.length} из 30</p>${list(s, removal)}
      <div class="btns">${button('start', 'Начать', '', !s.can_start)}${door(s)}<button class="btn x" id="ask-cancel" data-ask="cancel">Отменить игру</button></div>
      ${s.can_start ? '' : '<p>Нужны два участника</p>'}
      <details id="first" ${firstOpen ? 'open' : ''}><summary>Первый вопрос</summary>${upcoming(s)}${s.next.no < s.rounds ? `<div class="btns">${skip}</div>` : ''}</details>`;
  }
  function question(s) {
    const q = s.question;
    return `<div class="row"><span>${s.round_no} из ${s.rounds}</span><span class="mid" data-left></span></div>${task(q, s.answer)}${list(s, p => given(p, q))}
      <div class="btns">${button('close', 'Закрыть приём')}${s.people.filter(p => p.locked).length > 1 ? '<button class="btn o" id="unlock-all" data-unlock="">Разблокировать всех</button>' : ''}${skip}${ends}</div>`;
  }
  function review(s) {
    const q = s.question, right = s.people.filter(p => p.correct).length;
    const title = V.exact(q) ? `Верно ${right} из ${s.people.length}` : q.kind === 'poll' ? 'Опрос' : `Ответили ${s.people.filter(p => p.answered).length} из ${s.people.length}`;
    return `<p class="mid">${title}</p>${task(q, s.answer)}${list(s, p => p.answered ? given(p, q) + (V.exact(q) || q.kind === 'poll' ? '' : ` <b>+${p.points}</b>`) : '–')}
      ${s.next ? `<p class="mid gap">Следующий вопрос</p>${upcoming(s)}` : ''}<div class="btns">${button('next', 'Дальше')}${s.next ? skip : ''}${ends}</div>`;
  }
  /* Следующий вопрос: время и пропуск меняют до его открытия */
  const MIN = 5, MAX = 300;
  // Набранное, но ещё не принятое число; время, которое сервер ещё не подтвердил
  let typed = null, wanted = null, unconfirmed = 0, drawing = false;
  const SECONDS = [5, 10, 15, 20, 25, 30, 40, 45, 60, 90, 120, 180, 240, 300];
  const near = (now, way) => way > 0 ? SECONDS.find(n => n > now) : [...SECONDS].reverse().find(n => n < now);
  const timing = n => `<div class="timing"><button class="btn o" id="time-less" data-time="-1" aria-label="Меньше времени" ${near(n.seconds, -1) ? '' : 'disabled'}>−</button><label><input class="in" id="time" inputmode="numeric" maxlength="3" autocomplete="off" aria-label="Время на вопрос, секунд" value="${esc(typed ?? String(n.seconds))}"> с</label><button class="btn o" id="time-more" data-time="1" aria-label="Больше времени" ${near(n.seconds, 1) ? '' : 'disabled'}>+</button></div>`;
  function setTime(seconds) {
    if (!seconds || !state.next || seconds === state.next.seconds) return draw();
    // Число меняется сразу: нажимают несколько раз подряд
    wanted = {no: state.next.no, seconds};
    unconfirmed++;
    const {phase, round_no} = state;
    draw();
    queue = queue.then(async () => {
      try {
        const next = await Net.request(config.base + 'command/', {name: 'time', phase, round_no, seconds});
        if (next.phase) state = next;
      } catch { offline(true); }
      if (!--unconfirmed) wanted = null;
      draw();
    });
  }
  function takeTyped() {
    const n = Math.round(parseFloat((typed ?? '').replace(',', '.')));
    typed = null;
    setTime(Number.isNaN(n) ? 0 : Math.min(MAX, Math.max(MIN, n)));
  }
  const skip = '<button class="btn o" id="ask-skip" data-ask="skip">Пропустить вопрос</button>';
  const upcoming = s => `<p class="s">${s.next.label}${s.next.double ? ', очки вдвое' : ''}</p>${timing(s.next)}${task(s.next.question, s.next.answer)}`;
  const table = s => `<p class="mid">Следующий вопрос</p>${upcoming(s)}<div class="btns">${button('next', 'Дальше')}${skip}${ends}</div>`;
  const again = () => config.set ? '<div class="btns"><button class="btn" data-do="again">Запустить ещё раз</button></div>' : '';
  const results = s => `<p class="mid">Итоги</p>${s.shares.length ? `<p>Доля верных ответов</p><ul class="pl one">${s.shares.map(r =>
    `<li><span>${tx(r.text)}</span><span>${r.share}%</span></li>`).join('')}</ul>` : ''}${watched(s)}${again()}`;
  const watched = s => s.people.some(p => p.signals.length) ? `<p class="gap">Копирование и уход со страницы</p>${s.people.filter(p => p.signals.length).map(p =>
    `<details><summary>${esc(p.name)}: ${noticed(p.signals)}</summary>${signals(p)}</details>`).join('')}` : '';
  /* Каждый случай: какой вопрос, что скопировано и что попало в буфер */
  const signals = p => `<ul class="sig">${p.signals.map(x => `<li>Вопрос ${x.round_no}: ${x.kind === 'copy' ? 'копирование' : 'уход со страницы'}${x.text ? `<div class="sol">${tx(x.text)}</div>` : ''}${
    x.swapped ? `<div>В буфер попало</div><div class="sol">${tx(x.swapped)}</div>` : ''}</li>`).join('')}</ul>`;

  const VIEWS = {lobby, question, review, table, finished: results, cancelled: () => `<p class="mid">Игра отменена</p>${again()}`};

  /* Пока кнопка нажата, экран не перерисовываем: новая кнопка не получила бы click */
  function draw() {
    if (!state || pressed) return;
    if (drawn && (drawn.phase !== state.phase || drawn.round_no !== state.round_no || drawn.people.length > state.people.length)) {
      // Кнопки сменились под курсором: второй клик двойного нажатия не должен попасть в новую
      calm = Date.now() + 600;
      setTimeout(guard, 610);
    }
    if (drawn?.next?.no !== state.next?.no) typed = null;
    if (wanted && state.next?.no === wanted.no) state.next.seconds = wanted.seconds;
    drawn = state;
    drawing = true;
    V.put(box, '', VIEWS[state.phase](state));
    drawing = false;
    // Отвергнутый набор не меняет разметку, поэтому возвращаем число сами
    if (typed == null && $('#time')) $('#time').value = state.next.seconds;
    if (V.waiting(state)) box.querySelector('[data-left]').textContent = state.question.seconds;
    V.tick(box, state);
    if ($('#people').open) paintPeople();
    if ($('#person').open) { if (person()) paintSignals(); else $('#person').close(); }
    if ($('#ask').open) paintAsk();
    guard();
  }
  function guard() {
    const still = Date.now() < calm;
    for (const b of document.querySelectorAll('[data-command], [data-remove], [data-ask], [data-unlock]')) {
      b.toggleAttribute('data-busy', running > 0 && !b.dataset.ask);
      if (still || b.hasAttribute('data-busy')) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled');
    }
  }
  function paintPeople() {
    if (ENDED.includes(state.phase)) return $('#people').close();
    V.put($('#people > div'), '', `<p class="mid">${state.people.length} из 30</p>${list(state, removal)}<div class="btns">${door(state)}${links()}</div>`);
  }

  /* done — для подтверждённых действий: ждут своей очереди и повторяются, если
     игра успела перейти дальше, пока ведущий отвечал или шла прошлая команда */
  function command(name, more = {}, done = null) {
    running++;
    guard();
    queue = queue.then(async () => {
      try {
        for (let i = 0; i < 3 && !done?.(state); i++) {
          const seen = done ? state : drawn;
          const next = await Net.request(config.base + 'command/', {name, phase: seen.phase, round_no: seen.round_no, ...more});
          if (next.phase) state = next;
          if (!done) break;
        }
        net.refresh();
      } catch { offline(true); }
      running--;
      draw();
      guard();
    });
  }
  const offline = is => { $('#offline').hidden = !is; };

  /* Действие, которое не вернуть, подтверждают */
  const ASK = {
    skip: () => ['Пропустить вопрос?', (state.phase === 'question' ? 'Ответы на него исчезнут. ' : '') + ((state.next?.no ?? state.round_no) < state.rounds ? 'Вернуться к нему будет нельзя.' : 'Он последний, игра закончится.'), 'Пропустить'],
    finish: () => ['Завершить игру?', state.phase === 'question' ? `Вопрос ${state.round_no} не будет засчитан` : 'Вернуться в игру будет нельзя', 'Завершить'],
    cancel: () => ['Отменить игру?', 'Ссылка перестанет работать', 'Отменить игру'],
  };
  /* Пропускают именно тот вопрос, о котором спросили */
  const moved = () => { const {phase, round_no: no} = state; return s => s.phase !== phase || s.round_no !== no; };
  const DONE = {finish: s => ENDED.includes(s.phase), cancel: s => s.phase !== 'lobby'};
  let asking = null;
  function ask(words, done, action) {
    asking = {words, done, action};
    paintAsk();
    $('#ask').showModal();
  }
  /* Игра идёт и при открытом вопросе: слова следуют за ней */
  function paintAsk() {
    if (asking.done(state)) return $('#ask').close();
    const [title, text, label] = asking.words();
    $('#ask h2').textContent = title;
    $('#ask p').textContent = text;
    $('#ask [data-do=yes]').textContent = label;
  }

  /* Участник: новое имя или удаление. Поле не перерисовываем, в нём печатают */
  const REFUSED = {empty_name: 'Введите имя', long_name: 'Не длиннее 20 знаков', name_taken: 'Имя занято'};
  let chosen = null;
  const person = () => !ENDED.includes(state.phase) && state.people.find(p => p.id === chosen);
  const wrong = text => { $('#person .err').textContent = text; };
  const paintSignals = () => V.put($('#signals'), '', person().signals.length ? signals(person()) : '');
  function openPerson(id) {
    chosen = id;
    if (!person()) return;
    $('#new-name').value = person().name;
    wrong('');
    paintSignals();
    $('#person').showModal();
    $('#new-name').select();
  }
  async function rename() {
    const id = chosen;
    wrong('');
    try {
      const next = await Net.request(config.base + 'command/', {name: 'rename', participant: id, to: $('#new-name').value});
      if (next.phase) state = next;
      if (id !== chosen) return;
      if (next.refusal) return wrong(REFUSED[next.refusal]);
      $('#person').close();
      draw();
    } catch { wrong('Нет связи. Попробуйте ещё раз.'); }
  }
  function remove(id) {
    const p = state.people.find(x => x.id === id), gone = s => !s.people.some(x => x.id === id);
    const go = () => command('remove', {participant: id}, gone);
    if (!p) return;
    if (state.phase === 'lobby') go(); else ask(() => [`Удалить: ${p.name}?`, 'Ответы и очки исчезнут', 'Удалить'], gone, go);
  }

  const DO = {
    'drop-person'() { $('#person').close(); remove(chosen); },
    'shut-person'() { $('#person').close(); },
    yes() { $('#ask').close(); asking.action(); },
    no() { $('#ask').close(); },
    people() { paintPeople(); $('#people').showModal(); },
    shut() { $('#people').close(); },
    async copy() {
      try { await navigator.clipboard.writeText(config.link); copied = true; draw(); setTimeout(() => { copied = false; draw(); }, 2000); } catch { prompt('Ссылка на игру', config.link); }
    },
    again() { const form = $('#post'); form.action = config.set; form.submit(); },
  };
  document.addEventListener('click', e => {
    pressed = false;
    const hit = e.target.closest('button');
    if (!hit || hit.disabled || hit.ariaDisabled === 'true' || !state) return;
    const {command: name, ask: question, remove: gone, person: id, unlock: whom, time, do: action} = hit.dataset;
    if (name) command(name);
    else if (question) {
      const done = DONE[question] || moved();
      ask(ASK[question], done, () => command(question, {}, done));
    } else if (time) setTime(near(state.next.seconds, +time));
    else if (gone) remove(+gone);
    else if (whom != null) command('unlock', whom ? {participant: +whom} : {});
    else if (id) openPerson(+id);
    else if (action) DO[action]();
  });
  // Число принимаем, когда поле покидают: нажатие «Дальше» идёт уже после него
  box.addEventListener('input', e => { if (e.target.id === 'time') typed = e.target.value; });
  box.addEventListener('focusin', e => { if (e.target.id === 'time' && !drawing) e.target.select(); });
  box.addEventListener('focusout', e => { if (e.target.id === 'time' && !drawing && typed != null) takeTyped(); });
  box.addEventListener('keydown', e => { if (e.target.id === 'time' && e.key === 'Enter') e.target.blur(); });
  box.addEventListener('toggle', e => { if (e.target.id === 'first') firstOpen = e.target.open; }, true);
  $('#person form').addEventListener('submit', e => { e.preventDefault(); rename(); });
  document.addEventListener('pointerdown', () => { pressed = true; });
  // click приходит сразу после pointerup, на телефоне чуть позже
  for (const end of ['pointerup', 'pointercancel']) document.addEventListener(end, () => setTimeout(() => { pressed = false; draw(); }, 50));
  setInterval(() => { if (state?.phase === 'question') draw(); }, 100);
  net = Net.start({liveUrl: config.live, stateUrl: () => config.base + 'state/', everyMs: 9000,
    onState(next) { state = next; draw(); }, onOffline: offline});
})();
