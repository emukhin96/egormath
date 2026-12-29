// Чистые функции викторины: текст с формулами, рисунки, черновик вопроса.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const js = name => require(path.join(__dirname, '../public_html/static/js/quiz', name));
const T = js('text.js'), D = js('draw.js'), Draft = js('draft.js');

test('формула рисуется, текст экранируется', () => {
  assert.match(T.render('$\\frac{3}{8}$'), /class="katex"/);
  assert.equal(T.render('<b>'), '&#60;b&#62;');
  assert.equal(T.render('5\\$'), '5$');
  assert.equal(T.render('a\nb'), 'a<br>b');
  assert.equal(T.render(null), '');
});

test('десятичная запятая в формуле без пробела', () => {
  assert.ok(!T.render('$1,5$').includes('mspace'));
  assert.ok(!T.render('$1,2,3$').includes('mspace'));
  assert.ok(T.render('$f(x, y)$').includes('mspace'));
});

test('ошибочная формула остаётся текстом и попадает в список', () => {
  assert.deepEqual(T.badFormulas('$\\frac{1$'), ['$\\frac{1$']);
  assert.deepEqual(T.badFormulas('$x$ и 5\\$ и $\\frac{1}{2}$'), []);
  assert.equal(T.render('$\\frac{1$'), '$\\frac{1$');
});

test('знак доллара без пары виден как ошибка', () => {
  assert.deepEqual(T.badFormulas('Цена $x'), ['$x']);
  assert.deepEqual(T.badFormulas('$$'), ['$$']);
  assert.deepEqual(T.badFormulas('Цена 5\\$'), []);
});

test('формула не может вставить ссылку или разметку', () => {
  const html = T.render('$\\href{javascript:alert(1)}{x}$') + T.render('$\\htmlClass{evil}{x}$');
  assert.ok(!/href=|class="[^"]*evil/.test(html));
});

test('маска в типах: своя, собранная из ответа и никакой', () => {
  const word = {...Draft.blank('word'), word: ' Пифагор '};
  assert.equal(Draft.maskText(word), '{{word: Пифагор}}');
  assert.equal(Draft.maskText(Draft.blank('word')), '');
  assert.equal(Draft.maskText({...word, masked: true, mask: 'Это {{word: он}}'}), 'Это {{word: он}}');
  const list = {...Draft.blank('list'), items: ['а', '', 'б', '', '', '']};
  assert.equal(Draft.maskText(list), '');
  assert.equal(Draft.maskText({...list, item: 2}), '{{choice: а|*б}}');
  assert.deepEqual(Draft.payload({...list, item: 2}).data, {options: ['а', 'б'], answer: 1, mask: ''});
  const num = {...Draft.blank('num'), number: '12', mask: '{{number: 5}}'};
  assert.equal(Draft.maskText(num), '');
  assert.deepEqual(Draft.payload(num).data, {answer: '12', mask: ''});
  assert.equal(Draft.payload({...num, masked: true}).data.mask, '{{number: 5}}');
  assert.equal(Draft.preview(num).fields, undefined);
  assert.equal(Draft.preview({...num, masked: true}).fields, '');
});

test('формула под курсором', () => {
  const s = 'Угол $\\alpha$ и 5\\$ и $x$';
  assert.deepEqual(T.formulaAt(s, 8, 8), {from: 5, to: 13, tex: '\\alpha'});
  assert.deepEqual(T.formulaAt(s, 2, 4), {from: 2, to: 4, tex: ''});
  assert.deepEqual(T.formulaAt(s, 5, 5), {from: 5, to: 5, tex: ''});
});

test('число в записи автора', () => {
  for (const [s, v] of [['12,5', 12.5], ['1/2', .5], ['604 800', 604800], ['−3', -3], ['', null], ['1/0', null],
    ['1e5', null], ['abc', null]]) assert.equal(T.number(s), v, s);
  assert.equal(T.format(604800), '604 800');
  assert.equal(T.format(-1234.5678), '-1 234,568');
  assert.equal(T.plural(22, 'вопрос', 'вопроса', 'вопросов'), 'вопроса');
  assert.equal(T.plural(12, 'вопрос', 'вопроса', 'вопросов'), 'вопросов');
});

