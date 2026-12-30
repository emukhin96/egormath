/* Телефон участника. Состояния: docs/system/game/states.md, S73–S110 и S131.
   Экран целиком следует из состояния сервера; здесь живут только имя, набранный
   ответ и отправка, которая ещё не дошла. */
(function () {
  'use strict';
  const T = window.QuizText, D = window.QuizDraw, V = window.QuizView, Net = window.QuizNet, clock = window.QuizClock;
  const tx = T.render, esc = T.esc, box = document.getElementById('view');
  const config = JSON.parse(document.getElementById('config').textContent);
  // Работает последняя открытая вкладка: сервер различает их по этому номеру
  const tab = [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, '0')).join('');
  const NEED_NUMBER = 'Введите число, например 12,5 или 1/2';
  const Mask = window.QuizMask;
  // На телефоне число набирают на своей клавиатуре, системная не открывается
  const touch = matchMedia('(pointer: coarse)');
  const JOIN_ERRORS = {empty_name: 'Введите имя', long_name: 'Имя длиннее 20 знаков'};

  const L = {state: null, offline: false, name: '', joining: false, error: '', round: 0, draft: null, sending: null, retrying: false, sent: null, late: 0, leaving: 0};
  let net = null, beating = 0;

  /* --- Экраны: [классы, разметка] --- */

  const msg = (title, text = '') => `<div class="mida"><p class="big">${title}</p>${text ? `<p>${text}</p>` : ''}</div>`;
  const REFUSALS = {
    closed: ['Вход закрыт', 'Попросите ведущего открыть вход'], full: ['Все места заняты', 'Попросите ведущего освободить место'],
    finished: ['Игра закончилась'], cancelled: ['Игра отменена'],
  };

  function view() {
    const s = L.state;
    if (!s) return ['', L.offline ? msg('Нет связи', 'Проверьте интернет') : ''];
    if (s.status === 'removed') return ['', msg('Вас удалили из игры')];
    if (s.status === 'replaced') return ['', msg('Игра открыта в другой вкладке', 'Чтобы вернуться сюда, обновите страницу')];
    if (s.status === 'join') return s.refusal ? ['', msg(...REFUSALS[s.refusal])] : ['', joinForm(s)];
    if (s.phase === 'cancelled') return ['', msg('Игра отменена')];
    if (s.phase === 'finished') return ['', summary(s)];
    if (s.phase === 'question' && locked(s)) return ['', head(s) + msg('Вы ушли со страницы', 'Попросите ведущего разблокировать вопрос')];
    // Время вышло, но сервер ещё ждёт ответы, которые нажали вовремя
    if (s.phase === 'question' && value() == null && !L.sending && clock.now() >= s.closes_at) return ['', msg('Время вышло') + place(s)];
    if (s.phase === 'question' && !V.waiting(s) && value() == null) return question(s);
    if (L.offline) return ['', msg('Нет связи', 'Проверьте интернет. Очки сохранены.')];
    if (s.phase === 'lobby') return ['ap', `<div class="mida c"><p class="xl">${esc(s.me.name)}</p><p>Ждём начала</p>${config.lock ? '<p>Во время вопроса не уходите со страницы</p>' : ''}</div><p class="c">Вошли ${s.joined}</p>`];
    if (V.waiting(s)) return ['ap', `<p class="big mida c">${s.round_no} из ${s.rounds}</p>`];
    if (s.phase === 'question') return ['lv', head(s) + mine(s.question, value(), '<p class="big">Ответ принят</p>')];
    if (s.host_offline) return ['ap', msg('Ждём ведущего', 'Связь с ведущим пропала') + place(s)];
    return s.phase === 'table' ? ['', table(s)] : review(s);
  }

  // leaving — телефон уже закрыл вопрос, но сервер об этом ещё не ответил
  const locked = s => s.locked || L.leaving === s.round_no;

  function joinForm(s) {
    return `<p class="mid">${esc(s.title)}</p><form class="mida" id="join"><label>Ваше имя<input id="name" class="in ${L.error ? 'e' : ''}" maxlength="20" autocomplete="off" enterkeyhint="go" value="${esc(L.name)}"></label>
      ${L.error ? `<p class="err" role="alert">${esc(L.error)}</p>` : ''}</form><button class="btn" form="join" ${L.joining ? 'disabled' : ''}>Войти</button>`;
  }

  const head = s => `<div class="row"><span>${s.round_no} из ${s.rounds}</span><span class="num" data-left></span></div>`;
  const place = s => `<p class="mid">${s.me.place}-е место</p>`;
  // Ответ по маске телефон отправляет полями, а показать может только разметку с сервера
  const value = () => typeof L.state.value === 'string' && V.masked(L.state.question) || L.sent?.round !== L.state.round_no ? L.state.value : L.sent.value;

  function mine(q, v, title) {
    const shown = q.kind === 'est' ? '' : V.masked(q) ? V.given(q, v) : q.options && q.kind !== 'err' ? (q.kind === 'tf' ? q.options[v] : D.LETTERS[v]) : V.given(q, v);
    return `<div class="mida">${title}${shown ? `<div class="mid">${shown}</div>` : ''}</div>`;
  }

  function question(s) {
    const q = s.question, cls = 'lv' + (q.image ? ' im wh' : '');
    const top = head(s) + `<p class="q">${tx(q.text)}</p>` + (q.image ? `<div class="pic">${D.picture(q.image)}</div>` : '')
      + (q.kind === 'poll' ? '<p>Без очков</p>' : '');
    // Поля маски не перерисовываем: в них набранный ответ. Остальное меняет paintMask
    if (V.masked(q)) return [cls, top + (q.hints ? '<div id="hints"></div>' : '') + `<form class="mida mask" id="mask">${q.fields}</form><p class="err" role="alert"></p><p class="note" role="status"></p><button class="btn" form="mask">Ответить</button>`];
    const lost = L.retrying ? 'Нет связи. Отправляем ещё раз…' : L.offline ? 'Нет связи. Проверьте интернет.' : '';
    const note = lost && `<p class="note" role="status">${lost}</p>`;
    if (L.sending) return [cls, top + (q.hints ? D.hints(q) : '') + mine(q, L.sending.value, note || '<p role="status">Отправляем…</p>')];
    if (q.options) return [cls, top + note + D.options(q, 'button')];
    const error = L.error ? `<p class="err" role="alert">${L.error}</p>` : '';
    if (q.kind === 'est') return [cls, top + note + scale(q) + error + `<button class="btn" data-do="mark" ${L.draft == null ? 'disabled' : ''}>Ответить</button>`];
    return [cls, top + (q.hints ? D.hints(q) : '') + note + `<form class="mida" id="number">
      <input id="answer" class="in ${error ? 'e' : ''}" inputmode="${touch.matches ? 'none' : 'decimal'}" maxlength="60" enterkeyhint="send" placeholder="Число" aria-label="Ответ" autocomplete="off" value="${esc(L.draft ?? '')}">
      ${error}${q.kind === 'near' ? '<p>Чем ближе, тем больше очков. Скорость не важна.</p>' : ''}</form>${touch.matches ? D.pad(q, 'button') : ''}<button class="btn" form="number">Ответить</button>`];
  }

  function paintMask() {
    const form = box.querySelector('#mask'), say = (selector, text) => {
      const p = box.querySelector(selector);
      p.hidden = !text;
      if (p.textContent !== text) p.textContent = text;
    };
    if (!form) return;
    const open = box.querySelector('#hints'), hints = open && D.hints(L.state.question);
    if (open && open.shown !== hints) { open.innerHTML = open.shown = hints; }
    form.inert = box.querySelector('[form=mask]').disabled = !!L.sending;
    say('.err', L.error);
    say('.note', L.retrying ? 'Нет связи. Отправляем ещё раз…' : L.sending ? 'Отправляем…' : L.offline ? 'Нет связи. Проверьте интернет.' : '');
  }

  /* Отметка на шкале: число под ней телефон не называет */
  const share = q => L.draft == null ? 0 : Math.round((L.draft - q.from) / (q.to - q.from) * 100);
  const scale = q => `<div class="mida"><div class="drag ${q.view === 'line' ? 'sl' : ''}" id="mark" tabindex="0" role="slider" aria-label="Отметка" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${share(q)}">${
    (q.view === 'glass' ? D.glass : D.ruler)(q, L.draft, {knob: true})}</div></div>`;

  function review(s) {
    const q = s.question, a = s.answer, r = s.result;
    if (!r) return ['', msg('Время вышло', L.late === s.round_no ? 'Ответ опоздал' : '') + place(s)];
    if (q.kind === 'poll') return ['ap', msg('Ответ принят') + place(s)];
    if (q.kind === 'est') {
      const draw = q.view === 'glass' ? D.glass : D.ruler;
      return ['ap', `<p class="num">+${r.points}</p><div class="mida c">${draw(q, T.number(s.value), {exact: a.answer})}</div>` + place(s)];
    }
    if (q.kind === 'near') return ['ap', `<div class="mida"><p class="num">+${r.points}</p><p>Верный ответ</p><p class="big">${V.right(q, a)}</p></div>` + place(s)];
    if (r.correct) {
      return ['ap', `<div class="mida"><p class="big">Верно</p><p class="num">+${r.points}</p>
        ${r.bonus ? `<p>${r.base} и ещё ${r.bonus} за ${s.me.streak} верных подряд</p>` : ''}
        <p>${r.only ? 'Верный ответ только у вас' : r.speed_place + '-е место по скорости'}</p></div>` + place(s)];
    }
    return ['', `<div class="mida"><p class="big">Неверно</p><p>${V.rightLabel(q)}</p><div class="num fits ${V.masked(q) ? 'long' : ''}">${V.right(q, a)}</div><p>${tx(a.explanation)}</p></div>` + place(s)];
  }

  const table = s => `<div class="mida"><p class="big">${s.me.place}-е место</p><p class="num">${T.format(s.me.score)}</p>
    ${s.me.ahead ? `<p>Впереди ${esc(s.me.ahead.name)}, ${V.points(s.me.ahead.score)}</p>` : ''}</div>`;

  function summary(s) {
    const {right, total, voided, mistakes} = s.summary;
    return `<p class="big">${s.me.place}-е место</p><p class="num">${T.format(s.me.score)}</p>
      ${voided ? `<p>Игра завершена досрочно. Вопрос ${voided} не засчитан.</p>` : ''}${total ? `<p>Верно ${right} из ${total}</p>` : ''}
      ${mistakes.length ? `<p class="mid gap">Ошибки</p>${mistakes.map(m => `<div class="para"><b>${tx(m.question.text)}</b><br>${m.question.kind === 'ctr' ? 'Подходит' : 'Ответ'}: ${
        ['err', 'tf'].includes(m.question.kind) ? V.given(m.question, m.answer.answer) : V.right(m.question, m.answer)}${V.masked(m.question) ? '<br>' : '. '}${m.value == null ? 'Вы не ответили' : 'Вы: ' + V.given(m.question, m.value)}</div>`).join('')}` : ''}`;
  }

  function draw() {
    const fresh = V.put(box, ...view()), mask = box.querySelector('#mask');
    noteStart();
    if (fresh && mask) Mask.start(mask);
    else if (fresh) Mask.hide();
    paintMask();
    if (L.state) V.tick(box, L.state);
  }

  /* Время ответа телефон считает сам: от появления вопроса с картинкой до нажатия.
     Медленная связь его не увеличивает. После обновления страницы отсчёт прежний */
  const START = 'quiz-start-' + config.code;
  let start = {}, preload = null;
  function noteStart() {
    const s = L.state, id = s?.phase === 'question' && s.status === 'in' && !V.waiting(s) ? s.opens_at : 0;
    if (!id || start.id === id) return;
    const picture = box.querySelector('.pic img');
    if (!box.querySelector('.q') || (picture && !picture.complete)) return;
    try { const kept = JSON.parse(localStorage.getItem(START)); if (kept?.id === id) { start = kept; return; } } catch { /* начнём отсчёт сейчас */ }
    start = {id, at: Date.now()};
    try { localStorage.setItem(START, JSON.stringify(start)); } catch { /* отсчёт живёт до обновления страницы */ }
  }
  function spent(s) {
    // Подсказки открывает сервер, поэтому цена ответа с ними идёт от общего начала
    if (s.question.kind === 'hint') return Math.max(0, Math.round(clock.now() - s.opens_at));
    return start.id === s.opens_at ? Math.max(0, Date.now() - start.at) : null;
  }

  /* На экране уже то, что нужно: перерисовка оборвала бы жест или набор */
  const keep = () => { box.painted = view().join('\n'); };

  /* --- Вход и связь --- */

  async function join() {
    if (L.joining) return;
    L.error = L.name.trim() ? '' : JOIN_ERRORS.empty_name;
    if (L.error) return draw();
    L.joining = true;
    draw();
    try {
      const answer = await Net.request(config.base + 'join/', {tab, name: L.name});
      if (answer.error === 'name_taken') L.error = `Имя занято. Подойдёт, например, «${L.name.trim().slice(0, 17)} К.»`;
      else L.error = JOIN_ERRORS[answer.error] || '';
      await net.refresh();
    } catch { L.error = 'Нет связи. Проверьте интернет и нажмите ещё раз.'; }
    L.joining = false;
    draw();
  }

  /* Раз в 10 секунд телефон сообщает, что он на связи; иначе его перестают ждать */
  async function beat(enter = false) {
    clearTimeout(beating);
    try {
      const answer = await Net.request(config.base + 'beat/', {tab, enter});
      if (answer.host_offline !== L.state?.host_offline || answer.status !== 'ok') net?.refresh();
    } catch {
      if (enter) {
        L.offline = true;
        draw();
        await new Promise(done => setTimeout(done, 1000));
        return beat(true);
      }
    }
    clearTimeout(beating);
    if (!gone()) beating = setTimeout(() => beat(), 10000);
  }
  const gone = () => ['removed', 'replaced'].includes(L.state?.status);

  function onState(state) {
    if (state.round_no !== L.round) Object.assign(L, {round: state.round_no, draft: null, error: '', sending: null, retrying: false, sent: null});
    if (state.status === 'in' && L.state?.status === 'join') L.error = '';
    L.state = state;
    // Картинка загружается, пока вопрос ещё скрыт
    if (state.phase === 'question' && state.question?.image) { preload = new Image(); preload.src = state.question.image.url; }
    if (gone()) { net.stop(); clearTimeout(beating); }
    draw();
  }

  /* --- Ответ --- */

  async function send(raw) {
    const s = L.state, round = s.round_no;
    if (L.sending || s.phase !== 'question' || clock.now() >= s.closes_at) return;
    const sending = L.sending = {round, value: raw}, time = spent(s);
    L.error = '';
    draw();
    let result;
    do {
      const reply = await Net.send(config.base + 'answer/', {tab, round_no: round, value: raw, spent: time}, {
        until: s.accepts_until, onRetry() { if (L.sending === sending) { L.retrying = true; draw(); } }});
      result = reply ? reply.result : 'late';
      // busy — вычислитель занят другими ответами; время ответа сервер запомнил
      if (result === 'early' || result === 'busy') await new Promise(done => setTimeout(done, result === 'early' ? 150 : 300 + Math.random() * 500));
    } while (result === 'early' || result === 'busy');
    // Пока ответ шёл, игра могла перейти к другому вопросу
    if (L.sending !== sending) return;
    L.sending = null;
    L.retrying = false;
    if (result === 'accepted') { L.sent = sending; if (V.masked(s.question)) net.refresh(); } // запись ответа по маске рисует сервер
    else if (result === 'late') L.late = round;
    else if (result === 'removed' || result === 'replaced' || result === 'locked') net.refresh();
    else L.error = numberError(s.question, result);
    draw();
  }

  /* --- Контроль --- */

  /* Вопрос открыт, и ответа ещё нет: только тогда уход и копирование важны */
  function open() {
    const s = L.state;
    return s?.status === 'in' && s.phase === 'question' && !V.waiting(s) && clock.now() < s.closes_at && !locked(s) && !L.sending && value() == null ? s.round_no : 0;
  }
  const signal = (round, kind, more = {}) => Net.send(config.base + 'signal/',
    {tab, kind, round_no: round, key: [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, '0')).join(''), ...more}, {until: L.state.closes_at});
  async function onLeave(round) {
    if (config.lock) { L.leaving = round; draw(); }
    const reply = await signal(round, 'leave');
    if (L.state.round_no === round && reply) L.state.locked = !!reply.locked;
    if (L.leaving === round && reply) L.leaving = 0;
    draw();
    net.refresh();
  }

  function numberError(q, code) {
    if (V.masked(q)) return Mask.ERRORS[code] || Mask.ERRORS.unreadable;
    if (code === 'wrong_domain') return `Введите ${q.domain === 'z' ? 'целое' : 'натуральное'} число`;
    return code === 'too_big' ? 'Введите число поменьше' : NEED_NUMBER;
  }

  function sendNumber() {
    const q = L.state.question, v = T.number(L.draft);
    const code = v == null ? 'not_number' : q.kind !== 'ctr' ? '' : !Number.isInteger(v) || (q.domain !== 'z' && v < 1) ? 'wrong_domain' : Math.abs(v) > 1e6 ? 'too_big' : '';
    if (!code) return send(L.draft);
    L.error = numberError(q, code);
    draw();
  }

  function press(key) {
    const input = box.querySelector('#answer');
    if (document.activeElement !== input) { input.focus({preventScroll: true}); input.setSelectionRange(input.value.length, input.value.length); }
    let from = input.selectionStart;
    const to = input.selectionEnd, text = key === '⌫' ? '' : key;
    if (!text && from === to) from = Math.max(0, from - 1);
    if (input.value.length - (to - from) + text.length > input.maxLength) return;
    input.setRangeText(text, from, to, 'end');
    input.dispatchEvent(new Event('input', {bubbles: true}));
  }

  /* --- Отметка: пальцем и клавишами --- */

  let held = null;
  function setMark(el, v) {
    const q = L.state.question;
    if (q?.kind !== 'est' || L.sending) return;
    const first = L.draft == null;
    L.draft = Math.min(q.to, Math.max(q.from, v));
    const part = (L.draft - q.from) / (q.to - q.from), knob = el.querySelector('.knob');
    if (q.view === 'glass') {
      const y = 6 + (1 - part) * 228;
      knob.setAttribute('cy', y);
      el.querySelector('.liq').setAttribute('d', D.liquid(130, 240, y));
    } else knob.setAttribute('cx', 10 + part * 260);
    el.setAttribute('aria-valuenow', Math.round(part * 100));
    if (first) box.querySelector('[data-do=mark]').disabled = false;
    keep();
  }
  function drag(e) {
    const q = L.state.question, b = held.querySelector('svg').getBoundingClientRect();
    const part = q.view === 'glass' ? 1 - ((e.clientY - b.top) / b.height * 260 - 16) / 228 : ((e.clientX - b.left) / b.width * 296 - 18) / 260;
    setMark(held, q.from + (q.to - q.from) * part);
  }
  box.addEventListener('pointerdown', e => {
    if (e.target.closest('.pad')) e.preventDefault(); // курсор остаётся в поле
    held = e.target.closest('.drag');
    if (held) { e.preventDefault(); held.focus({preventScroll: true}); drag(e); }
  });
  document.addEventListener('pointermove', e => { if (held?.isConnected) drag(e); });
  for (const end of ['pointerup', 'pointercancel']) document.addEventListener(end, () => { held = null; });
  box.addEventListener('keydown', e => {
    const el = e.target.closest('.drag'), step = /Up|Right/.test(e.key) ? 1 : /Down|Left/.test(e.key) ? -1 : 0;
    if (!el || !step) return;
    e.preventDefault();
    const q = L.state.question;
    setMark(el, (L.draft ?? q.from) + step * (q.to - q.from) / 100);
  });

  /* --- События --- */

  box.addEventListener('click', e => {
    const button = e.target.closest('button');
    if (button?.dataset.key) press(button.dataset.key);
    if (button?.dataset.answer) send(+button.dataset.answer);
    if (button?.dataset.do === 'mark' && L.draft != null) send(L.draft);
  });
  box.addEventListener('submit', e => { e.preventDefault(); if (e.target.id === 'join') join(); else if (e.target.id === 'mask') { Mask.hide(); send(Mask.values(e.target)); } else sendNumber(); });
  box.addEventListener('input', e => {
    if (e.target.id === 'name') L.name = e.target.value;
    if (e.target.id === 'answer') L.draft = e.target.value;
    keep();
  });
  box.addEventListener('load', noteStart, true); // картинка вопроса появилась
  addEventListener('pagehide', () => navigator.sendBeacon(config.base + 'leave/', JSON.stringify({tab})));
  addEventListener('pageshow', e => { if (e.persisted && !gone()) beat(true); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !gone()) { beat(); net?.restart(); } });
  addEventListener('resize', () => T.fit(box));
  touch.addEventListener('change', draw);

  /* Системная клавиатура (имя, слово) ложится поверх страницы: экран занимает
     только то, что осталось над ней */
  const sight = window.visualViewport, page = box.parentElement;
  function makeRoom() {
    const open = sight.scale < 1.05 && innerHeight - sight.height > 120;
    page.classList.toggle('typing', open);
    page.style.height = open ? sight.height + 'px' : '';
    page.style.transform = open && sight.offsetTop ? `translateY(${sight.offsetTop}px)` : '';
    if (open) document.activeElement?.scrollIntoView?.({block: 'nearest'});
  }
  sight?.addEventListener('resize', makeRoom);
  sight?.addEventListener('scroll', makeRoom);
  document.fonts?.addEventListener('loadingdone', () => T.fit(box));
  T.loadFonts();

  setInterval(() => { if (L.state?.phase === 'question') draw(); }, 100);
  beat(true).then(() => {
    net = Net.start({liveUrl: config.live, stateUrl: () => `${config.base}state/?tab=${tab}`, onState,
      onOffline(offline) { if (offline !== L.offline) { L.offline = offline; draw(); } }});
    window.QuizGuard.start({box, key: 'quiz-left-' + config.code, active: open, onLeave, swap: config.swap,
      onCopy(copied) { signal(L.state.round_no, 'copy', copied); }});
  });
})();
