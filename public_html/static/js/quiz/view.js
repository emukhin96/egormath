/* Общее для телефона, общего экрана и пульта: перерисовка, таймер, запись ответов.
   Состояние приходит с сервера (quiz/payload.py). Есть тесты: tools/test_quiz.js */
(function (root, make) {
  if (typeof module === 'object') module.exports = make(require('./text.js'), require('./draw.js'), {now: () => 0});
  else root.QuizView = make(root.QuizText, root.QuizDraw, root.QuizClock);
})(typeof window === 'undefined' ? this : window, function (T, D, clock) {
  'use strict';
  const EXACT = ['tf', 'one', 'num', 'err', 'ctr', 'hint', 'word', 'list', 'mask'];
  const masked = q => q.fields !== undefined;
  const exact = q => EXACT.includes(q.kind);
  const points = n => `${T.format(n)} ${T.plural(n, 'очко', 'очка', 'очков')}`;

  /* Ответ участника словами: «Б», «строка 3», «12,5». Сервер хранит число точной дробью */
  function given(q, v) {
    if (masked(q)) return typeof v === 'string' ? v : ''; // разметка с сервера
    if (q.kind === 'err') return `строка ${v + 1}`;
    if (q.kind === 'tf') return q.options[v].toLowerCase();
    if (q.options) return T.render(q.options[v]);
    return T.format(T.number(v), q.kind === 'est' ? 2 : 6);
  }

  /* Верный ответ. Целое число — с разрядами, дробь — так, как её записал автор */
  function right(q, a) {
    if (masked(q)) return a.answer;
    if (q.kind === 'err') return String(a.answer + 1);
    if (q.options) return T.render(q.options[a.answer]);
    if (a.label) return T.render(a.label);
    if (Number.isInteger(a.answer) && !String(a.written ?? '').includes('/')) return T.format(a.answer);
    return T.esc(String(a.written ?? T.format(a.answer)).replace('.', ','));
  }
  const rightLabel = q => q.kind === 'err' ? 'Ошибка в строке' : q.kind === 'ctr' ? 'Подходит, например,' : 'Верный ответ';

  /* Перерисовываем, только если экран изменился: ввод и перетаскивание не сбиваются */
  function put(el, cls, html) {
    const key = cls + '\n' + html;
    if (el.painted === key) return false;
    el.painted = key;
    const was = document.activeElement, focused = el.contains(was) && was.id, from = was?.selectionStart, to = was?.selectionEnd;
    el.className = cls;
    el.innerHTML = html;
    T.maths(el);
    T.fit(el);
    const back = focused && document.getElementById(focused);
    if (back) { back.focus({preventScroll: true}); if (from != null) back.setSelectionRange?.(from, to); }
    return true;
  }

  /* Вопрос получен заранее, но виден с opens_at: у всех одновременно */
  const waiting = state => state.phase === 'question' && clock.now() < state.opens_at;
  const at = state => ({no: state.round_no, total: state.rounds});

  function tick(el, state) {
    if (state.phase !== 'question' || waiting(state)) return;
    const left = Math.max(0, state.closes_at - clock.now()), all = state.closes_at - state.opens_at;
    el.style.setProperty('--t', left / all * 100 + '%');
    const text = String(Math.ceil(left / 1000));
    for (const place of el.querySelectorAll('[data-left]')) if (place.textContent !== text) place.textContent = text;
  }

  return {exact, masked, points, given, right, rightLabel, put, waiting, at, tick};
});
