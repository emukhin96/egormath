/* Редактор набора. Состояния: docs/system/game/states.md, S8–S21 и S111–S121.
   Форма рисуется заново, только когда меняется вопрос или его тип: набранный
   текст живёт в черновике, а курсор не прыгает. */
(function () {
  'use strict';
  const T = window.QuizText, D = window.QuizDraw, Draft = window.QuizDraft, esc = T.esc;
  const $ = s => document.querySelector(s);
  const state = JSON.parse($('#state').textContent);
  const NO_IMAGE = 'Подходят PNG, JPG и WebP до 10 МБ', MAX_IMAGE = 10 * 1024 * 1024;
  const SECONDS = [5, 10, 15, 20, 25, 30, 40, 45, 60, 90, 120, 180, 240, 300];

  const S = {
    drafts: state.questions.map(Draft.open), cur: 0, version: state.version, ready: state.ready,
    setErrors: state.set_errors, savedAt: state.saved_at, title: state.title,
    rev: 0, savedRev: 0, saving: null, message: '', removed: null,
  };
  S.cur = Math.max(0, S.drafts.findIndex(d => d.problems.length));
  // По этой метке сервер отличает повтор из того же окна от правки в другом
  const windowId = [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, '0')).join('');
  const cur = () => S.drafts[S.cur], dirty = () => S.rev !== S.savedRev;
  const cookie = name => document.cookie.split('; ').find(c => c.startsWith(name + '='))?.slice(name.length + 1);

  /* --- Рисование --- */

  function paintHead() {
    const broken = S.drafts.filter(d => d.problems.length).length, notes = [...S.setErrors];
    if (broken) notes.push(`Исправьте ${broken} ${T.plural(broken, 'вопрос', 'вопроса', 'вопросов')}`);
    const time = new Date(S.savedAt).toLocaleTimeString('ru', {hour: '2-digit', minute: '2-digit'});
    const fresh = S.version === 1 && !S.drafts.length;
    $('#status').textContent = S.saving ? 'Сохраняем…' : dirty() ? 'Не сохранён' : fresh ? '' : 'Сохранён ' + time;
    const main = S.ready && !dirty()
      ? `<button class="btn" data-launch="/sets/${state.id}/launch/">Запустить</button>`
      : `<button class="btn" data-do="save" ${S.saving ? 'disabled' : ''}>Сохранить</button>`;
    if ($('#main').innerHTML !== main) $('#main').innerHTML = main;
    const text = S.message ? `<p class="note">${S.message}</p>` : notes.length ? `<p class="err">${notes.map(esc).join('. ')}</p>` : '';
    if ($('#message').innerHTML !== text) $('#message').innerHTML = text;
  }

  function paintList() {
    $('#list').innerHTML = S.drafts.map((d, i) => `<li><button data-open="${i}" ${i === S.cur ? 'aria-current="true"' : ''}>
      <b>${i + 1}</b><span><span class="list-text">${d.text.trim() ? T.render(d.text) : 'Без текста'}</span>
      <span class="s">${Draft.KINDS[d.kind]}, ${d.seconds} с</span>
      ${d.problems.map(p => `<span class="err">${esc(p)}</span>`).join('')}</span></button></li>`).join('')
      + (S.removed ? '<li class="undo"><span>Вопрос удалён</span><button class="lk" data-do="undo">Вернуть</button></li>' : '');
  }

  const number = (d, label, place = '') =>
    `<label>${label}<input class="in" data-f="number" inputmode="decimal" maxlength="60" autocomplete="off" placeholder="${place}" value="${esc(d.number)}"></label>`;
  const pressed = (name, items, value) => `<div class="seg">${Object.entries(items).map(([k, label]) =>
    `<button class="btn" data-set="${name}" data-value="${k}" aria-pressed="${k === String(value)}">${label}</button>`).join('')}</div>`;
  /* Лишние строки можно не заполнять: на экраны попадают только заполненные */
  const variants = (d, field, ...more) => rows(d, field, 'Вариант', ...more) + (d[field].length < Draft.MAX_OPTIONS
    ? `<div><button class="btn o" data-do="add-option" data-list="${field}">Добавить вариант</button></div>` : '');
  function rows(d, field, label, mark, answer, letters) {
    return `<div class="rows" role="group" aria-label="${label}">${d[field].map((text, i) => {
      const name = letters ? D.LETTERS[i] ?? i + 1 : i + 1;
      return `<div class="op ${mark ? '' : 'nm'}"><b class="${letters ? 'a' + i : 'ink'}">${name}</b>
        <input class="in" data-f="${field}" data-i="${i}" data-tex maxlength="200" autocomplete="off" aria-label="${label} ${name}" ${label === 'Вариант' && i > 1 ? 'placeholder="Необязательно"' : ''} value="${esc(text)}">
        ${mark ? `<label><input type="radio" name="answer" data-pick="${answer}" value="${i}" ${d[answer] === i ? 'checked' : ''}>${mark}</label>` : ''}</div>`;
    }).join('')}</div>`;
  }

  /* Поле в маску: вид и образец верного ответа, который автор заменит своим */
  const FIELDS = {number: ['Число', '12'], word: ['Слово или буква', 'Пифагор'], choice: ['Список', '*да|нет'], expression: ['Выражение', '2a+3'], equation: ['Уравнение', 'y=x+5'], set: ['Набор чисел', '-2; 1'],
    range: ['Промежуток', '(1;+\\infty)'], pair: ['Пара чисел', '(2; 3)'], order: ['По порядку', '1|2|3']};
  const maskArea = d => `<div><label>Маска<textarea class="in low code" data-f="mask" maxlength="2000" spellcheck="false" placeholder="$x=\${{number: 2}}">${esc(d.mask)}</textarea></label>
        <div id="mask-note" role="status"></div>
        <div class="para" id="mask-right" hidden></div>
        <p class="s">Добавить поле</p><div class="kinds">${Object.entries(FIELDS).map(([k, [name]]) => `<button class="btn o" data-field="${k}">${name}</button>`).join('')}</div>
        <details class="mask-help"><summary>Все виды полей</summary>${$('#mask-help').innerHTML}</details></div>`;
  /* Верный ответ задают либо простым полем, либо маской: в двух местах он бы разошёлся */
  const orMask = (d, simple) => d.masked ? maskArea(d) + '<div><button class="btn o" data-do="drop-mask">Убрать маску</button></div>'
    : simple + '<div><button class="btn o" data-do="add-mask">Добавить маску</button></div>';
  const BODY = {
    mask: d => `<div id="by-answer"><label>Верный ответ<input class="in" data-f="answer" data-tex maxlength="300" autocomplete="off" placeholder="Например, $x=2$" value="${esc(d.answer)}"></label>
        <button class="btn o" data-do="draft-mask">Создать маску</button></div>${maskArea(d)}`,
    tf: d => `<div><p class="lab">Верный ответ</p>${pressed('truth', {0: 'Верно', 1: 'Неверно'}, d.truth)}</div>`,
    one: d => variants(d, 'options', 'верный', 'choice', true),
    poll: d => variants(d, 'options', '', '', true),
    num: d => orMask(d, number(d, 'Верный ответ', '12,5 или 1/2')),
    word: d => orMask(d, `<label>Верный ответ<input class="in" data-f="word" maxlength="200" autocomplete="off" placeholder="Пифагор" value="${esc(d.word)}"></label>
      <p class="s">Другие верные записи добавьте через |</p>`),
    list: d => orMask(d, variants(d, 'items', 'верный', 'item')),
    near: d => number(d, 'Верный ответ', '604 800'),
    err: d => rows(d, 'steps', 'Строка', 'ошибка', 'wrong'),
    hint: d => rows(d, 'hints', 'Подсказка') + orMask(d, number(d, 'Верный ответ', '36')),
    ctr: d => `${pressed('domain', {n: 'Натуральные', z: 'Целые'}, d.domain)}
      <label>Число n подходит, если<input class="in" data-f="condition" maxlength="300" autocomplete="off" value="${esc(d.condition)}"></label>
      <p class="s" id="found" role="status"></p>`,
    est: d => `${pressed('view', {line: 'Ползунок', glass: 'Стакан'}, d.view)}
      <div class="three">
        <label>Начало шкалы<input class="in" data-f="from" maxlength="60" autocomplete="off" value="${esc(d.from)}"></label>
        <label>Конец шкалы<input class="in" data-f="to" maxlength="60" autocomplete="off" value="${esc(d.to)}"></label>
        <label>Частей<input class="in" data-f="parts" type="number" min="2" max="20" value="${d.parts ?? ''}"></label>
      </div>${number(d, 'Точное значение', '3/8')}
      <label>Как показать его на разборе<input class="in" data-f="label" data-tex maxlength="200" autocomplete="off" placeholder="$\\frac{3}{8}$" value="${esc(d.label)}"></label>`,
  };

  function paintForm() {
    const d = cur();
    closeFormula();
    $('#preview').hidden = !d;
    $('#trial').textContent = '';
    if (!d) { $('#form').innerHTML = ''; return; }
    $('#form').innerHTML = `<div class="row"><h2 class="mid">${S.cur + 1} из ${S.drafts.length}</h2><div class="btns">
        <button class="lk" data-do="up" ${S.cur ? '' : 'disabled'}>Выше</button>
        <button class="lk" data-do="down" ${S.cur < S.drafts.length - 1 ? '' : 'disabled'}>Ниже</button>
        <button class="lk" data-do="remove">Удалить вопрос</button></div></div>
      <div class="kinds" role="group" aria-label="Тип вопроса">${Object.entries(Draft.KINDS).map(([k, name]) =>
        `<button class="btn" data-set="kind" data-value="${k}" aria-pressed="${k === d.kind}">${name}</button>`).join('')}</div>
      <label>Вопрос<textarea class="in" data-f="text" data-tex maxlength="1000">${esc(d.text)}</textarea></label>
      <div class="tools"><button class="btn o" data-do="formula">Формула</button><div id="picture"></div></div>
      <div id="picture-note"></div>
      <div class="formula" id="formula" hidden></div>
      ${BODY[d.kind](d)}
      <label>Решение<span class="s"> участники увидят его на разборе</span><textarea class="in low" data-f="explanation" data-tex maxlength="1000">${esc(d.explanation)}</textarea></label>
      <p class="err" id="bad" role="alert"></p>
      <div class="row wrap"><label class="time">Время<input class="in" type="number" min="5" max="300" step="1" list="times" data-f="seconds" value="${d.seconds || ''}">с</label>
        <datalist id="times">${SECONDS.map(s => `<option value="${s}">`).join('')}</datalist>
        ${d.kind === 'poll' ? '' : `<label class="check"><input type="checkbox" data-f="double" ${d.double ? 'checked' : ''}>Удвоить очки</label>`}</div>`;
    paintPicture();
    if (d.kind === 'ctr') askCondition(0);
    if (d.kind === 'mask' || Draft.CAN_MASK.includes(d.kind)) askMask(0);
  }

  function paintPicture() {
    const d = cur(), box = $('#picture');
    if (!d || !box) return;
    const up = d.upload;
    // Поле файла не пересоздаётся: на нём может стоять фокус
    if (!box.firstChild) box.innerHTML = '<label class="btn o"><span></span><input class="vh" type="file" accept="image/png,image/jpeg,image/webp"></label><button class="lk" data-do="no-image">Убрать картинку</button><span class="s">или вставьте её из буфера</span>';
    box.querySelector('label span').textContent = d.image || up ? 'Заменить картинку' : 'Картинка';
    box.querySelector('button').hidden = !d.image && !up;
    box.lastChild.hidden = !!(d.image || up);
    $('#picture-note').innerHTML = (up ? `<p class="s">${esc(up.name)}</p><progress max="1" value="${up.done}" aria-label="Загрузка картинки"></progress>` : '')
      + (d.imageError ? `<p class="err" role="alert">${d.imageError}</p>` : '')
      + (d.image && !up && Math.max(d.image.width, d.image.height) < 600 ? '<p class="err">Картинка мелкая, на общем экране будет нечёткой</p>' : '');
  }

  function paintPreview() {
    const d = cur();
    if (!d) return;
    const q = Draft.preview(d), at = {no: S.cur + 1, total: S.drafts.length};
    for (const [box, draw] of [['.scr', D.screen], ['.ph', D.phone]]) {
      const el = $(`#preview ${box}>div`), [cls, html] = draw(q, at);
      if (el.dataset.now === cls + html) continue;
      el.dataset.now = cls + html;
      el.className = cls;
      el.innerHTML = html;
      T.maths(el);
      if (el.querySelector('#trial-form')) startTrial();
      T.fit(el);
    }
    const bad = Draft.badFormulas(d);
    $('#bad').textContent = bad.length ? 'Формула не читается: ' + bad[0] : '';
  }

  function paint(form = true) {
    paintHead();
    paintList();
    if (form) paintForm();
    paintPreview();
  }

  /* --- Правки --- */

  function changed(d = cur()) {
    S.rev++;
    S.message = '';
    if (d) d.problems = [];
    paintHead();
    paintList();
    if (d === cur()) paintPreview();
  }
  function edited() {
    S.rev++;
    S.message = '';
    S.setErrors = [];
    paint();
  }

  document.addEventListener('input', e => {
    const f = e.target.dataset?.f, d = cur();
    if (e.target.id === 'title') { S.title = e.target.value; S.setErrors = []; return changed(null); }
    if (!f || !d) return;
    const value = e.target.value;
    if (e.target.dataset.i) d[f][+e.target.dataset.i] = value;
    else if (f === 'double') d.double = e.target.checked;
    else if (f === 'seconds') { d.seconds = Math.trunc(+value); d.timed = true; }
    else if (f === 'parts') d.parts = value ? Math.trunc(+value) : null;
    else d[f] = value;
    if (f === 'condition') askCondition(400);
    if (['mask', 'word', 'items'].includes(f)) askMask(400);
    changed();
  });
  document.addEventListener('change', e => {
    if (e.target.dataset.pick) {
      cur()[e.target.dataset.pick] = +e.target.value;
      if (e.target.dataset.pick === 'item') askMask(0);
      changed();
    }
    if (e.target.type === 'file') { takeImage(e.target.files[0]); e.target.value = ''; }
  });

  function set(name, value) {
    const d = cur();
    if (name === 'kind') { if (value === d.kind) return; Draft.setKind(d, value); }
    else if (name === 'view') Draft.setView(d, value);
    else d[name] = name === 'truth' ? +value : value;
    paintForm();
    changed();
    document.querySelector(`[data-set="${name}"][data-value="${value}"]`)?.focus();
  }
  function move(step) {
    const to = S.cur + step;
    [S.drafts[S.cur], S.drafts[to]] = [S.drafts[to], S.drafts[S.cur]];
    S.cur = to;
    edited();
  }

  /* --- Подбор контрпримеров считает сервер --- */

  let asked = 0, timer;
  function askCondition(wait) {
    clearTimeout(timer);
    const no = ++asked, d = cur();
    const show = text => { if (no === asked && $('#found')) $('#found').textContent = text; };
    if (!d.condition.trim()) return show('Например: не простое(n^2+n+41). Или числа через точку с запятой');
    show('');
    timer = setTimeout(async () => {
      try {
        const {data} = await send('/sets/condition/', {condition: d.condition, domain: d.domain});
        show(data.error || (data.numbers.length === 1 && !data.more ? 'Подходит ' : 'Подходят ')
          + data.numbers.map(T.format).join('; ') + (data.more ? ' и другие' : ''));
      } catch (e) { show('Условие не проверено: нет связи или вход устарел'); }
    }, wait);
  }

  /* --- Маска: разбор, создание и пробный ответ — на сервере --- */

  const note = html => { if ($('#mask-note')) $('#mask-note').innerHTML = html; };
  /* Верный ответ, который задаёт маска */
  function paintRight(d) {
    const el = $('#mask-right'), html = Draft.maskText(d).trim() && d.shown?.right;
    if (!el) return;
    el.hidden = !html;
    el.innerHTML = html ? 'Верный ответ ' + html : '';
    T.maths(el);
  }
  const NO_ANSWER = 'Сервер не ответил. Попробуйте ещё раз.';
  function askMask(wait) {
    clearTimeout(timer);
    const no = ++asked, d = cur(), text = Draft.maskText(d);
    $('#trial').textContent = '';
    note('');
    // Маска уже задаёт верный ответ: пустое поле для него рядом только сбивает
    if ($('#by-answer')) $('#by-answer').hidden = !!text.trim() && !d.answer.trim();
    paintRight(d);
    if (!text.trim()) { d.shown = null; return paintPreview(); }
    timer = setTimeout(async () => {
      let shown;
      try { shown = (await send('/sets/mask/', {mask: text})).data; } catch { shown = {problems: [NO_ANSWER]}; }
      if (Draft.maskText(d) !== text) return;
      d.shown = shown;
      if (no !== asked || d !== cur()) return;
      paintRight(d);
      note(shown.problems.map(p => `<p class="err">${esc(p)}</p>`).join(''));
      paintPreview();
    }, wait);
  }
  /* Маска начинается с простого ответа. Если его не меняли, возвращается прежняя */
  function addMask() {
    const d = cur(), plain = Draft.plainMask(d);
    if (!d.mask.trim() || d.plain !== plain) d.mask = plain;
    d.plain = plain;
    d.masked = true;
    paintForm();
    changed();
    const area = $('[data-f=mask]');
    area.focus();
    area.setSelectionRange(0, 0);
  }
  function dropMask() {
    const d = cur();
    d.masked = false;
    d.plain = Draft.plainMask(d);
    paintForm();
    changed();
    $('[data-do=add-mask]').focus();
  }
  async function draftMask(b) {
    const d = cur(), before = d.mask;
    if (!d.answer.trim()) { note('<p class="err">Сначала введите верный ответ</p>'); return $('[data-f=answer]').focus(); }
    b.disabled = true;
    let mask = null;
    try { mask = (await send('/sets/mask/draft/', {answer: d.answer, text: d.text})).data.mask; } catch { /* скажем ниже */ }
    b.disabled = false;
    if (d !== cur() || d.kind !== 'mask') return;
    if (!mask) return note(`<p class="err">${mask == null ? NO_ANSWER : 'По этому ответу маска не создаётся. Добавьте поле кнопкой ниже.'}</p>`);
    putMask(mask);
    if (before.trim() && before !== mask) { d.before = before; $('#mask-note').innerHTML = '<button class="lk" data-do="old-mask">Вернуть прежнюю маску</button>'; }
  }
  function putMask(mask) {
    const area = $('[data-f=mask]');
    area.value = mask;
    area.dispatchEvent(new Event('input', {bubbles: true}));
  }
  /* Новое поле встаёт на место курсора, образец ответа выделен: его сразу заменяют */
  function addField(kind) {
    const area = $('[data-f=mask]'), at = area.selectionStart, sample = FIELDS[kind][1], start = `{{${kind}: `;
    area.setRangeText(start + sample + '}}', at, area.selectionEnd);
    area.focus();
    area.setSelectionRange(at + start.length, at + start.length + sample.length);
    area.dispatchEvent(new Event('input', {bubbles: true}));
  }

  const loadMath = () => library ??= new Promise((ok, no) => {
    const script = document.createElement('script');
    script.src = $('#editor').dataset.mathlive;
    script.onload = ok;
    script.onerror = no;
    document.head.append(script);
  }).catch(e => { library = null; throw e; });
  async function startTrial() {
    const form = $('#trial-form');
    try { await loadMath(); } catch { /* останутся обычные поля */ }
    if (form.isConnected) window.QuizMask.start(form);
  }
  const TRIAL = {right: 'Верно', wrong: 'Неверно', busy: NO_ANSWER, broken: 'Сначала исправьте маску'};
  document.addEventListener('submit', async e => {
    if (e.target.id !== 'trial-form') return;
    e.preventDefault();
    const d = cur(), text = Draft.maskText(d);
    window.QuizMask.hide();
    let result = 'busy';
    try { result = (await send('/sets/mask/check/', {mask: text, value: window.QuizMask.values(e.target)})).data.result; } catch { /* busy */ }
    if (d === cur() && Draft.maskText(d) === text) $('#trial').textContent = TRIAL[result] || window.QuizMask.ERRORS[result];
  });

  /* --- Запросы --- */

  class Refused extends Error {}
  async function send(url, body) {
    let r;
    try {
      r = await fetch(url, {method: 'POST', redirect: 'manual', signal: AbortSignal.timeout(30000), body: JSON.stringify(body),
        headers: {'Content-Type': 'application/json', 'X-CSRFToken': cookie('csrftoken') || ''}});
    } catch { throw new Refused('Нет связи. Не закрывайте окно, иначе правки пропадут.'); }
    if (r.type === 'opaqueredirect' || r.status === 403) {
      throw new Refused('Вход устарел. <a href="/accounts/login/" target="_blank">Войдите в новой вкладке</a> и сохраните ещё раз.');
    }
    if (r.status === 404 || r.status === 409) return {status: r.status};
    if (!r.ok) throw new Refused('Портал не смог сохранить набор. Попробуйте ещё раз, правки остались в окне.');
    try { return {status: 200, data: await r.json()}; } catch { throw new Refused('Нет связи. Не закрывайте окно, иначе правки пропадут.'); }
  }

  const whole = drafts => ({
    version: S.version, editor: windowId, rev: S.rev, title: S.title, questions: drafts.map(Draft.payload),
    bad_formulas: drafts.flatMap((d, i) => Draft.badFormulas(d).length ? [i] : []),
  });

  /* true — на сервере лежит то, что было в окне в момент нажатия */
  function save() {
    S.saving ??= store().catch(e => {
      if (!(e instanceof Refused)) throw e;
      S.message = e.message;
      return false;
    }).finally(() => { S.saving = null; paintHead(); });
    paintHead();
    return S.saving;
  }
  async function store() {
    S.message = '';
    // Вопрос сохраняется после конца загрузки картинки (S123)
    await Promise.all(S.drafts.map(d => d.upload?.end));
    const drafts = [...S.drafts], rev = S.rev;
    const {status, data} = await send(`/sets/${state.id}/save/`, whole(drafts));
    if (status !== 200) { conflict(status === 404); return false; }
    Object.assign(S, {version: data.version, ready: data.ready, savedAt: data.saved_at, savedRev: rev});
    if (rev === S.rev) {
      // Замечания относятся к отправленному тексту: если его успели поправить, они устарели
      S.removed = null;
      S.setErrors = data.set_errors;
      drafts.forEach((d, i) => { d.problems = data.errors[i] || []; });
    }
    paintList();
    return true;
  }

  function conflict(gone) {
    const box = $('#conflict');
    box.querySelector('h2').textContent = gone ? 'Набор удалён в другом окне' : 'Набор изменён в другом окне';
    box.querySelector('p').textContent = gone ? '' : 'Новая версия заменит ваши правки';
    box.querySelector('[data-do=reload]').hidden = gone;
    box.showModal();
  }
  function leave(url) {
    S.savedRev = S.rev;
    if (url) location.href = url; else location.reload();
  }
  function post(action) {
    S.savedRev = S.rev;
    const form = $('#post');
    form.action = `/sets/${state.id}/${action}/`;
    form.elements.csrfmiddlewaretoken.value = cookie('csrftoken') || form.elements.csrfmiddlewaretoken.value;
    form.submit();
  }
  addEventListener('beforeunload', e => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });

  /* --- Картинка: одна загрузка на вопрос, новый файл заменяет прежний --- */

  function takeImage(file) {
    const d = cur();
    if (!file || !d) return;
    d.imageError = '';
    if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > MAX_IMAGE) {
      d.imageError = NO_IMAGE;
      return paintPicture();
    }
    d.upload?.xhr.abort();
    const xhr = new XMLHttpRequest(), up = {xhr, name: file.name, done: 0}, body = new FormData();
    d.upload = up;
    body.append('file', file);
    const show = () => { if (d === cur()) paintPicture(); };
    up.end = new Promise(end => {
      xhr.upload.onprogress = e => { if (e.lengthComputable) { up.done = e.loaded / e.total; show(); } };
      xhr.onloadend = () => {
        end();
        if (d.upload !== up) return; // выбран другой файл или картинку убрали
        d.upload = null;
        let answer = null;
        try { answer = JSON.parse(xhr.responseText); } catch { /* вход устарел или связь пропала */ }
        d.image = xhr.status === 200 && answer?.token ? answer : null;
        d.imageError = d.image ? '' : xhr.status === 400 ? NO_IMAGE : 'Картинка не загрузилась. Выберите файл ещё раз.';
        show();
        changed(d);
      };
    });
    xhr.open('POST', '/img/');
    xhr.timeout = 120000;
    xhr.setRequestHeader('X-CSRFToken', cookie('csrftoken') || '');
    xhr.send(body);
    show();
    changed(d);
  }
  function dropImage() {
    const d = cur(), up = d.upload;
    d.upload = d.image = null;
    d.imageError = '';
    up?.xhr.abort();
    paintPicture();
    changed();
  }
  document.addEventListener('paste', e => {
    const file = [...e.clipboardData.files].find(f => f.type.startsWith('image/'));
    // Таблица из Excel лежит в буфере и текстом, и картинкой: в поле нужен текст
    if (e.clipboardData.getData('text/plain') && e.target.closest?.('input, textarea, math-field')) return;
    if (file && cur()) { e.preventDefault(); takeImage(file); }
  });
  for (const type of ['dragover', 'drop']) document.addEventListener(type, e => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    if (type === 'drop') takeImage(e.dataTransfer.files[0]);
  });

  /* --- Окно формулы (MathLive) --- */

  let field = null, cut = null, library;
  document.addEventListener('focusin', e => { if (e.target.dataset?.tex !== undefined) field = e.target; });
  function closeFormula() {
    const box = $('#formula');
    if (box) { box.hidden = true; box.innerHTML = ''; }
    if (cut) cut.target.readOnly = false;
    cut = null;
    window.mathVirtualKeyboard?.hide();
  }
  async function openFormula() {
    const target = field?.isConnected ? field : $('#form [data-f=text]'), box = $('#formula');
    field = target;
    try { await loadMath(); } catch {
      box.innerHTML = '<p class="err">Окно формул не загрузилось. Формулу можно набрать текстом: $\\frac{1}{2}$</p>';
      box.hidden = false;
      return;
    }
    if (!target.isConnected) return;
    window.MathfieldElement.soundsDirectory = null;
    closeFormula();
    // Пока окно открыто, это поле не правится: место вставки не сдвинется
    cut = {target, ...T.formulaAt(target.value, target.selectionStart, target.selectionEnd)};
    target.readOnly = true;
    box.innerHTML = '<math-field aria-label="Формула"></math-field><div class="btns"><button class="btn" data-do="insert">Вставить</button><button class="btn o" data-do="cancel">Отмена</button></div>';
    box.hidden = false;
    const math = box.querySelector('math-field');
    math.value = cut.tex;
    math.focus();
  }
  function insertFormula() {
    const tex = $('#formula math-field').value.trim(), {target, from, to: end} = cut;
    closeFormula();
    if (tex) {
      const text = `$${tex}$`, to = from + text.length;
      target.value = target.value.slice(0, from) + text + target.value.slice(end);
      target.setSelectionRange(to, to);
      target.dispatchEvent(new Event('input', {bubbles: true}));
    }
    target.focus();
  }

  /* --- Кнопки --- */

  const DO = {
    save, 'draft-mask': draftMask, 'add-mask': addMask, 'drop-mask': dropMask, 'old-mask'() { putMask(cur().before); }, formula: openFormula, insert: insertFormula, 'no-image': dropImage,
    cancel() { const {target} = cut; closeFormula(); target.focus(); },
    add() { S.drafts.push(Draft.blank('one')); S.cur = S.drafts.length - 1; S.removed = null; edited(); $('#form [data-f=text]').focus(); },
    'add-option'({dataset: {list}}) { cur()[list].push(''); paint(); $(`#form [data-f=${list}][data-i="${cur()[list].length - 1}"]`).focus(); },
    up() { move(-1); },
    down() { move(1); },
    remove() {
      S.removed = {draft: cur(), at: S.cur};
      S.drafts.splice(S.cur, 1);
      S.cur = Math.max(0, Math.min(S.cur, S.drafts.length - 1));
      edited();
    },
    undo() { S.drafts.splice(S.removed.at, 0, S.removed.draft); S.cur = S.removed.at; S.removed = null; edited(); },
    async copy() { if (!dirty() || await save() && !dirty()) post('copy'); },
    'ask-delete'() {
      $('#delete h2').textContent = `Удалить набор «${S.title.trim() || 'Без названия'}»?`;
      $('#delete').showModal();
    },
    close() { $('#delete').close(); },
    delete() { post('delete'); },
    reload() { leave(); },
    async 'save-copy'(b) {
      b.disabled = true;
      try {
        await Promise.all(S.drafts.map(d => d.upload?.end));
        const {data} = await send('/sets/new/', whole(S.drafts));
        leave(data.url);
      } catch (e) {
        $('#conflict').close();
        S.message = e.message;
        paintHead();
      } finally { b.disabled = false; }
    },
  };
  document.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b || b.disabled) return;
    if (b.dataset.do) DO[b.dataset.do](b);
    else if (b.dataset.set) set(b.dataset.set, b.dataset.value);
    else if (b.dataset.field) addField(b.dataset.field);
    else if (b.dataset.open) { S.cur = +b.dataset.open; paint(); }
  });
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.code === 'KeyS') { e.preventDefault(); if (dirty()) save(); }
  });
  const refit = () => document.querySelectorAll('#preview .scr>div, #preview .ph>div').forEach(T.fit);
  addEventListener('resize', refit);
  document.fonts.addEventListener('loadingdone', refit);

  $('#title').value = S.title;
  paint();
  if (!S.title) $('#title').focus();
})();
