/* Поля маски на телефоне и в предпросмотре редактора. Разметку даёт сервер
   (assignments/_mask.html), поведение полей — общий js/mask.js. */
(function () {
  'use strict';

  /* Библиотека формул не загрузилась: обычное поле лучше, чем никакого */
  function plain(form) {
    for (const math of form.querySelectorAll('math-field')) {
      const input = document.createElement('input'), hidden = form.querySelector(`input[name="${math.dataset.mirror}"]`);
      Object.assign(input, {className: 'mask-input', autocomplete: 'off', ariaLabel: math.getAttribute('aria-label')});
      input.addEventListener('input', () => { hidden.value = input.value; });
      math.replaceWith(input);
    }
  }

  /* Поле с числом: крупные цифры и только то, из чего состоит число. Остальные
     знаки — на соседних вкладках. Клавиатуру других полей выбирает mask.js */
  const wide = key => ({...(typeof key === 'string' ? {label: `[${key}]`} : key), width: 2});
  const NUMBER = {label: '123', tooltip: 'Число', rows: [
    ['1', '2', '3', 'backspace'],
    ['4', '5', '6', '-'],
    ['7', '8', '9', {latex: '\\frac{#@}{#?}', class: 'small'}],
    [{label: ',', latex: '{,}'}, '0', {latex: '\\sqrt{#0}', class: 'small'}, {latex: '\\pi'}],
    ['left', 'right'],
  ].map(row => row.map(wide))};
  let numeric = false;
  document.addEventListener('focusin', e => {
    const board = window.mathVirtualKeyboard;
    if (!board || !e.target.matches('math-field')) return;
    const number = !!e.target.closest('.mask-slot-number, .mask-slot-digits, .mask-slot-decimal');
    if (number) board.layouts = [NUMBER, 'symbols'];
    else if (numeric && e.target.dataset.keyboard !== 'intervals') board.layouts = 'default';
    numeric = number;
  });

  /* Оживить поля, которые только что вставили в форму */
  function start(form) {
    if (window.MathfieldElement) Object.assign(window.MathfieldElement, {soundsDirectory: null, decimalSeparator: ','});
    else plain(form);
    window.EgorMask?.enhance(form);
  }

  function values(form) {
    const found = Object.fromEntries(new FormData(form));
    for (const math of form.querySelectorAll('math-field[data-mirror]')) found[math.dataset.mirror] = window.EgorMask.value(math);
    return found;
  }

  const hide = () => window.mathVirtualKeyboard?.hide();

  /* Экранная клавиатура формул занимает низ экрана: --kb — её высота */
  addEventListener('load', () => {
    const board = window.mathVirtualKeyboard;
    board?.addEventListener('geometrychange', () => {
      document.documentElement.style.setProperty('--kb', board.boundingRect.height + 'px');
      document.activeElement?.scrollIntoView?.({block: 'nearest'});
    });
  });

  const ERRORS = {empty: 'Заполните все поля', bad_format: 'Запишите ответ, как просит подсказка под полем',
    unreadable: 'Ответ не читается. Проверьте запись.'};
  window.QuizMask = {start, values, hide, ERRORS};
})();
