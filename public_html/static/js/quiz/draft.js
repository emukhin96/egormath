/* Черновик вопроса в редакторе. Он хранит поля всех типов сразу, поэтому смена
   типа ничего не стирает; на сервер уходят только поля выбранного типа. */
(function (root, make) {
  if (typeof module === 'object') module.exports = make(require('./text.js'));
  else root.QuizDraft = make(root.QuizText);
})(typeof window === 'undefined' ? this : window, function (T) {
  'use strict';
  const KINDS = {one: 'Один вариант', tf: 'Верно или неверно', num: 'Число', near: 'Ближе всех', est: 'Прикидка',
    poll: 'Опрос', err: 'Где ошибка', ctr: 'Контрпример', hint: 'Подсказки', mask: 'Ответ по маске'};
  const SECONDS = {tf: 15, one: 20, poll: 20, num: 45, near: 40, est: 30, err: 60, ctr: 60, hint: 40, mask: 60};
  const PARTS = {glass: 4, line: 10};
  const filled = list => list.filter(s => s.trim());
  const padded = (list, n) => [...list, ...Array(n).fill('')].slice(0, Math.max(n, list.length));

  const blank = kind => ({
    kind, text: '', seconds: SECONDS[kind], timed: false, double: false, explanation: '', image: null, problems: [],
    options: padded([], 4), choice: null, truth: null, steps: padded([], 6), wrong: null, hints: padded([], 5),
    number: '', label: '', from: '0', to: '10', parts: PARTS.line, view: 'line', condition: '', domain: 'n', answer: '', mask: '', shown: null,
  });

  /* Типы, у которых ответ — число, делят одно поле */
  const FIELDS = {
    tf: d => ({answer: d.truth}),
    one: d => chosen(d.options, d.choice),
    num: d => ({answer: d.number}),
    near: d => ({answer: d.number}),
    est: d => ({answer: d.number, label: d.label, from: d.from, to: d.to, parts: d.parts, view: d.view}),
    err: d => chosen(d.steps, d.wrong),
    ctr: d => ({condition: d.condition, domain: d.domain}),
    hint: d => ({hints: filled(d.hints), answer: d.number}),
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
    if (q.kind === 'tf') d.truth = a.answer;
    else if (q.kind === 'one' || q.kind === 'poll') { d.options = padded(a.options, 4); d.choice = a.answer ?? null; }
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
    if (d.kind === 'one' || d.kind === 'poll') q.options = atLeastTwo(d.options, 'Вариант').slice(0, 4);
    if (d.kind === 'err') q.options = atLeastTwo(d.steps, 'Строка').slice(0, 6);
    if (d.kind === 'mask') Object.assign(q, {fields: d.shown?.fields || '', blank: d.shown?.blank || ''});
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

  return {KINDS, blank, open, payload, setKind, setView, preview, badFormulas};
});
