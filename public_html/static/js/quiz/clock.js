/* Часы сервера на телефоне: часы телефона бывают неверны на минуты.
   Из всех ответов сервера верим тому, который дошёл быстрее. Тесты: tools/test_quiz.js */
(function (root, make) {
  if (typeof module === 'object') module.exports = make;
  else root.QuizClock = make(() => Date.now());
})(typeof window === 'undefined' ? this : window, function (local) {
  'use strict';
  let best = Infinity, shift = 0;
  return {
    /* serverNow — время в ответе сервера, sentAt и receivedAt — время телефона */
    sync(serverNow, sentAt, receivedAt) {
      const trip = receivedAt - sentAt;
      const found = serverNow - (sentAt + receivedAt) / 2;
      // Скачок больше секунды — часы телефона перевели, прежняя поправка не годится
      if (trip >= 0 && (trip <= best || Math.abs(found - shift) > 1000 + trip)) { best = trip; shift = found; }
    },
    now: () => local() + shift,
  };
});