const at = {no: 4, total: 12};
const image = {url: '/img/a"b', width: 1200, height: 800};
const Q = {
  tf: {kind: 'tf', options: ['Верно', 'Неверно']}, one: {kind: 'one', options: ['$1$', '2', '3']},
  num: {kind: 'num'}, near: {kind: 'near'}, est: {kind: 'est', from: 0, to: 10, parts: 10, view: 'line'},
  err: {kind: 'err', options: ['$a=b$', '$2=1$']}, ctr: {kind: 'ctr', domain: 'n'},
  hint: {kind: 'hint', hints: ['Чётное', 'Квадрат'], hints_total: 2, price: 400},
  poll: {kind: 'poll', options: ['Да', 'Нет']},
};
for (const k in Q) Object.assign(Q[k], {text: 'Вопрос <i>', seconds: 20});

test('каждый тип рисуется на обоих экранах, с картинкой и без', () => {
  for (const [kind, q] of Object.entries(Q)) for (const pic of [null, image]) for (const draw of [D.screen, D.phone]) {
    const [cls, html] = draw({...q, image: pic}, at);
    assert.match(html, /4 из 12/, kind);
    assert.match(html, /Вопрос &#60;i&#62;/, kind);
    assert.ok(!/undefined|NaN|<i>/.test(html), kind + html);
    assert.equal(/\bwh\b/.test(cls), !!pic, kind);
    assert.equal(html.includes('src="/img/a&#34;b"'), !!pic, kind);
  }
});

test('широкая картинка стоит над вариантами, высокая рядом', () => {
  const place = (w, h) => D.screen({...Q.one, image: {...image, width: w, height: h}}, at)[1].match(/class="pb (\w*)"/)[1];
  assert.equal(place(3000, 1000), 'w');
  assert.equal(place(800, 1200), 'h');
  for (const view of ['line', 'glass']) assert.match(D.screen({...Q.est, view, image}, at)[1], /data-tick/, view);
});

test('стакан и шкала показывают деления и отметку', () => {
  const g = {from: 0, to: 1, parts: 4};
  assert.equal((D.glass(g).match(/data-tick/g) || []).length, 3);
  assert.ok(!D.glass(g).includes('knob'));
  assert.ok(D.glass(g, .5, {knob: true}).includes('knob'));
  assert.equal((D.ruler({from: -5, to: 5, parts: 10}).match(/data-tick/g) || []).length, 11);
  assert.match(D.ruler({from: -5, to: 5, parts: 10}), />-5</);
});

test('черновик: пустые варианты отброшены, верный остаётся верным', () => {
  const d = {...Draft.blank('one'), text: 'a', options: ['1', '', '3', ''], choice: 2};
  assert.deepEqual(Draft.payload(d).data, {options: ['1', '3'], answer: 1});
  assert.equal(Draft.payload({...d, choice: 1}).data.answer, null);
  assert.equal(Draft.payload({...d, choice: null}).data.answer, null);
});

test('черновик: вопрос после сохранения и открытия тот же', () => {
  const data = {
    tf: {answer: 1}, one: {options: ['1', '2'], answer: 0}, num: {answer: '1/2', mask: ''}, near: {answer: '5'},
    word: {answer: 'да|ага', mask: 'Ответ {{word: да}}'}, list: {options: ['a', 'b'], answer: 1, mask: ''},
    est: {answer: '3/8', label: '$\\frac{3}{8}$', from: '0', to: '1', parts: 4, view: 'glass'},
    err: {options: ['a', 'b', 'c'], answer: 2}, ctr: {condition: 'n > 5', domain: 'z'},
    hint: {hints: ['a', 'b'], answer: '36', mask: '{{number: 36}}'}, poll: {options: ['x', 'y', 'z']},
  };
  for (const kind in data) {
    const q = {kind, text: 'Т', seconds: 25, double: true, explanation: 'П', data: data[kind], image, problems: ['Х']};
    const d = Draft.open({...q, image: {...image, token: 'tok'}});
    assert.deepEqual(Draft.payload(d), {kind, text: 'Т', seconds: 25, double: kind !== 'poll', explanation: 'П',
      data: data[kind], image_token: 'tok'}, kind);
    assert.deepEqual(d.problems, ['Х']);
  }
});

test('черновик: смена типа меняет время, пока его не выбрал автор', () => {
  const d = Draft.blank('one');
  Draft.setKind(d, 'ctr');
  assert.equal(d.seconds, 60);
  d.seconds = 45; d.timed = true;
  Draft.setKind(d, 'tf');
  assert.equal(d.seconds, 45);
  assert.equal(d.kind, 'tf');
});

test('черновик: предпросмотр рисуется и у пустого вопроса', () => {
  for (const kind in Q) {
    const q = Draft.preview(Draft.blank(kind));
    for (const draw of [D.screen, D.phone]) assert.ok(!/undefined|NaN/.test(draw(q, at)[1]), kind);
  }
  const d = {...Draft.blank('hint'), hints: ['а', '', 'б', '', ''], double: true};
  assert.deepEqual([Draft.preview(d).hints, Draft.preview(d).price], [['а', 'б'], 800]);
  assert.equal(Draft.preview({...Draft.blank('est'), from: '5', to: '5'}).to > 5, true);
});

test('черновик: ошибки формул во всех видимых полях типа', () => {
  const d = {...Draft.blank('one'), text: 'ок', options: ['$\\frac{1$', '2', '', '']};
  assert.deepEqual(Draft.badFormulas(d), ['$\\frac{1$']);
  Draft.setKind(d, 'num');
  assert.deepEqual(Draft.badFormulas(d), []);
  assert.deepEqual(Draft.badFormulas({...Draft.blank('est'), label: '$\\sqrt{$'}), ['$\\sqrt{$']);
});

const V = js('view.js'), makeClock = js('clock.js'), makeNet = js('net.js');

test('часы: телефон отстаёт на 10 минут', () => {
  const real = {t: 1_000_000_000}, phone = () => real.t - 600_000, clock = makeClock(phone);
  const ask = (there, back) => {
    const sent = phone(); real.t += there; const server = real.t; real.t += back;
    clock.sync(server, sent, phone());
  };
  ask(900, 100);
  ask(50, 50);
  assert.ok(Math.abs(clock.now() - real.t) < 50, String(clock.now() - real.t));
  // Медленный ответ не портит поправку
  ask(2000, 10);
  assert.ok(Math.abs(clock.now() - real.t) < 50);
});

test('часы: на телефоне перевели время посреди игры', () => {
  const real = {t: 1_000_000_000}, shift = {ms: 0}, phone = () => real.t + shift.ms, clock = makeClock(phone);
  const ask = () => { const sent = phone(); real.t += 60; const server = real.t; real.t += 60; clock.sync(server, sent, phone()); };
  real.t += 10; clock.sync(real.t, phone() - 10, phone());
  shift.ms = 3_600_000;
  ask();
  assert.ok(Math.abs(clock.now() - real.t) < 50);
});

const online = async (t, reply, body) => {
  const before = globalThis.fetch;
  globalThis.fetch = reply;
  t.after(() => { globalThis.fetch = before; });
  return body();
};
const response = data => ({redirected: false, status: 200, json: async () => data});

test('S102: отправка повторяется после обрыва и прекращается в срок', async t => {
  const clock = makeClock(() => Date.now()), net = makeNet(clock, null);
  let tries = 0, retries = 0;
  await online(t, async () => { if (++tries < 3) throw new Error('нет сети'); return response({result: 'accepted'}); }, async () => {
    assert.deepEqual(await net.send('/x', {}, {pause: 5, onRetry: () => retries++}), {result: 'accepted'});
    assert.deepEqual([tries, retries], [3, 2]);
    tries = -1e9;
    const start = Date.now();
    assert.equal(await net.send('/x', {}, {pause: 5, until: Date.now() + 60}), null);
    assert.ok(Date.now() - start < 1000);
  });
});

test('связь: два неудачных запроса подряд — нет связи, потом есть', async t => {
  const clock = makeClock(() => Date.now()), seen = [];
  let broken = false;
  const net = makeNet(clock, {watch: () => ({changed: async () => true, ack() {}})});
  await online(t, async () => { if (broken) throw new Error('нет сети'); return response({phase: 'lobby'}); }, async () => {
    const link = net.start({liveUrl: '', stateUrl: () => '/s', onState() {}, onOffline: is => seen.push(is)});
    await link.refresh();
    broken = true;
    await link.refresh();
    assert.ok(!seen.includes(true));
    await link.refresh();
    assert.equal(seen.at(-1), true);
    broken = false;
    await link.refresh();
    assert.equal(seen.at(-1), false);
    link.stop();
  });
});

test('вопрос не виден раньше opens_at', () => {
  const box = {querySelectorAll: () => [], style: {setProperty() { throw new Error('таймер пошёл раньше'); }}};
  const state = {phase: 'question', opens_at: 5, closes_at: 100};
  assert.equal(V.waiting(state), true);
  V.tick(box, state);
  assert.equal(V.waiting({...state, opens_at: 0}), false);
  assert.equal(V.waiting({...state, phase: 'table'}), false);
});

test('ответы словами', () => {
  assert.equal(V.given({kind: 'num'}, '25/2'), '12,5');
  assert.equal(V.given({kind: 'ctr'}, 40), '40');
  assert.equal(V.given({kind: 'err', options: ['a', 'b']}, 1), 'строка 2');
  assert.equal(V.right({kind: 'num'}, {answer: 1 / 3, written: '1/3'}), '1/3');
  assert.equal(V.right({kind: 'num'}, {answer: 12.5, written: '12.5'}), '12,5');
  assert.equal(V.right({kind: 'near'}, {answer: 604800, written: '604800'}), '604 800');
  assert.equal(V.points(1021), '1 021 очко');
});

const {swapNumbers} = require(path.join(__dirname, '../public_html/static/js/number_swap.js'));

test('подмена: одинаковые числа одинаково, степени и точки остаются', () => {
  const out = swapNumbers('Из $17$ и 17 вычли $x^2$, A1 и 0,25');
  const [, a, b, c] = out.match(/^Из \$(\d+)\$ и (\d+) вычли \$x\^2\$, A1 и (0,\d+)$/);
  assert.notEqual(a, '17');
  assert.equal(a, b);
  assert.notEqual(c, '0,25');
});

const guard = () => {
  const {absence} = js('guard.js')({}), told = [], page = {active: 1, hidden: false, blurred: false, t: 0};
  const check = absence({active: () => page.active, hidden: () => page.hidden, blurred: () => page.blurred, onLeave: no => told.push(no), now: () => page.t});
  return {told, page, at(t, more = {}) { Object.assign(page, more, {t}); return check(); }};
};

test('S147 S148: уход короче секунды не считается, дольше — один раз', () => {
  const g = guard();
  g.at(0); g.at(100, {hidden: true}); g.at(1000); g.at(1050, {hidden: false});
  assert.deepEqual(g.told, []);
  g.at(2000, {hidden: true}); g.at(2900);
  assert.deepEqual(g.told, []);
  g.at(3000); g.at(4500); g.at(9000);
  assert.deepEqual(g.told, [1]);
  g.at(9100, {hidden: false}); g.at(9200, {blurred: true}); g.at(10300);
  assert.deepEqual(g.told, [1, 1]);
});

test('телефон заснул и не проверял: уход виден по возвращении', () => {
  const g = guard();
  g.at(0); g.at(100, {hidden: true});
  // Вернулись: сначала проверка, потом снова на странице
  g.at(30000, {hidden: false});
  assert.deepEqual(g.told, [1]);
});

test('скрытая до вопроса страница — не уход, соседнее окно — уход с открытия вопроса', () => {
  const g = guard();
  g.at(0, {active: 0, hidden: true}); g.at(5000, {active: 1}); g.at(9000); g.at(9100, {hidden: false}); g.at(12000);
  assert.deepEqual(g.told, []);
  const other = guard();
  other.at(0, {active: 0, blurred: true}); other.at(60000, {active: 2}); other.at(60900);
  assert.deepEqual(other.told, []);
  other.at(61000);
  assert.deepEqual(other.told, [2]);
});

test('S155: после ответа уходить можно', () => {
  const g = guard();
  g.at(0); g.at(100, {hidden: true}); g.at(500, {active: 0}); g.at(5000);
  assert.deepEqual(g.told, []);
});
