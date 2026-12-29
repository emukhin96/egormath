/* Черновик вопроса в редакторе. Он хранит поля всех типов сразу, поэтому смена
   типа ничего не стирает; на сервер уходят только поля выбранного типа. */
(function (root, make) {
  if (typeof module === 'object') module.exports = make(require('./text.js'));
  else root.QuizDraft = make(root.QuizText);
})(typeof window === 'undefined' ? this : window, function (T) {
  'use strict';
  const KINDS = {one: 'Один вариант', tf: 'Верно или неверно', num: 'Число', word: 'Слово', list: 'Список', mask: 'Ответ формулой', near: 'Ближе всех', est: 'Прикидка',
    poll: 'Опрос', err: 'Где ошибка', ctr: 'Контрпример', hint: 'Подсказки'};
  const SECONDS = {tf: 15, one: 20, poll: 20, num: 45, word: 30, list: 30, near: 40, est: 30, err: 60, ctr: 60, hint: 40, mask: 60};
  const PARTS = {glass: 4, line: 10};
  const MAX_OPTIONS = 8; // quiz/kinds.py
  const filled = list => list.filter(s => s.trim());
  const padded = (list, n) => [...list, ...Array(n).fill('')].slice(0, Math.max(n, list.length));

  const blank = kind => ({
    kind, text: '', seconds: SECONDS[kind], timed: false, double: false, explanation: '', image: null, problems: [],
    options: padded([], 4), choice: null, truth: null, steps: padded([], 6), wrong: null, hints: padded([], 5),
    number: '', label: '', from: '0', to: '10', parts: PARTS.line, view: 'line', condition: '', domain: 'n', answer: '', word: '',
    items: padded([], 6), item: null, masked: false, mask: '', shown: null,
  });

  /* Типы, к которым можно добавить маску. У «Ответа формулой» она есть всегда */
  const CAN_MASK = ['num', 'word', 'list', 'hint'];
  const hasMask = d => d.kind === 'mask' || CAN_MASK.includes(d.kind) && d.masked;
  const own = d => ({mask: d.masked ? d.mask : ''});

  /* Маска, в которой только поле ответа. Слово и список сервер собирает так же: quiz/kinds.py, mask_text */
  function plainMask(d) {
    if (d.kind === 'word') return `{{word: ${d.word.trim()}}}`;
    if (d.kind === 'list') return `{{choice: ${d.items.map((s, i) => s.trim() && (i === d.item ? '*' : '') + s.trim()).filter(Boolean).join('|')}}}`;
    return `{{number: ${d.number.trim()}}}`;
  }
  /* Что показать на экранах; пусто — обычное поле числа или нечего показывать */
  function maskText(d) {
    if (hasMask(d)) return d.mask;
    if (d.kind === 'word') return d.word.trim() ? plainMask(d) : '';
    return d.kind === 'list' && d.items[d.item]?.trim() && filled(d.items).length > 1 ? plainMask(d) : '';
  }

  /* Типы, у которых ответ — число, делят одно поле */
  const FIELDS = {
    tf: d => ({answer: d.truth}),
    one: d => chosen(d.options, d.choice),
    num: d => ({answer: d.number, ...own(d)}),
    word: d => ({answer: d.word, ...own(d)}),
    list: d => ({...chosen(d.items, d.item), ...own(d)}),
    near: d => ({answer: d.number}),
    est: d => ({answer: d.number, label: d.label, from: d.from, to: d.to, parts: d.parts, view: d.view}),
    err: d => chosen(d.steps, d.wrong),
    ctr: d => ({condition: d.condition, domain: d.domain}),
    hint: d => ({hints: filled(d.hints), answer: d.number, ...own(d)}),
    mask: d => ({answer: d.answer, mask: d.mask}),
    poll: d => ({options: filled(d.options)}),
  };
  /* Пустые поля выпадают, номер верного сдвигается вместе с ним */
  function chosen(list, i) {
    return {options: filled(list), answer: i != null && list[i]?.trim() ? filled(list.slice(0, i)).length : null};
  }

  function open(q) {
    const d = {...blank(q.kind), text: q.text, seconds: q.seconds, timed: true, double: q.double,
      explanation: q.explanation, image: q.image, problems: q.problems}, a = q.data;
    if (CAN_MASK.includes(q.kind)) Object.assign(d, {mask: a.mask || '', masked: !!a.mask?.trim()});
    if (q.kind === 'tf') d.truth = a.answer;
    else if (q.kind === 'one' || q.kind === 'poll') { d.options = padded(a.options, 4); d.choice = a.answer ?? null; }
    else if (q.kind === 'word') d.word = a.answer;
    else if (q.kind === 'list') { d.items = padded(a.options, 6); d.item = a.answer ?? null; }
    else if (q.kind === 'err') { d.steps = padded(a.options, 6); d.wrong = a.answer; }
    else if (q.kind === 'ctr' || q.kind === 'mask') Object.assign(d, a);
    else {
      d.number = a.answer;
      if (q.kind === 'hint') d.hints = padded(a.hints, 5);
      if (q.kind === 'est') for (const k of ['label', 'from', 'to', 'parts', 'view']) d[k] = a[k];
    }
    return d;
  }

  const payload = d => ({kind: d.kind, text: d.text, seconds: d.seconds, double: d.double && d.kind !== 'poll',
    explanation: d.explanation, data: FIELDS[d.kind](d), image_token: d.image?.token ?? null});

  function setKind(d, kind) {
    d.kind = kind;
    if (!d.timed) d.seconds = SECONDS[kind];
  }
  function setView(d, view) {
    if (d.parts === PARTS[d.view]) d.parts = PARTS[view];
    d.view = view;
  }

  /* Вопрос для QuizDraw. На пустых местах стоят образцы, чтобы был виден весь экран */
  function preview(d) {
    const q = {kind: d.kind, text: d.text.trim() ? d.text : 'Текст вопроса', seconds: d.seconds || 0, image: d.image};
    const atLeastTwo = (list, sample) => padded(filled(list), 2).map((s, i) => s || `${sample} ${i + 1}`);
    if (d.kind === 'tf') q.options = ['Верно', 'Неверно'];
    if (d.kind === 'one' || d.kind === 'poll') q.options = atLeastTwo(d.options, 'Вариант').slice(0, MAX_OPTIONS);
    if (d.kind === 'err') q.options = atLeastTwo(d.steps, 'Строка').slice(0, 6);
    if (hasMask(d) || d.kind === 'word' || d.kind === 'list') Object.assign(q, {fields: d.shown?.fields || '', blank: hasMask(d) && d.shown?.blank || ''});
    if (d.kind === 'hint') Object.assign(q, {hints: atLeastTwo(d.hints, 'Подсказка').slice(0, 5), price: d.double ? 800 : 400});
    if (d.kind === 'est') {
      const from = T.number(d.from) ?? 0, to = T.number(d.to) ?? from + 1;
      Object.assign(q, {from, to: to > from ? to : from + 1, view: d.view, parts: d.parts >= 2 && d.parts <= 20 ? d.parts : PARTS[d.view]});
    }
    return q;
  }

  function badFormulas(d) {
    const own = {one: d.options, poll: d.options, err: d.steps, hint: d.hints, est: [d.label], mask: [d.answer]}[d.kind] || [];
    return [d.text, ...own, d.explanation].flatMap(T.badFormulas);
  }

  return {MAX_OPTIONS, KINDS, CAN_MASK, hasMask, plainMask, maskText, blank, open, payload, setKind, setView, preview, badFormulas};
});
