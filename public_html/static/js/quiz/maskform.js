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
