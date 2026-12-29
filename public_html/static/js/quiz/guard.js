/* Контроль на телефоне участника (docs/system/game/states.md, S145–S162):
   уход со страницы дольше LIMIT и копирование текста вопроса.
   Есть тесты: tools/test_quiz.js */
(function (root, make) {
  if (typeof module === 'object') module.exports = make;
  else root.QuizGuard = make(root);
})(typeof window === 'undefined' ? this : window, function (root) {
  'use strict';
  const LIMIT = 1000;
  // Номера вариантов, таймер и кнопки — не часть вопроса
  const SERVICE = '.row, .pr, .note, .err, button > b, .btn, .pad', SKIP = 'script, style, input, math-field, [aria-hidden="true"]';

  /* Сколько участника нет на странице. active() — номер открытого вопроса, на
     который он ещё не ответил, или 0. Обрыв связи сюда не попадает: видна ли
     страница, браузер знает и без сети.

     Уход до открытия вопроса не считается, пока страница скрыта: вопрос человек
     не видел (телефон погас во время таблицы). Если окно видно, но работают в
     другом, отсчёт идёт с открытия вопроса. */
  function absence({active, hidden, blurred, onLeave, now = Date.now}) {
    // told — об этом уходе уже сообщили: второй раз только после возвращения
    let seen = 0, since = null, told = 0;
    return function check() {
      const no = active(), away = hidden() || blurred();
      if (no && !hidden()) seen = no;
      const round = no && seen === no ? no : 0;
      if (since && since.round === round && now() - since.at >= LIMIT) {
        since = null;
        told = round;
        onLeave(round);
      }
      if (!away) told = 0;
      if (!away || !round || told === round) since = null;
      else if (since?.round !== round) since = {round, at: now()};
      return since;
    };
  }

  function start({box, key, active, onLeave, onCopy, swap}) {
    const {document, EgorCopy, EgorSwap} = root;
    let blurred = false, closing = false, returned = false, screen = null;
    const check = absence({active, hidden: () => document.hidden, blurred: () => blurred, onLeave});

    /* Вкладку закрыли и открыли снова: время ухода помнит браузер. Обновление
       страницы — не уход, но погасшую вкладку браузер тоже «обновляет» */
    let kept;
    const store = value => { if (kept === value) return; kept = value; try { if (value) localStorage.setItem(key, JSON.stringify(value)); else localStorage.removeItem(key); } catch { /* хранилище закрыто */ } };
    function comeBack() {
      if (returned || !active()) return;
      returned = true;
      let left = null;
      try { left = JSON.parse(localStorage.getItem(key)); } catch { /* хранилище закрыто */ }
      store(null);
      const reload = left?.closing && root.performance.getEntriesByType('navigation')[0]?.type === 'reload';
      if (left && !reload && left.round === active() && Date.now() - left.at >= LIMIT) onLeave(left.round);
    }
    function look() {
      if (closing) return;
      comeBack();
      const since = check();
      if (returned) store(since);
      awake();
    }
    /* Над задачей думают дольше, чем телефон ждёт до блокировки экрана */
    async function awake() {
      if (!root.navigator.wakeLock || document.hidden || screen || !active()) return;
      screen = 'ждём';
      try {
        screen = await root.navigator.wakeLock.request('screen');
        screen.addEventListener('release', () => { screen = null; });
      } catch { setTimeout(() => { screen = null; }, 5000); }
    }

    document.addEventListener('visibilitychange', () => { if (!document.hidden) { look(); blurred = false; } look(); });
    root.addEventListener('blur', e => { if (e.target === root) setTimeout(() => { if (!document.hasFocus()) { blurred = true; look(); } }, 0); });
    root.addEventListener('focus', e => { if (e.target === root) { look(); blurred = false; look(); } });
    root.addEventListener('pagehide', () => { const no = active(); closing = true; if (no) store({round: no, at: Date.now(), closing: true}); });
    root.addEventListener('pageshow', e => { if (e.persisted) { closing = false; returned = false; look(); } });
    setInterval(look, 200);

    document.addEventListener('copy', e => {
      const selection = root.getSelection();
      if (!active() || !selection || selection.isCollapsed || !selection.rangeCount || !selection.getRangeAt(0).intersectsNode(box)) return;
      if (e.target.closest?.('input, math-field')) return;
      const text = EgorCopy.selectionText(selection, SERVICE, SKIP);
      if (!text) return;
      const swapped = swap && e.clipboardData ? EgorSwap.swapNumbers(text) : text;
      if (e.clipboardData) { e.clipboardData.setData('text/plain', swapped); e.preventDefault(); }
      onCopy({text, swapped: swapped === text ? '' : swapped});
    }, true);
    // Перетаскивание текста в другое окно — то же копирование, но мимо буфера
    box.addEventListener('dragstart', e => { if (active() && !e.target.closest?.('input, math-field')) e.preventDefault(); });
  }

  return {absence, start};
});
