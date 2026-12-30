/* Связь экрана с сервером. Раз в секунду экран читает файл-версию
   (static/js/livefile.js) и просит состояние, только если версия изменилась
   или наступил срок: конец вопроса, новая подсказка. Тесты: tools/test_quiz.js */
(function (root, make) {
  if (typeof module === 'object') module.exports = make;
  else root.QuizNet = make(root.QuizClock, root.EgorLiveFile);
})(typeof window === 'undefined' ? this : window, function (clock, live) {
  'use strict';
  const wait = ms => new Promise(done => setTimeout(done, ms));

  async function request(url, body, limit = 8000, stop = new AbortController()) {
    const timer = setTimeout(() => stop.abort(), limit), sent = Date.now();
    try {
      const token = typeof document === 'undefined' ? '' : document.cookie.split('; ').find(c => c.startsWith('csrftoken='))?.slice(10);
      const response = await fetch(url, body === undefined
        ? {cache: 'no-store', signal: stop.signal}
        : {method: 'POST', signal: stop.signal, body: JSON.stringify(body),
          headers: {'Content-Type': 'application/json', ...(token ? {'X-CSRFToken': token} : {})}});
      if (response.redirected) { location.reload(); throw new Error('вход закончился'); }
      if (response.status >= 500) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      if (data.server_now) clock.sync(data.server_now, sent, Date.now());
      return data;
    } finally { clearTimeout(timer); }
  }

  /* Повторяет отправку, пока ответ не дойдёт или не пройдёт срок until
     (по часам сервера). null — срок прошёл. onRetry — связи нет, пробуем ещё */
  async function send(url, body, {until = Infinity, onRetry = () => {}, pause = 700} = {}) {
    // Первый запрос мог зависнуть при смене сети: повторяем раньше, чем ждём медленный ответ
    for (let limit = 3000; ; limit = 8000) {
      const left = until - clock.now();
      if (left <= 0) return null;
      try { return await request(url, body, Math.min(limit, Math.max(1000, left))); } catch { onRetry(); }
      await wait(Math.min(pause, Math.max(0, until - clock.now())));
    }
  }

  /* everyMs — просить состояние и без изменений (пульт так сообщает, что он на связи) */
  function start({liveUrl, stateUrl, onState, onOffline = () => {}, everyMs = 0}) {
    const watch = live.watch(liveUrl);
    let state = null, failures = 0, stopped = false, due = 0, busy = null, again = false, asked = 0, stop = null;

    function deadline(next) {
      const now = clock.now();
      const times = [next.accepts_until, next.hint_at].filter(t => t);
      // Срок прошёл, а сервер ещё не заметил: спросим чуть позже
      return times.length ? Math.max(Math.min(...times), now + 100) + Math.random() * 300 : 0;
    }

    async function load() {
      asked = Date.now();
      const next = await request(stateUrl(), undefined, failures ? 8000 : 3000, stop = new AbortController());
      if (stopped) return;
      failures = 0;
      state = next;
      due = next.phase === 'question' ? deadline(next) : 0;
      onOffline(false);
      onState(next);
    }

    /* Одновременно идёт один запрос; просьба во время запроса — ещё один после него */
    function refresh() {
      if (busy) { again = true; return busy; }
      busy = load().finally(() => { busy = null; if (again && !stopped) { again = false; refresh().catch(fail); } });
      return busy;
    }
    function fail() { if (++failures >= 2 && !stopped) onOffline(true); }

    async function step() {
      try {
        // Файл может зависнуть на плохой связи: дольше пяти секунд не ждём
        const changed = await Promise.race([watch.changed(), wait(5000).then(() => true)]);
        const old = everyMs && Date.now() - asked >= everyMs;
        if (changed || !state || old || failures) { await refresh(); watch.ack(); }
      } catch { fail(); }
    }
    (async () => { while (!stopped) { await step(); await wait(1000); } })();
    const timer = setInterval(() => { if (due && clock.now() >= due) { due = 0; refresh().catch(fail); } }, 50);

    return {refresh: () => refresh().catch(fail),
      /* После возвращения из фона прежний запрос мог зависнуть: начинаем новый */
      restart() { stop?.abort(); return refresh().catch(() => {}); }, stop() { stopped = true; clearInterval(timer); }};
  }

  return {request, send, start};
});
