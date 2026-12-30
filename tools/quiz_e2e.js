// Сквозная проверка викторин в настоящем браузере. Запуск из корня проекта:
//   node tools/quiz_e2e.js [--part editor|play|game|mask|fit] [--shots каталог]
// Нужен Playwright. Сервер, база и media — свои, во временном каталоге.
const {test, before, after} = require('node:test');
const assert = require('node:assert/strict');
const {spawn, execFileSync} = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const {chromium} = require('playwright');

const arg = name => { const i = process.argv.indexOf(name); return i < 0 ? null : process.argv[i + 1]; };
const part = arg('--part'), shots = arg('--shots');
const site = path.join(__dirname, '../public_html'), port = +process.env.QUIZ_PORT || 8765, base = `http://game.localhost:${port}`;
const venv = path.join(__dirname, '../venv/bin/python');
const python = fs.existsSync(venv) ? venv : 'python3';
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'quiz-e2e-'));
let server, browser;

// PNG одного цвета нужного размера: рисунок не важен, важны пропорции
function png(width, height) {
  const crc = data => {
    let c = ~0;
    for (const byte of data) { c ^= byte; for (let k = 0; k < 8; k++) c = c & 1 ? c >>> 1 ^ 0xedb88320 : c >>> 1; }
    const out = Buffer.alloc(4); out.writeUInt32BE(~c >>> 0); return out;
  };
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]), size = Buffer.alloc(4);
    size.writeUInt32BE(data.length);
    return Buffer.concat([size, body, crc(body)]);
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(width, 0); head.writeUInt32BE(height, 4); head[8] = 8;
  const rows = Buffer.alloc((width + 1) * height, 0xcc);
  for (let y = 0; y < height; y++) rows[y * (width + 1)] = 0;
  return Buffer.concat([Buffer.from('89504e470d0a1a0a', 'hex'), chunk('IHDR', head), chunk('IDAT', zlib.deflateSync(rows)), chunk('IEND', Buffer.alloc(0))]);
}

before(async () => {
  fs.writeFileSync(path.join(temp, 'quiz_e2e_settings.py'), `from core.settings import *
MEDIA_ROOT = ${JSON.stringify(path.join(temp, 'media'))}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
QUIZ_ENABLED, QUIZ_HOSTS, ALLOWED_HOSTS = True, ['game.localhost'], ['game.localhost', 'localhost']
`);
  const env = {...process.env, PYTHONPATH: temp, DJANGO_SETTINGS_MODULE: 'quiz_e2e_settings'};
  const hash = execFileSync(python, ['-c', 'import django; django.setup(); from django.contrib.auth.hashers import make_password; print(make_password("pass"))'], {cwd: site, env}).toString().trim();
  fs.writeFileSync(path.join(temp, 'users.json'), JSON.stringify([
    {model: 'auth.user', pk: 1, fields: {username: 'egor', password: hash, is_superuser: true}}]));
  server = spawn(python, ['manage.py', 'testserver', path.join(temp, 'users.json'), '--addrport', String(port), '--noinput'], {cwd: site, env, detached: true, stdio: ['ignore', fs.openSync(path.join(temp, 'server.log'), 'w'), 'ignore']});
  const healthy = () => fetch(`http://127.0.0.1:${port}/healthz`).then(() => true, () => false);
  for (let i = 0; !await healthy(); i++) {
    if (i > 240) throw new Error('сервер не поднялся: ' + fs.readFileSync(path.join(temp, 'server.log')));
    await new Promise(r => setTimeout(r, 250));
  }
  browser = await chromium.launch();
});
after(async () => {
  await browser?.close();
  if (server) try { process.kill(-server.pid); } catch { /* уже остановлен */ }
  fs.rmSync(temp, {recursive: true, force: true});
});

async function host(size = {width: 1440, height: 1000}) {
  const context = await browser.newContext({viewport: size, locale: 'ru', deviceScaleFactor: shots ? 2 : 1});
  const page = await context.newPage();
  page.errors = [];
  page.on('pageerror', e => page.errors.push(String(e)));
  page.setDefaultTimeout(8000);
  await page.goto(base + '/');
  await page.getByLabel('Логин').fill('egor');
  await page.getByLabel('Пароль').fill('pass');
  await page.getByRole('button', {name: 'Войти'}).click();
  await page.getByRole('heading', {name: 'Наборы'}).waitFor();
  return page;
}
const shot = (page, name) => shots && page.screenshot({path: path.join(shots, name + '.png'), fullPage: true});
const button = (page, name) => page.getByRole('button', {name, exact: true});
const save = page => button(page, 'Сохранить').click();
const status = (page, text) => page.locator('#status').filter({hasText: text}).waitFor();
async function newSet(page, title) {
  await page.goto(base + '/');
  await button(page, 'Создать').click();
  await page.getByLabel('Название').fill(title);
  await button(page, 'Добавить вопрос').click();
}
async function simple(page, title) {
  await newSet(page, title);
  await page.getByRole('textbox', {name: 'Вопрос', exact: true}).fill('Число 1 простое');
  await button(page, 'Верно или неверно').click();
  await button(page, 'Неверно').click();
}
const text = page => page.getByRole('textbox', {name: 'Вопрос', exact: true});
const pick = (page, i) => page.locator('#form input[type=radio]').nth(i).check();
const file = (name, buffer, mimeType = 'image/png') => ({name, mimeType, buffer});
const choose = (page, f) => page.locator('#picture input').setInputFiles(f);

if (!part || part === 'editor') {
  test('время вопроса вводят с клавиатуры', async () => {
    const page = await host();
    await simple(page, 'Своё время');
    const time = page.getByLabel('Время');
    await time.fill('400');
    await button(page, 'Сохранить').click();
    await page.getByText('Время от 5 до 300 секунд').first().waitFor();
    await time.fill('75');
    await page.getByText('Верно или неверно, 75 с').waitFor();
    assert.equal(await page.getByText('Время от 5 до 300 секунд').count(), 0);
    await button(page, 'Сохранить').click();
    await button(page, 'Запустить').waitFor();
    await page.reload();
    assert.equal(await time.inputValue(), '75');
    await shot(page, 'editor-time');
  });

  test('S8 S11: набор из девяти типов', async () => {
    const page = await host();
    await newSet(page, 'Счёт с ловушками');
    const fill = async (label, value) => page.getByLabel(label, {exact: true}).fill(value);
    const next = async (kind, question) => {
      await button(page, 'Добавить вопрос').click();
      await button(page, kind).click();
      await text(page).fill(question);
    };
    await text(page).fill('Чему равно $\\frac{1}{2}+\\frac{1}{3}$?');
    for (const [i, v] of ['$\\frac{2}{5}$', '$\\frac{5}{6}$', '$\\frac{1}{6}$'].entries()) await fill('Вариант ' + 'АБВ'[i], v);
    await pick(page, 1);
    assert.equal(await page.locator('.scr .an .katex').count(), 3);
    assert.equal(await page.locator('.ph .an .katex').count(), 3);
    await shot(page, 'one');
    await next('Верно или неверно', 'Число 1 простое');
    await button(page, 'Неверно').click();
    await next('Число', 'Сколько стоит мяч?');
    await fill('Верный ответ', '12,5');
    await next('Ближе всех', 'Сколько секунд в неделе?');
    await fill('Верный ответ', '604 800');
    await next('Прикидка', 'Налейте $\\frac{3}{8}$ стакана');
    await button(page, 'Стакан').click();
    await fill('Конец шкалы', '1');
    await fill('Точное значение', '3/8');
    assert.equal(await page.locator('.scr svg [data-tick]').count(), 3);
    await shot(page, 'estimate');
    await choose(page, file('glass.png', png(900, 600)));
    await page.locator('.ph img').waitFor();
    await shot(page, 'estimate-picture');
    await button(page, 'Ползунок').click();
    await shot(page, 'estimate-picture-line');
    await button(page, 'Стакан').click();
    await next('Опрос', 'Какую тему повторить?');
    await fill('Вариант А', 'Проценты'); await fill('Вариант Б', 'Площади');
    await next('Где ошибка', 'В какой строке первая ошибка?');
    await fill('Строка 1', '$a=b$'); await fill('Строка 2', '$2=1$');
    await pick(page, 1);
    await next('Контрпример', 'При любом $n$ число $n^2+n+41$ простое');
    await page.getByLabel('Число n подходит, если').fill('не простое(n^2+n+41)');
    await page.getByText('Подходят 40; 41; 44; 49; 56 и другие').waitFor();
    await shot(page, 'counterexample');
    await next('Подсказки', 'Какое число задумано?');
    await fill('Подсказка 1', 'Оно двузначное'); await fill('Подсказка 2', 'Это точный квадрат');
    await fill('Верный ответ', '36');
    await save(page);
    await button(page, 'Запустить').waitFor();
    assert.equal(await page.locator('#list .err').count(), 0);
    await page.reload();
    assert.equal(await page.locator('#list li').count(), 9);
    await page.locator('#list button').nth(4).click();
    assert.equal(await page.getByLabel('Точное значение').inputValue(), '3/8');
    assert.equal(await page.getByLabel('Частей').inputValue(), '4');
    await page.goto(base + '/');
    await page.getByText('9 вопросов').waitFor();
    await shot(page, 'sets');
    assert.deepEqual(page.errors, []);
  });

  test('S13 S14: ошибки отмечены, правка убирает отметку', async () => {
    const page = await host();
    await simple(page, 'С ошибкой');
    await button(page, 'Добавить вопрос').click();
    await text(page).fill('Формула $\\frac{1$');
    await page.getByText('Формула не читается: $\\frac{1$').waitFor();
    await save(page);
    await page.getByText('Исправьте 1 вопрос').waitFor();
    await page.locator('#list').getByText('Исправьте формулу').waitFor();
    await shot(page, 'errors');
    await page.reload();
    assert.equal(await text(page).inputValue(), 'Формула $\\frac{1$');
    await button(page, 'Удалить вопрос').click();
    await button(page, 'Вернуть').click();
    await button(page, 'Удалить вопрос').click();
    await save(page);
    await button(page, 'Запустить').waitFor();
    await text(page).fill('');
    await save(page);
    await page.locator('#list').getByText('Напишите вопрос').waitFor();
    assert.equal(await button(page, 'Запустить').count(), 0);
  });

  test('S15 S16: сохранение без связи оставляет текст', async () => {
    const page = await host();
    await simple(page, 'Без связи');
    await page.context().setOffline(true);
    await save(page);
    await page.getByText('Нет связи. Не закрывайте окно').waitFor();
    await status(page, 'Не сохранён');
    await shot(page, 'offline');
    await page.context().setOffline(false);
    await save(page);
    await status(page, /Сохранён \d\d:\d\d/);
    await text(page).fill('Новый текст');
    await page.context().setOffline(true);
    await save(page);
    await page.getByText('Нет связи. Не закрывайте окно').waitFor();
    assert.equal(await text(page).inputValue(), 'Новый текст');
    await page.context().setOffline(false);
  });

  test('ответ сервера потерян: повтор не выглядит правкой в другом окне', async () => {
    const page = await host();
    await simple(page, 'Потерянный ответ');
    const cookie = (await page.context().cookies()).map(c => `${c.name}=${c.value}`).join('; ');
    let lost = false, sent = 0;
    await page.route('**/save/', async route => {
      if (lost) return route.continue();
      lost = true;
      // Запрос доходит до сервера мимо браузера, ответа окно не видит
      await new Promise((ok, no) => http.request({host: '127.0.0.1', port, method: 'POST', path: new URL(route.request().url()).pathname,
        headers: {...route.request().headers(), host: `game.localhost:${port}`, cookie}}, r => { sent = r.statusCode; r.resume().on('end', ok); })
        .on('error', no).end(route.request().postData()));
      await route.abort();
    });
    await save(page);
    await page.getByText('Нет связи').waitFor();
    assert.equal(sent, 200);
    await save(page);
    await status(page, /Сохранён/);
  });

  test('S17 S18: правка в двух окнах', async () => {
    const page = await host();
    await simple(page, 'Два окна');
    await save(page);
    await status(page, /Сохранён/);
    const second = await page.context().newPage();
    await second.goto(page.url());
    await text(second).fill('Из второго окна');
    await save(second);
    await status(second, /Сохранён/);
    await text(page).fill('Из первого окна');
    await save(page);
    const dialog = page.getByRole('dialog');
    await dialog.getByText('Набор изменён в другом окне').waitFor();
    await shot(page, 'conflict');
    await button(dialog, 'Сохранить мои как копию').click();
    await page.waitForURL(url => url.href !== second.url() && /sets\/\d+\/$/.test(url.href));
    assert.equal(await page.getByLabel('Название').inputValue(), 'Два окна копия');
    assert.equal(await text(page).inputValue(), 'Из первого окна');
  });

  test('вход устарел во время правки: текст остаётся, после входа сохраняется', async () => {
    const page = await host();
    await simple(page, 'Долгая правка');
    const cookies = await page.context().cookies();
    await page.context().clearCookies({name: 'sessionid'});
    await save(page);
    await page.getByText('Вход устарел').waitFor();
    await page.context().addCookies(cookies);
    await save(page);
    await status(page, /Сохранён/);
  });

  test('формула вставляется и правится в окне MathLive', async () => {
    const page = await host();
    await newSet(page, 'Формулы');
    await text(page).fill('Чему равно $x^2$?');
    await text(page).evaluate(e => e.setSelectionRange(13, 13));
    await button(page, 'Формула').click();
    const math = page.locator('math-field');
    await math.waitFor();
    assert.equal(await math.evaluate(e => e.value), 'x^2');
    await math.evaluate(e => { e.value = '\\frac{3}{8}'; });
    await shot(page, 'formula');
    await button(page, 'Вставить').click();
    assert.equal(await text(page).inputValue(), 'Чему равно $\\frac{3}{8}$?');
    assert.equal(await page.locator('.scr .katex').count(), 1);
    await page.getByLabel('Вариант А', {exact: true}).focus();
    await button(page, 'Формула').click();
    await math.waitFor();
    await math.pressSequentially('1/2');
    await button(page, 'Вставить').click();
    assert.equal(await page.getByLabel('Вариант А', {exact: true}).inputValue(), '$\\frac12$');
  });

  test('формула попадает туда, откуда её открыли', async () => {
    const page = await host();
    await newSet(page, 'Место формулы');
    const option = page.getByLabel('Вариант А', {exact: true});
    await option.fill('Один длинный вариант ответа');
    await text(page).fill('Чему равно $x^2$?');
    await text(page).evaluate(e => e.setSelectionRange(13, 13));
    await button(page, 'Формула').click();
    const math = page.locator('math-field');
    await math.waitFor();
    assert.equal(await text(page).evaluate(e => e.readOnly), true);
    await option.click();
    await math.evaluate(e => { e.value = 'y'; });
    await button(page, 'Вставить').click();
    assert.equal(await option.inputValue(), 'Один длинный вариант ответа');
    assert.equal(await text(page).inputValue(), 'Чему равно $y$?');
    assert.equal(await text(page).evaluate(e => e.readOnly), false);
  });

  test('копия из окна ждёт картинку, вход для условия устарел без разметки', async () => {
    const page = await host();
    await simple(page, 'Копия с картинкой');
    await save(page);
    await status(page, /Сохранён/);
    const second = await page.context().newPage();
    await second.goto(page.url());
    await text(second).fill('Другое');
    await save(second);
    await status(second, /Сохранён/);
    await text(page).fill('Моё');
    await page.route('**/save/', async route => { await new Promise(r => setTimeout(r, 400)); await route.continue(); });
    await page.route('**/img/', async route => { await new Promise(r => setTimeout(r, 1500)); await route.continue(); }, {times: 1});
    await save(page);
    await choose(page, file('late.png', png(800, 600)));
    await button(page, 'Сохранить мои как копию').click();
    await page.waitForFunction(() => document.querySelector('#title')?.value === 'Копия с картинкой копия');
    await page.locator('.scr img').waitFor();
    await button(page, 'Контрпример').click();
    await page.context().clearCookies({name: 'sessionid'});
    await page.getByLabel('Число n подходит, если').fill('n > 5');
    await page.locator('#found').getByText('Условие не проверено').waitFor();
    assert.ok(!(await page.locator('#found').innerText()).includes('<'));
  });

  test('S111 S112 S113 S117 S121: картинка загружается, заменяется, убирается', async () => {
    const page = await host();
    await simple(page, 'Картинки');
    let hold;
    const held = new Promise(ok => { hold = ok; });
    await page.route('**/img/', async route => { await held; await route.continue().catch(() => {}); }, {times: 1});
    await choose(page, file('first.png', png(900, 600)));
    await page.getByText('first.png').waitFor();
    await page.locator('progress').waitFor();
    await shot(page, 'uploading');
    await choose(page, file('second.png', png(1200, 400)));
    hold();
    await page.locator('.scr img').waitFor();
    const ratio = s => page.locator(s).evaluate(e => e.clientWidth / e.clientHeight);
    await page.waitForFunction(() => document.querySelector('.scr img').naturalWidth === 1200);
    for (const s of ['.scr img', '.ph img']) assert.ok(Math.abs(await ratio(s) - 3) < .05, s);
    await shot(page, 'picture');
    await choose(page, file('third.png', png(300, 500)));
    await page.waitForFunction(() => document.querySelector('.scr img').naturalWidth === 300);
    await page.getByText('Картинка мелкая').waitFor();
    await save(page);
    await status(page, /Сохранён/);
    await page.reload();
    await page.locator('.ph img').waitFor();
    await button(page, 'Убрать картинку').click();
    assert.equal(await page.locator('.scr img').count(), 0);
  });

  test('S114 S115 S116: неподходящий файл', async () => {
    const page = await host();
    await simple(page, 'Не картинка');
    const refusal = page.getByText('Подходят PNG, JPG и WebP до 10 МБ');
    await choose(page, file('a.svg', Buffer.from('<svg/>'), 'image/svg+xml'));
    await refusal.waitFor();
    await choose(page, file('a.png', Buffer.from('не картинка')));
    await refusal.waitFor();
    assert.equal(await page.locator('.scr img').count(), 0);
    await page.route('**/img/', async route => { await new Promise(r => setTimeout(r, 600)); await route.continue(); }, {times: 1});
    await choose(page, file('good.png', png(800, 600)));
    await choose(page, file('b.gif', Buffer.from('GIF89a'), 'image/gif'));
    await refusal.waitFor();
    await page.locator('.scr img').waitFor();
    await choose(page, file('b.gif', Buffer.from('GIF89a'), 'image/gif'));
    await refusal.waitFor();
    assert.equal(await page.locator('.scr img').count(), 1);
  });

  test('S119: обрыв загрузки, S123: сохранение ждёт картинку', async () => {
    const page = await host();
    await simple(page, 'Обрыв');
    await page.route('**/img/', route => route.abort(), {times: 1});
    await choose(page, file('a.png', png(800, 600)));
    await page.getByText('Картинка не загрузилась. Выберите файл ещё раз.').waitFor();
    await page.route('**/img/', async route => { await new Promise(r => setTimeout(r, 700)); await route.continue(); }, {times: 1});
    await choose(page, file('a.png', png(800, 600)));
    await save(page);
    await status(page, /Сохранён/);
    await page.reload();
    await page.locator('.scr img').waitFor();
  });

  test('из буфера с текстом и картинкой берётся текст', async () => {
    const page = await host();
    await simple(page, 'Таблица');
    const stopped = await page.evaluate(() => {
      const data = new DataTransfer();
      data.items.add('12', 'text/plain');
      data.items.add(new File(['x'], 'image.png', {type: 'image/png'}));
      const e = new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true});
      document.querySelector('[data-f=text]').dispatchEvent(e);
      return e.defaultPrevented;
    });
    assert.equal(stopped, false);
    assert.equal(await page.locator('progress').count(), 0);
  });

  test('картинка из буфера обмена', async () => {
    const page = await host();
    await simple(page, 'Буфер');
    await page.evaluate(bytes => {
      const data = new DataTransfer();
      data.items.add(new File([new Uint8Array(bytes)], 'image.png', {type: 'image/png'}));
      document.querySelector('[data-f=text]').dispatchEvent(new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true}));
    }, [...png(700, 700)]);
    await page.locator('.ph img').waitFor();
  });

  test('S9 S21: копия и удаление', async () => {
    const page = await host();
    await simple(page, 'Лишний');
    await button(page, 'Копировать набор').click();
    await page.waitForFunction(() => document.querySelector('#title')?.value === 'Лишний копия');
    await button(page, 'Удалить набор').click();
    await page.getByText('Удалить набор «Лишний копия»?').waitFor();
    await shot(page, 'delete');
    await button(page, 'Удалить').click();
    await page.getByRole('heading', {name: 'Наборы'}).waitFor();
    assert.equal(await page.getByText('Лишний копия').count(), 0);
    await page.getByText('Лишний').waitFor();
  });

  test('узкий экран: ничего не шире окна', async () => {
    const page = await host({width: 390, height: 800});
    await newSet(page, 'Телефон');
    for (const name of ['Один вариант', 'Верно или неверно', 'Прикидка', 'Где ошибка', 'Контрпример', 'Подсказки']) {
      await button(page, name).click();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name);
    }
    await shot(page, 'narrow');
  });
}

/* --- Игра --- */

const Q = {
  tf: {kind: 'tf', text: 'Число 1 простое', data: {answer: 1}},
  one: {kind: 'one', text: 'Сторону квадрата увеличили в 3 раза. Во сколько раз выросла площадь?', data: {options: ['3', '6', '9', '27'], answer: 2}},
  num: {kind: 'num', text: 'Сколько стоит мяч?', data: {answer: '12,5'}},
  near: {kind: 'near', text: 'Сколько секунд в неделе?', data: {answer: '604800'}},
  poll: {kind: 'poll', text: 'Какую тему повторить?', data: {options: ['Проценты', 'Площади']}},
  est: {kind: 'est', text: 'Налейте $\\frac{3}{8}$ стакана', data: {answer: '3/8', label: '$\\frac{3}{8}$', from: '0', to: '1', parts: 4, view: 'glass'}},
  err: {kind: 'err', text: 'В какой строке первая ошибка?', data: {options: ['$a=b$', '$a^2=ab$', '$a+b=b$'], answer: 2}},
  ctr: {kind: 'ctr', text: 'При любом $n$ число $n^2+n+41$ простое', data: {condition: 'не простое(n^2+n+41)', domain: 'n'}},
  hint: {kind: 'hint', text: 'Какое число задумано?', data: {hints: ['Оно двузначное', 'Это точный квадрат', 'Сумма цифр 9', 'Оно чётное'], answer: '36'}},
};

/* Набор сразу через сервер, запуск — кнопками */
async function launch(page, questions, title) {
  const status = await page.evaluate(async body => (await fetch('/sets/new/', {method: 'POST', body: JSON.stringify(body), headers: {
    'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value}})).status,
  {title, questions: questions.map(q => ({seconds: 60, double: false, explanation: 'Пояснение', ...q}))});
  assert.equal(status, 200);
  await page.goto(base + '/');
  await page.locator('.sets li').filter({hasText: title + ' копия'}).getByRole('button', {name: 'Запустить'}).click();
  await page.getByLabel('За точность').check();
  await button(page, 'Создать').last().click();
  await page.getByText('0 из 30').waitFor();
  const link = page.locator('.panel .mid').first();
  return (await link.textContent()).split('/')[1];
}
async function phone(code, name, size = {width: 390, height: 844}) {
  const context = await browser.newContext({viewport: size, locale: 'ru', hasTouch: true, isMobile: true, deviceScaleFactor: shots ? 2 : 1});
  const page = await context.newPage();
  page.errors = [];
  page.on('pageerror', e => page.errors.push(String(e)));
  page.setDefaultTimeout(8000);
  await page.goto(`${base}/${code.toLowerCase()}`);
  if (name) {
    await page.getByLabel('Ваше имя').fill(name);
    await button(page, 'Войти').click();
    await page.getByText('Ждём начала').waitFor();
  }
  return page;
}
const see = (page, value) => page.getByText(value, {exact: true}).first().waitFor();
const fits = async page => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector('#view').scrollWidth <= innerWidth), 'есть горизонтальная прокрутка');
const number = async (page, value) => { await page.getByLabel('Ответ').fill(value); await button(page, 'Ответить').click(); };
const close = pages => Promise.all(pages.map(async page => { assert.deepEqual(page.errors, []); await page.context().close(); }));

if (!part || part === 'play') {
  test('ввод числа с телефона: своя клавиатура ничего не закрывает', async () => {
    const long = 'Поезд проехал 240 км за 3 часа, потом ещё 100 км за 2 часа. Найдите среднюю скорость поезда на всём пути в км/ч';
    const panel = await host(), code = await launch(panel, [{...Q.num, text: long, data: {...Q.num.data, answer: '-1/2'}}, Q.near, Q.ctr, Q.hint, {kind: 'word', text: 'Чья это теорема?', data: {answer: 'Пифагор'}}, {kind: 'mask', text: 'Найдите корень', data: {answer: '', mask: '$x=$ {{number: 1/2}}'}}], 'Клавиатура');
    // Подменяем только размер видимой части: настоящую клавиатуру Chromium здесь не показывает
    const anna = await phone(code, 'Аня', {width: 375, height: 548}), lev = await phone(code, 'Лев', {width: 360, height: 640});
    const key = async (page, ...keys) => { for (const k of keys) await page.locator(`[data-key="${k}"]`).tap(); };
    const inside = async (page, ...selectors) => {
      const bad = await page.evaluate(all => all.filter(s => { const r = document.querySelector(s).getBoundingClientRect(); return r.top < -1 || r.bottom > innerHeight + 1; }), selectors);
      assert.deepEqual(bad, []);
    };
    const next = async () => { await button(panel, 'Дальше').click(); await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click(); };
    await button(panel, 'Начать').click();
    for (const page of [anna, lev]) {
      await page.locator('.pad').waitFor();
      await inside(page, '.q', '#answer', '.pad', '.btn');
      assert.equal(await page.locator('#answer').getAttribute('inputmode'), 'none');
    }
    await key(anna, '−', '1', '3', '⌫', '/', '2');
    assert.equal(await anna.locator('#answer').inputValue(), '−1/2');
    await shot(anna, 'pad-num');
    await button(anna, 'Ответить').tap();
    await key(lev, '1', '2', ',', '5');
    await button(lev, 'Ответить').tap();
    await see(anna, 'Верный ответ только у вас');
    await see(lev, 'Неверно');
    await next();
    await anna.locator('.pad').waitFor();
    await inside(anna, '.q', '#answer', '.pad', '.btn');
    // Правка в середине: курсор остаётся там, куда его поставили
    await key(anna, '1', '2');
    await anna.locator('#answer').evaluate(el => el.setSelectionRange(1, 1));
    await key(anna, '5', '6');
    assert.equal(await anna.locator('#answer').inputValue(), '1562');
    await button(panel, 'Закрыть приём').click();
    await next();
    await lev.locator('.pad').waitFor();
    assert.equal(await lev.locator('.pad').innerText().then(t => /[\/,−]/.test(t)), false);
    await inside(lev, '.q', '#answer', '.pad', '.btn');
    await button(panel, 'Закрыть приём').click();
    await next();
    await lev.locator('.pad').waitFor();
    await inside(lev, '.q', '#answer', '.pad', '.btn');
    await shot(lev, 'pad-hint');
    await lev.setViewportSize({width: 740, height: 360});
    await inside(lev, '.q', '#answer', '.pad', '.btn');
    await shot(lev, 'pad-land');
    await lev.setViewportSize({width: 360, height: 640});
    await button(panel, 'Закрыть приём').click();
    await next();

    // Слово набирают на системной клавиатуре: экран сжимается до видимой части
    const cover = (page, h, top = 0) => page.evaluate(([h, top]) => {
      for (const [k, v] of [['height', h], ['offsetTop', top]]) Object.defineProperty(visualViewport, k, {configurable: true, value: v});
      visualViewport.dispatchEvent(new Event('resize'));
    }, [h, top]);
    await lev.locator('.mask-word').tap();
    await cover(lev, 340, 60);
    const seen = await lev.evaluate(() => ['.q', '.mask-word', '.btn'].map(s => { const r = document.querySelector(s).getBoundingClientRect(); return r.top >= 60 && r.bottom <= 400; }));
    assert.deepEqual(seen, [true, true, true]);
    await shot(lev, 'pad-word');
    await cover(lev, 640);
    assert.equal(await lev.locator('.typing').count(), 0);
    await button(panel, 'Закрыть приём').click();
    await next();
    await lev.locator('math-field').tap();
    await lev.waitForTimeout(700);
    await shot(lev, 'pad-mask');
    for (const [x, y] of [[72, 486], [216, 530], [72, 574], [144, 486]]) await lev.touchscreen.tap(x, y); // 4 9 , 5
    assert.equal(await lev.locator('math-field').evaluate(f => f.value.replace(/[{}]/g, '')), '49,5');
    await close([anna, lev]);
  });

  for (const size of [{width: 360, height: 640}, {width: 390, height: 844}]) {
    test(`телефон ${size.width}: вход, ответ, обрыв, возвращение`, async () => {
      const panel = await host(), code = await launch(panel, [Q.num, Q.one], 'Телефон ' + size.width);
      const anna = await phone(code, 'Аня', size), lev = await phone(code, null, size);
      await button(lev, 'Войти').click();
      await see(lev, 'Введите имя');
      await lev.getByLabel('Ваше имя').fill('аня ');
      await button(lev, 'Войти').click();
      await see(lev, 'Имя занято. Подойдёт, например, «аня К.»');
      await fits(lev);
      await lev.getByLabel('Ваше имя').fill('Лев');
      await lev.keyboard.press('Enter');
      await see(lev, 'Ждём начала');
      await see(anna, 'Вошли 2');
      await button(panel, 'Начать').click();
      await see(anna, '1 из 2');
      await anna.getByLabel('Ответ').waitFor();
      await shot(anna, `phone-number-${size.width}`);
      await number(anna, 'двенадцать');
      await see(anna, 'Введите число, например 12,5 или 1/2');
      // Набранное не сбивается, пока идёт таймер
      await anna.getByLabel('Ответ').fill('');
      await anna.getByLabel('Ответ').pressSequentially('12,5', {delay: 150});
      assert.equal(await anna.getByLabel('Ответ').inputValue(), '12,5');
      // Обрыв: телефон повторяет отправку сам
      await anna.context().setOffline(true);
      await button(anna, 'Ответить').click();
      await see(anna, 'Нет связи. Отправляем ещё раз…');
      await fits(anna);
      await anna.context().setOffline(false);
      await see(anna, 'Ответ принят');
      // Возвращение после перезагрузки: тот же вопрос
      await lev.reload();
      await number(lev, '1/2');
      await see(lev, 'Неверно');
      await see(lev, '12,5');
      await see(anna, 'Верный ответ только у вас');
      await shot(anna, `phone-right-${size.width}`);
      await button(panel, 'Дальше').click();
      await see(anna, '1-е место');
      await see(lev, 'Впереди Аня, 1 000 очков');
      await button(panel, 'Дальше').click();
      await button(anna, 'В 9').waitFor();
      await shot(anna, `phone-options-${size.width}`);
      await fits(anna);
      // Вторая вкладка вытесняет первую
      const second = await anna.context().newPage();
      await second.goto(anna.url());
      await see(anna, 'Игра открыта в другой вкладке');
      await button(second, 'В 9').click();
      await see(second, 'Ответ принят');
      await lev.context().setOffline(true);
      await see(lev, 'Нет связи. Проверьте интернет.');
      await lev.context().setOffline(false);
      await button(panel, 'Участники').click();
      await panel.getByRole('button', {name: 'Удалить: Лев'}).click();
      await button(panel, 'Удалить').last().click();
      await see(lev, 'Вас удалили из игры');
      await see(second, 'Верно');
      await close([panel, anna, lev]);
    });
  }
}

if (!part || part === 'game') {
  test('игра втроём: пять вопросов от сбора до пьедестала', async () => {
    const panel = await host(), code = await launch(panel, [Q.tf, Q.one, Q.num, Q.near, Q.poll], 'Счёт с ловушками');
    const popup = panel.context().waitForEvent('page');
    await panel.getByRole('link', {name: 'Общий экран'}).click();
    const screen = await popup;
    screen.errors = [];
    screen.on('pageerror', e => screen.errors.push(String(e)));
    await screen.setViewportSize({width: 1280, height: 720});
    await see(screen, `game.localhost:${port}/${code}`);
    const [anna, lev, mari] = await Promise.all(['Аня', 'Лев', 'Мариам'].map(name => phone(code, name)));
    await see(screen, 'Мариам');
    await panel.getByText('3 из 30').waitFor();
    await shot(screen, 'game-lobby-screen'); await shot(panel, 'game-lobby-host'); await shot(anna, 'game-lobby-phone');
    const row = name => panel.locator('.pl li').filter({hasText: name});

    // Вопрос появляется у всех одновременно
    await button(panel, 'Начать').click();
    const shown = await Promise.all([anna, lev, mari, screen].map(page => page.waitForFunction(() =>
      document.querySelector('[data-left]') && window.QuizClock.now(), null, {polling: 20}).then(h => h.jsonValue())));
    assert.ok(Math.max(...shown) - Math.min(...shown) < 300, 'разброс ' + (Math.max(...shown) - Math.min(...shown)));
    await shot(screen, 'game-tf-screen');
    await button(mari, 'Неверно').click();
    await row('Мариам').getByLabel('верно', {exact: true}).waitFor();
    await button(anna, 'Верно').click();
    await row('Аня').getByLabel('неверно', {exact: true}).waitFor();
    await shot(panel, 'game-tf-host');
    assert.equal(await screen.getByText('Пояснение').count(), 0);
    await button(lev, 'Верно').click();
    await see(mari, 'Верный ответ только у вас');
    await see(anna, 'Неверно');
    await see(screen, 'Неверно');
    await see(panel, 'Верно 1 из 3');
    await button(panel, 'Дальше').click();
    await see(anna, 'Впереди Мариам, 1 000 очков');
    await see(screen, 'Мариам');

    await button(panel, 'Дальше').click();
    await button(anna, 'В 9').click();
    await see(anna, 'Ответ принят');
    await button(lev, 'В 9').click();
    await see(lev, 'Ответ принят');
    await button(mari, 'А 3').click();
    await see(anna, '1-е место по скорости');
    await see(lev, '2-е место по скорости');
    await screen.waitForTimeout(700);
    await shot(screen, 'game-review-screen'); await shot(panel, 'game-review-host'); await shot(lev, 'game-review-phone');
    await button(panel, 'Дальше').click();
    await see(lev, '1-е место');
    await shot(screen, 'game-table-screen'); await shot(panel, 'game-table-host');

    await button(panel, 'Дальше').click();
    await number(anna, '12.5');
    await button(panel, 'Закрыть приём').click();
    await see(lev, 'Время вышло');
    await see(screen, 'Верно 1 из 3');
    await button(panel, 'Дальше').click();

    await button(panel, 'Дальше').click();
    await number(anna, '600000');
    await number(lev, '604800');
    await number(mari, '5');
    await see(anna, '+800');
    await see(lev, '+1000');
    await see(screen, '604 800');
    await button(panel, 'Дальше').click();

    await button(panel, 'Дальше').click();
    await see(anna, 'Без очков');
    await button(anna, 'А Проценты').click();
    await button(lev, 'Б Площади').click();
    await button(mari, 'Б Площади').click();
    await see(panel, 'Опрос');
    await button(panel, 'Дальше').click();
    await see(panel, 'Итоги');
    await see(anna, 'Верно 2 из 3');
    await see(anna, '1-е место');
    await screen.locator('.pod').getByText('Аня').waitFor();
    await shot(screen, 'game-podium'); await shot(anna, 'game-summary-phone'); await shot(panel, 'game-results-host');
    for (const page of [anna, lev, mari]) await fits(page);
    await close([screen, anna, lev, mari]);
    assert.deepEqual(panel.errors, []);
  });

  test('прикидка, ошибка, контрпример и подсказки тоже играются', async () => {
    const panel = await host(), code = await launch(panel, [Q.est, Q.err, Q.ctr, {...Q.hint, seconds: 20}], 'Редкие типы');
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name, {width: 360, height: 640})));
    await button(panel, 'Начать').click();
    const mark = anna.getByRole('slider', {name: 'Отметка'}), area = await (await mark.waitFor(), mark.boundingBox());
    assert.ok(await button(anna, 'Ответить').isDisabled());
    await anna.mouse.move(area.x + area.width / 2, area.y + area.height - 20);
    await anna.mouse.down();
    await anna.mouse.move(area.x + area.width / 2, area.y + area.height * .6, {steps: 8});
    await anna.mouse.up();
    await button(anna, 'Ответить').click();
    await lev.getByRole('slider').focus();
    for (let i = 0; i < 37; i++) await lev.keyboard.press('ArrowUp');
    await button(lev, 'Ответить').click();
    await see(lev, '+980');
    await button(panel, 'Дальше').click(); await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click();
    await button(anna, '3 a+b=ba+b=ba+b=b').or(anna.locator('[data-answer="2"]')).first().click();
    await lev.locator('[data-answer="0"]').click();
    await see(anna, 'Верно');
    await button(panel, 'Дальше').click(); await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click();
    await number(anna, '-3');
    await see(anna, 'Введите натуральное число');
    await number(anna, '41');
    await number(lev, '7');
    await see(anna, 'Верно');
    await button(panel, 'Дальше').click(); await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click();
    await see(anna, 'Оно двузначное');
    await anna.getByLabel('Ответ').pressSequentially('3');
    await see(anna, 'Это точный квадрат');
    assert.equal(await anna.getByLabel('Ответ').inputValue(), '3');
    await number(anna, '36');
    await number(lev, '81');
    await see(anna, '+900');
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
  });

  test('S140 S144: решение на пульте сразу, новое имя участника', async () => {
    const solution = 'Сторона стала $3a$, площадь $(3a)^2=9a^2$.\nОна выросла в 9 раз.';
    const panel = await host(), code = await launch(panel, [{...Q.one, explanation: solution}, {...Q.num, explanation: 'Решение второй задачи'}], 'Пульт с решением');
    const [anna, lev] = await Promise.all(['Аня', 'xXx'].map(name => phone(code, name)));
    await panel.getByText('2 из 30').waitFor();
    await shot(panel, 'host-lobby');
    const rename = async name => { await panel.getByLabel('Имя', {exact: true}).fill(name); await button(panel, 'Переименовать').click(); };
    await button(panel, 'Изменить: xXx').click();
    await rename('аня');
    await see(panel, 'Имя занято');
    await rename('Лев');
    await see(lev, 'Лев');
    await button(panel, 'Изменить: Лев').waitFor();

    await button(panel, 'Начать').click();
    await button(anna, 'В 9').click();
    await button(panel, 'Изменить: Аня').waitFor();
    await panel.locator('.sol').getByText('Она выросла в 9 раз.').waitFor();
    await panel.locator('.pl li').filter({hasText: 'Аня'}).getByLabel('верно', {exact: true}).waitFor();
    assert.equal(await anna.getByText('Она выросла').count() + await lev.getByText('Она выросла').count(), 0);
    await shot(panel, 'host-question');
    // Имя набирают, пока идёт таймер и приходят ответы
    await button(panel, 'Изменить: Лев').click();
    await panel.getByLabel('Имя', {exact: true}).fill('');
    await panel.getByLabel('Имя', {exact: true}).pressSequentially('Лев П.', {delay: 150});
    await shot(panel, 'host-person');
    await button(panel, 'Переименовать').click();
    await button(panel, 'Изменить: Лев П.').waitFor();
    await button(lev, 'А 3').click();
    await see(panel, 'Верно 1 из 2');
    await shot(panel, 'host-review');
    await button(panel, 'Дальше').click();
    await see(panel, 'Следующий вопрос');
    await panel.locator('.sol').getByText('Решение второй задачи').waitFor();
    await shot(panel, 'host-next');
    await panel.setViewportSize({width: 390, height: 844});
    await fits(panel);
    await shot(panel, 'host-next-phone');
    // Удаление из того же окна
    await button(panel, 'Дальше').click();
    await button(panel, 'Изменить: Лев П.').click();
    await button(panel, 'Удалить из игры').click();
    await see(panel, 'Удалить: Лев П.?');
    await button(panel, 'Удалить').last().click();
    await see(lev, 'Вас удалили из игры');
    await fits(panel);
    await shot(panel, 'host-question-phone');
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
  });

  test('вариантов от двух до восьми: редактор, телефон, общий экран', async () => {
    const page = await host(), eight = ['12', '18', '$\\frac{3}{8}$', '36', 'Невозможно определить', '54', '72', '96'];
    await newSet(page, 'Восемь вариантов');
    await text(page).fill('Чему равна площадь прямоугольника со сторонами 6 и 9?');
    for (const [i, v] of eight.entries()) {
      if (i > 3) await button(page, 'Добавить вариант').click();
      await page.getByLabel('Вариант ' + 'АБВГДЕЖЗ'[i], {exact: true}).fill(v);
    }
    assert.equal(await button(page, 'Добавить вариант').count(), 0);
    await pick(page, 5);
    await save(page);
    await status(page, /Сохранён/);
    await shot(page, 'eight-editor');
    await page.reload();
    assert.equal(await page.getByLabel('Вариант З', {exact: true}).inputValue(), '96');
    // С картинкой, широкой и высокой, общий экран тоже вмещает все восемь
    for (const [i, size] of [[1600, 700], [700, 900]].entries()) {
      await choose(page, file(`${i}.png`, png(...size)));
      await page.waitForFunction(r => Math.abs(parseFloat(document.querySelector('.scr img')?.style.getPropertyValue('--r')) - r) < .01, size[0] / size[1]);
      await shot(page, 'eight-image-' + i);
      assert.ok(await page.evaluate(() => {
        const box = document.querySelector('.scr').getBoundingClientRect();
        return [...document.querySelectorAll('.scr .an > *, .scr .num')].every(el => { const b = el.getBoundingClientRect(); return b.bottom <= box.bottom && b.right <= box.right; });
      }), 'варианты рядом с картинкой не помещаются: ' + size);
    }
    await save(page);
    await status(page, /Сохранён/);
    await page.goto(base + '/');

    const one = options => ({...Q.one, data: {options, answer: 1}});
    const panel = page, code = await launch(panel, [{...one(eight), text: 'Чему равна площадь прямоугольника со сторонами 6 и 9?'}, one(['Да', 'Нет']), one(['1', '2', '3']), {...Q.poll, data: {options: eight.slice(0, 5)}}], 'Разное число вариантов');
    const [anna, lev] = await Promise.all([phone(code, 'Аня'), phone(code, 'Лев', {width: 320, height: 568})]);
    await panel.getByText('2 из 30').waitFor();
    const popup = panel.waitForEvent('popup');
    await panel.getByRole('link', {name: 'Общий экран'}).click();
    const screen = await popup;
    await screen.setViewportSize({width: 1280, height: 720});
    const whole = async (p, selector) => assert.ok(await p.locator(selector).evaluateAll(all => all.every(el => {
      const b = el.getBoundingClientRect();
      return b.top >= 0 && b.bottom <= innerHeight + 1 && el.scrollHeight <= el.clientHeight + 1;
    })), 'варианты видны целиком: ' + selector);
    await button(panel, 'Начать').click();
    for (const [n, count] of [8, 2, 3, 5].entries()) {
      await anna.locator('.an > button').nth(count - 1).waitFor();
      await screen.locator('.an > div').nth(count - 1).waitFor();
      assert.equal(await anna.locator('.an > button').count(), count);
      await shot(anna, 'options-' + count);
      await shot(lev, 'options-small-' + count);
      await shot(screen, 'options-screen-' + count);
      for (const p of [anna, lev]) { await fits(p); await whole(p, '.an > button'); }
      await whole(screen, '.an > div');
      await anna.locator('.an > button').nth(count - 1).click();
      await lev.locator('.an > button').nth(1).click();
      await button(panel, 'Дальше').waitFor();
      if (count === 8) { await screen.locator('.bar').nth(7).waitFor(); await whole(screen, '.bar'); await shot(screen, 'options-review'); await shot(panel, 'options-host'); }
      await button(panel, 'Дальше').click();
      if (n < 3) { await see(panel, 'Следующий вопрос'); await panel.waitForTimeout(700); await button(panel, 'Дальше').click(); }
    }
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
    await panel.context().close();
  });

  // Браузер без окна не скрывает вкладки: подменяем то, что видит страница
  const hide = (page, hidden) => page.evaluate(is => {
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => is});
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
  const copyAll = page => page.evaluate(() => {
    getSelection().selectAllChildren(document.querySelector('#view'));
    const data = new DataTransfer();
    document.querySelector('#view .q').dispatchEvent(new ClipboardEvent('copy', {clipboardData: data, bubbles: true, cancelable: true}));
    getSelection().removeAllRanges();
    return data.getData('text/plain');
  });
  const left = page => page.getByText('Вы ушли со страницы').count();

  test('S163 S165 S167 S168 S170 S175: время и пропуск следующего вопроса', async () => {
    const q = [{...Q.one, text: 'Первый'}, {...Q.num, text: 'Второй', seconds: 30}, {...Q.num, text: 'Третий', seconds: 30}, {...Q.num, text: 'Четвёртый', seconds: 30}, {...Q.num, text: 'Пятый'}];
    const panel = await host(), code = await launch(panel, q, 'Время');
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name)));
    const opened = panel.waitForEvent('popup');
    await panel.getByRole('link', {name: 'Общий экран'}).click();
    const wall = await opened;
    await wall.setViewportSize({width: 1280, height: 720});
    await panel.getByText('2 из 30').waitFor();
    await shot(anna, 'time-phone-lobby');
    await shot(wall, 'time-wall-lobby');
    await panel.getByText('Первый вопрос').click();
    await see(panel, 'Первый');
    await shot(panel, 'time-lobby');
    const skip = async () => { await panel.locator('#ask-skip').click(); await panel.locator('#ask .x').click(); };
    await skip();
    await see(panel, 'Второй');

    // Быстрые нажатия не теряются, раздел остаётся открытым
    for (let i = 0; i < 3; i++) await panel.locator('#time-more').click();
    const time = panel.locator('#time');
    assert.equal(await time.inputValue(), '60');
    await panel.waitForTimeout(1500);
    assert.equal(await time.inputValue(), '60');

    // С клавиатуры: лишнее ограничиваем, пустое и буквы не меняют время
    for (const [text, now] of [['500', '300'], ['2', '5'], ['', '5'], ['аб', '5'], ['60', '60']]) {
      await time.fill(text);
      await time.press('Enter');
      assert.equal(await time.inputValue(), now, text);
    }
    // Перерисовка пульта не сбивает набор, «Начать» принимает набранное без Enter
    await time.click();
    await panel.keyboard.type('7');
    const extra = await phone(code, 'Ким');
    await panel.getByText('3 из 30').waitFor();
    await panel.keyboard.type('5');
    assert.equal(await time.inputValue(), '75');
    await button(panel, 'Начать').click();
    await see(anna, 'Второй');
    await anna.waitForTimeout(2300);
    assert.ok(+(await anna.locator('.num').first().innerText()) > 65);
    await shot(anna, 'time-phone');
    await shot(wall, 'time-wall');
    await panel.locator('#ask-skip').click();
    await see(panel, 'Ответы на него исчезнут. Вернуться к нему будет нельзя.');
    await shot(panel, 'time-ask');
    await panel.locator('#ask .x').click();

    await see(panel, 'Третий');
    await panel.locator('#time-less').click();
    assert.equal(await panel.locator('#time').inputValue(), '25');
    await shot(panel, 'time-table');
    await shot(anna, 'time-phone-table');
    await shot(wall, 'time-wall-table');
    await skip();
    await see(panel, 'Четвёртый');
    await skip();
    await see(panel, 'Пятый');
    await panel.locator('#ask-skip').click();
    await see(panel, 'Он последний, игра закончится.');
    await panel.locator('#ask .x').click();
    await see(panel, 'Запустить ещё раз');
    assert.equal(await anna.getByText('не засчитан').count(), 0);
    await shot(anna, 'time-phone-end');
    await close([anna, lev, extra]);
  });

  test('S145 S149 S153 S154 S159 S160: уход со страницы и копирование', async () => {
    const panel = await host(), code = await launch(panel, [{...Q.one, text: 'Чему равно $17+x^2$ при $x=25$?', seconds: 120}, {...Q.num, seconds: 120}], 'Контроль');
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name)));
    await see(anna, 'Во время вопроса не уходите со страницы');
    await shot(anna, 'watch-lobby');
    await panel.getByText('2 из 30').waitFor();
    await hide(anna, true); // до вопроса уходить можно
    await anna.waitForTimeout(1300);
    await hide(anna, false);
    await button(panel, 'Начать').click();
    await button(anna, 'В 9').waitFor();

    const copied = await copyAll(anna);
    assert.ok(copied.includes('Чему равно $') && copied.includes('x^2'), copied);
    assert.ok(!/17|=25|120|1 из 2/.test(copied), copied);
    // Варианты тоже подменены, каждый на другое число
    assert.deepEqual(copied.split('\n').slice(1).map((v, i) => v !== ['3', '6', '9', '27'][i]), [true, true, true, true], copied);
    await copyAll(anna);
    await panel.getByText('2 копирования').waitFor();
    await button(panel, 'Изменить: Аня').click();
    await see(panel, 'В буфер попало');
    await shot(panel, 'watch-person');
    await panel.locator('[data-do=shut-person]').click();

    // Обрыв связи и короткий уход
    await lev.context().setOffline(true);
    await lev.waitForTimeout(2500);
    await lev.context().setOffline(false);
    await hide(lev, true);
    await lev.waitForTimeout(400);
    await hide(lev, false);
    await lev.waitForTimeout(900);
    assert.equal(await left(lev), 0);

    await hide(lev, true);
    await button(panel, 'Разблокировать: Лев').waitFor();
    await hide(lev, false);
    await see(lev, 'Вы ушли со страницы');
    assert.equal(await lev.getByText('Чему равно').count(), 0);
    await fits(lev);
    await shot(lev, 'watch-locked');
    await shot(panel, 'watch-host');
    await lev.reload();
    await see(lev, 'Вы ушли со страницы');
    await lev.context().setOffline(true);
    await button(panel, 'Разблокировать: Лев').click();
    await lev.waitForTimeout(1200);
    assert.equal(await left(lev), 1);
    await lev.context().setOffline(false);
    await button(lev, 'В 9').waitFor();

    // Обновление страницы — не уход, закрытая вкладка — уход
    await lev.reload();
    await button(lev, 'В 9').waitFor();
    await lev.waitForTimeout(500);
    assert.equal(await left(lev), 0);
    await lev.goto('about:blank');
    await lev.waitForTimeout(1300);
    await lev.goto(`${base}/${code}`);
    await see(lev, 'Вы ушли со страницы');
    await hide(anna, true);
    await button(panel, 'Разблокировать всех').click();
    await button(lev, 'В 9').click();
    await hide(anna, false);
    await button(anna, 'В 9').click();
    await see(panel, 'Верно 2 из 2');
    await hide(anna, true); // на разборе уходить можно
    await anna.waitForTimeout(1300);
    await hide(anna, false);
    await see(panel, '2 копирования, 1 уход');
    await button(panel, 'Завершить игру').click();
    await button(panel, 'Завершить').click();
    await panel.getByText('Аня: 2 копирования, 1 уход').click();
    await shot(panel, 'watch-results');
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
    await panel.context().close();
  });

  test('быстрые и поздние нажатия на пульте', async () => {
    const panel = await host(), code = await launch(panel, [Q.tf, {...Q.one, seconds: 6}, Q.num], 'Быстрые нажатия');
    const [anna, lev] = await Promise.all(['Аня', 'Лев', 'Мариам', 'Нарек'].map(name => phone(code, name)));
    const names = () => panel.locator('.pl').first().locator('li').count();
    const twice = async (target, pause) => {
      const b = await target.boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2;
      await panel.mouse.click(x, y);
      await panel.waitForTimeout(pause);
      await panel.mouse.click(x, y);
    };
    await panel.getByText('4 из 30').waitFor();
    // Список сдвигается под курсор: второй клик не должен удалить следующего
    await twice(panel.getByRole('button', {name: 'Удалить: Мариам'}), 200);
    await panel.getByText('3 из 30').waitFor();
    await panel.waitForTimeout(1500);
    assert.equal(await names(), 3);
    await panel.getByRole('button', {name: 'Удалить: Нарек'}).click();
    await panel.getByText('2 из 30').waitFor();

    await button(panel, 'Начать').click();
    await button(anna, 'Верно').waitFor();
    // Пока кнопка нажата, приходит ответ: нажатие не теряется
    const shut = await button(panel, 'Закрыть приём').boundingBox();
    await panel.mouse.move(shut.x + 20, shut.y + 10);
    await panel.mouse.down();
    await button(anna, 'Верно').click();
    await see(anna, 'Ответ принят');
    await panel.waitForTimeout(1500);
    await panel.mouse.up();
    await see(panel, 'Верно 0 из 2');
    await panel.waitForTimeout(700);
    // Два клика «Дальше» — один шаг, таблица остаётся
    await twice(button(panel, 'Дальше'), 200);
    await panel.waitForTimeout(1500);
    await see(panel, 'Следующий вопрос');
    await button(panel, 'Дальше').click();
    // Время вышло при открытом вопросе «Завершить игру?»: подтверждение всё равно действует
    await button(anna, 'В 9').waitFor();
    await button(panel, 'Завершить игру').click();
    await see(panel, 'Вопрос 2 не будет засчитан');
    await panel.getByText('Вернуться в игру будет нельзя').first().waitFor({timeout: 15000}); // 6 секунд и запас на доставку
    await button(panel, 'Завершить').click();
    await see(panel, 'Итоги');
    await see(lev, 'Верно 0 из 2');
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
  });

  test('подтверждение не пропадает, пока идёт прошлая команда', async () => {
    const panel = await host(), code = await launch(panel, [Q.tf, Q.num], 'Медленная связь');
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name)));
    await button(panel, 'Начать').click();
    await button(anna, 'Верно').waitFor();
    await panel.route('**/command/', async route => { await new Promise(r => setTimeout(r, 1500)); await route.continue(); });
    await button(panel, 'Закрыть приём').click();
    await button(panel, 'Завершить игру').click();
    await button(panel, 'Завершить').click();
    await see(panel, 'Итоги');
    await close([anna, lev]);
  });

  test('телефон показывает отправку, зависший запрос не держит ответ', async () => {
    const panel = await host(), code = await launch(panel, [{...Q.hint, seconds: 20}, Q.one], 'Зависший запрос');
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name)));
    await button(panel, 'Начать').click();
    // Курсор остаётся на месте, когда открывается подсказка
    await anna.getByLabel('Ответ').fill('6');
    await anna.keyboard.press('Home');
    await see(anna, 'Это точный квадрат');
    await anna.keyboard.type('3');
    assert.equal(await anna.getByLabel('Ответ').inputValue(), '36');
    let hung = 0;
    await anna.route('**/answer/', route => { if (hung++) return route.continue(); });
    const started = Date.now();
    await button(anna, 'Ответить').click();
    await see(anna, 'Отправляем…');
    await see(anna, '36');
    await see(anna, 'Ответ принят');
    assert.ok(Date.now() - started < 5500, `ответ дошёл через ${Date.now() - started} мс`);
    await close([panel, anna, lev]);
  });

  test('S48: ведущий пропал — телефоны ждут его, потом играют дальше', async () => {
    const panel = await host(), code = await launch(panel, [Q.tf, Q.num], 'Без ведущего');
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name)));
    await button(panel, 'Начать').click();
    await button(anna, 'Верно').click();
    await button(lev, 'Верно').click();
    await see(anna, 'Неверно');
    await panel.context().setOffline(true);
    await panel.locator('#offline').waitFor();
    await anna.getByText('Ждём ведущего').waitFor({timeout: 45000});
    await panel.context().setOffline(false);
    await see(anna, 'Неверно');
    await button(panel, 'Завершить игру').click();
    await button(panel, 'Завершить').click();
    await see(anna, 'Верно 0 из 1');
    await close([anna, lev]);
  });

  test('время ответа считает телефон: медленная связь и обновление страницы не меняют результат', async () => {
    const panel = await host(), data = {options: ['8', '9', '10', '11'], answer: 1};
    const code = await launch(panel, [{kind: 'one', text: 'Сколько будет 3²?', data}, {kind: 'one', text: 'Сколько будет 9 · 1?', data}, {kind: 'one', text: 'Сколько будет 10 − 1?', data, seconds: 5}], 'Честное время');
    const anna = await phone(code, 'Аня'), lev = await phone(code, 'Лев');
    // Ответ Ани идёт до сервера на 2,5 секунды дольше
    await anna.route('**/answer/', async route => { await new Promise(done => setTimeout(done, 2500)); await route.continue(); });
    const spent = page => page.waitForRequest('**/answer/').then(r => r.postDataJSON().spent);
    await button(panel, 'Начать').click();
    await button(anna, 'Б 9').click();
    await lev.waitForTimeout(900);
    await button(lev, 'Б 9').click();
    await see(anna, '1-е место по скорости');
    await see(lev, '2-е место по скорости');
    await button(panel, 'Дальше').click();
    await button(panel, 'Дальше').click();

    // Обновление страницы не начинает отсчёт заново
    await button(lev, 'Б 9').waitFor();
    await lev.waitForTimeout(1500);
    await lev.reload();
    const time = spent(lev);
    await button(lev, 'Б 9').click();
    const ms = await time;
    assert.ok(ms > 1500 && ms < 8000, `время ${ms}`);
    await button(anna, 'Б 9').click();
    await see(anna, 'Верно');

    // Ответ нажат вовремя, но дошёл после конца времени
    await anna.unroute('**/answer/');
    await anna.route('**/answer/', async route => { await new Promise(done => setTimeout(done, 1500)); await route.continue(); });
    await button(panel, 'Дальше').click();
    await button(panel, 'Дальше').click();
    await button(anna, 'Б 9').waitFor();
    await anna.waitForFunction(() => document.querySelector('[data-left]').textContent === '1');
    await button(anna, 'Б 9').click();
    await see(lev, 'Время вышло');
    assert.equal(await lev.locator('[data-answer]').count(), 0);
    await see(anna, 'Верный ответ только у вас');
    await close([panel, anna, lev]);
  });
}

/* Ввод в поле формулы. Первые доли секунды после щелчка MathLive не принимает клавиши */
const typeMath = async (page, i, value, root = '#mask') => { await page.locator(`${root} math-field`).nth(i).click({position: {x: 20, y: 24}}); await page.waitForTimeout(350); await page.keyboard.type(value, {delay: 20}); };

if (!part || part === 'mask') {
  test('редактор: маска по ответу, правка, предпросмотр и пробный ответ', async () => {
    const page = await host();
    await newSet(page, 'Маски');
    await button(page, 'Ответ формулой').click();
    await text(page).fill('Решите уравнение $2x+1=5$');
    await button(page, 'Создать маску').click();
    await see(page, 'Сначала введите верный ответ');
    await page.getByLabel('Верный ответ').fill('$x=2$');
    await button(page, 'Создать маску').click();
    const area = page.locator('[data-f=mask]');
    await page.waitForFunction(() => document.querySelector('[data-f=mask]').value.includes('{{'));
    await page.locator('.ph math-field').waitFor();
    await typeMath(page, 0, '2', '#trial-form');
    await button(page, 'Проверить').click();
    await page.locator('#trial').filter({hasText: /^Верно$/}).waitFor();
    await shot(page, 'mask-editor');
    await typeMath(page, 0, '7', '#trial-form');
    await button(page, 'Проверить').click();
    await page.locator('#trial').filter({hasText: /^Неверно$/}).waitFor();

    // Ручная правка: ошибка видна сразу, поле добавляется кнопкой с выделенным образцом
    await area.fill('Ответ {{число: 2}}');
    await page.locator('#mask-note .err').waitFor();
    await area.fill('Сторона ');
    await page.locator('[data-field=number]').click();
    await page.keyboard.type('10');
    assert.equal(await area.inputValue(), 'Сторона {{number: 10}}');
    await page.locator('#preview .scr').getByText('Сторона').waitFor();
    await page.getByLabel('Верный ответ').fill('10 см');
    await button(page, 'Создать маску').click();
    await button(page, 'Вернуть прежнюю маску').click();
    assert.equal(await area.inputValue(), 'Сторона {{number: 10}}');
    await save(page);
    await button(page, 'Запустить').waitFor();
    await page.reload();
    await page.locator('.ph math-field').waitFor();
    assert.equal(await page.locator('[data-f=mask]').inputValue(), 'Сторона {{number: 10}}');
    assert.deepEqual(page.errors, []);
    await page.context().close();
  });

  test('редактор: маска показывает верный ответ, клавиатура видна в предпросмотре', async () => {
    const page = await host();
    await newSet(page, 'Порядок');
    await button(page, 'Ответ формулой').click();
    await text(page).fill('Расставьте параболы по высоте вершины');
    await page.locator('[data-f=mask]').fill('{{order: y=x^2+4x|y=x^2|y=x^2-6x+12}}');
    await page.locator('#mask-right .mask-value .katex').nth(2).waitFor();
    assert.equal(await page.locator('#by-answer').isVisible(), false); // пустое поле ответа не спорит с маской
    const whole = () => page.locator('.ph > div').evaluate(v => v.scrollHeight <= v.clientHeight && v.scrollWidth <= v.clientWidth);
    assert.ok(await whole(), 'порядок в предпросмотре');
    await page.locator('[data-f=mask]').fill('');
    await page.locator('#by-answer').waitFor();
    assert.equal(await page.locator('#mask-right').isVisible(), false);
    await page.locator('[data-value=num]').click();
    await text(page).fill('PA — касательная, PB = 4, BC = 5. Найдите PA.');
    await page.locator('input[type=file]').setInputFiles({name: 'a.png', mimeType: 'image/png', buffer: png(840, 560)});
    await page.locator('.ph .pic img').waitFor();
    assert.ok(await whole(), 'клавиатура в предпросмотре');
    assert.deepEqual(page.errors, []);
    await page.context().close();
  });

  test('редактор: маска у числа, слова, списка и подсказок', async () => {
    const page = await host();
    await newSet(page, 'Маски везде');
    const area = page.locator('[data-f=mask]'), word = page.locator('#trial-form .mask-word');
    const trial = async expected => { await button(page, 'Проверить').click(); await page.locator('#trial').filter({hasText: new RegExp(`^${expected}$`)}).waitFor(); };
    await page.locator('[data-value=word]').click();
    await text(page).fill('Чья теорема связывает стороны прямоугольного треугольника?');
    await page.getByLabel('Верный ответ').fill('Пифагор|теорема Пифагора');
    await word.fill('пифагор');
    await trial('Верно');
    await word.fill('Евклид');
    await trial('Неверно');
    await shot(page, 'kind-word');

    // Маска начинается с простого ответа, убранная возвращается, если ответ не меняли
    await button(page, 'Добавить маску').click();
    assert.equal(await area.inputValue(), '{{word: Пифагор|теорема Пифагора}}');
    await page.keyboard.type('Это теорема ');
    assert.equal(await area.inputValue(), 'Это теорема {{word: Пифагор|теорема Пифагора}}');
    await button(page, 'Убрать маску').click();
    await button(page, 'Добавить маску').click();
    assert.equal(await area.inputValue(), 'Это теорема {{word: Пифагор|теорема Пифагора}}');
    await page.locator('#preview .scr').getByText('Это теорема').waitFor();

    await button(page, 'Добавить вопрос').click();
    await page.locator('[data-value=list]').click();
    await text(page).fill('Какой угол больше прямого?');
    for (const [i, name] of ['острый', 'тупой', 'нулевой'].entries()) await page.locator(`[data-f=items][data-i="${i}"]`).fill(name);
    await page.locator('[data-pick=item]').nth(1).check();
    await page.locator('#trial-form select').selectOption('тупой');
    await trial('Верно');
    await shot(page, 'kind-list');

    await button(page, 'Добавить вопрос').click();
    await page.locator('[data-value=num]').click();
    await text(page).fill('С какой скоростью едет поезд?');
    await page.getByLabel('Верный ответ').fill('60');
    await button(page, 'Добавить маску').click();
    await area.press('End');
    await page.keyboard.type(' ');
    await page.locator('[data-field=choice]').click();
    await page.keyboard.type('*км/ч|м/с');
    assert.equal(await area.inputValue(), '{{number: 60}} {{choice: *км/ч|м/с}}');
    await page.locator('#trial-form select').selectOption('км/ч');
    await typeMath(page, 0, '60', '#trial-form');
    await trial('Верно');
    await shot(page, 'kind-number');
    await save(page);
    await button(page, 'Запустить').waitFor();
    await page.reload();
    await page.locator('[data-open="2"]').click();
    assert.equal(await area.inputValue(), '{{number: 60}} {{choice: *км/ч|м/с}}');
    assert.deepEqual(page.errors, []);
    await page.context().close();
  });

  test('S133 S137: слово, список и подсказки с маской в игре', async () => {
    const panel = await host(), code = await launch(panel, [
      {kind: 'word', text: 'Как называется вершина прямого угла на чертеже?', data: {answer: 'C', mask: 'Вершина {{word: C}}'}},
      {kind: 'list', text: 'Какой угол больше прямого?', data: {options: ['острый', 'тупой'], answer: 1, mask: ''}},
      {kind: 'hint', text: 'Какое число задумано?', seconds: 10, data: {hints: ['Оно двузначное', 'Это точный квадрат'], answer: '', mask: 'Это {{number: 36}}, оно {{choice: *чётное|нечётное}}'}}], 'Слова');
    const popup = panel.context().waitForEvent('page');
    await panel.getByRole('link', {name: 'Общий экран'}).click();
    const screen = await popup;
    await screen.setViewportSize({width: 1280, height: 720});
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name, {width: 360, height: 640})));
    await button(panel, 'Начать').click();
    await anna.locator('.mask-word').fill('с'); // русская буква
    await lev.locator('.mask-word').fill('B');
    await shot(anna, 'play-word');
    for (const page of [anna, lev]) await button(page, 'Ответить').click();
    await see(anna, 'Верный ответ только у вас');
    await see(lev, 'Неверно');
    await see(screen, 'Верно 1 из 2');
    const next = async () => { await button(panel, 'Дальше').click(); await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click(); };
    await next();
    await anna.locator('#mask select').selectOption('тупой');
    await lev.locator('#mask select').selectOption('острый');
    await shot(anna, 'play-list'); await shot(screen, 'play-list-screen');
    for (const page of [anna, lev]) await button(page, 'Ответить').click();
    await see(anna, 'Верный ответ только у вас');
    await next();
    await typeMath(anna, 0, '36');
    // Открылась подсказка — набранное осталось
    await see(anna, 'Это точный квадрат');
    await anna.locator('#mask select').selectOption('чётное');
    await fits(anna);
    assert.ok(await button(anna, 'Ответить').evaluate(b => b.getBoundingClientRect().bottom <= mathVirtualKeyboard.boundingRect.top || !mathVirtualKeyboard.boundingRect.height));
    await shot(anna, 'play-hint'); await shot(screen, 'play-hint-screen');
    await button(anna, 'Ответить').click();
    await see(anna, 'Верный ответ только у вас');
    await shot(screen, 'play-hint-review');
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
  });

  test('S133 S135 S137: игра с масками на трёх экранах', async () => {
    const mask = (t, m) => ({kind: 'mask', text: t, data: {answer: '', mask: m}});
    const panel = await host(), code = await launch(panel, [
      mask('Решите уравнение $x^2+x-2=0$', '$x_1=$ {{number: -2}}, $x_2=$ {{number: 1}}'),
      mask('Раскройте скобки: $(a+1)^2$ и выберите знак', '{{expression: a^2+2a+1}} {{compare: >}} $0$ при $a>0$'),
      mask('Решите неравенство $x^2>25$', '$x\\in$ {{range: (-\\infty;-5)\\cup(5;+\\infty)}}'),
      mask('Заполните таблицу и расставьте по возрастанию', '| $n$ | 2 | 3 |\n|---|---|---|\n| $n^2$ | {{number: 4}} | {{number: 9}} |\n{{order: $\\sqrt{2}$|$1{,}5$|$2$}}')], 'Маски в игре');
    const popup = panel.context().waitForEvent('page');
    await panel.getByRole('link', {name: 'Общий экран'}).click();
    const screen = await popup;
    await screen.setViewportSize({width: 1280, height: 720});
    const [anna, lev] = await Promise.all(['Аня', 'Лев'].map(name => phone(code, name, {width: 360, height: 640})));
    await button(panel, 'Начать').click();
    await anna.locator('#mask math-field').first().waitFor();
    await screen.locator('.mask-blank').first().waitFor();
    await shot(screen, 'mask-screen');
    await typeMath(anna, 0, '-2');
    await anna.waitForTimeout(600);
    await shot(anna, 'mask-keyboard');
    await button(anna, 'Ответить').click();
    await see(anna, 'Заполните все поля');
    await typeMath(anna, 1, '1+');
    await button(anna, 'Ответить').click();
    await see(anna, 'Ответ не читается. Проверьте запись.');
    await fits(anna);
    await shot(anna, 'mask-unreadable');
    await anna.locator('#mask math-field').nth(1).click({position: {x: 20, y: 24}});
    await anna.waitForTimeout(350);
    await anna.keyboard.press('End');
    await anna.keyboard.press('Backspace');
    // Связь пропала: набранное остаётся, ответ уходит сам
    await anna.context().setOffline(true);
    await button(anna, 'Ответить').click();
    await see(anna, 'Нет связи. Отправляем ещё раз…');
    await anna.context().setOffline(false);
    await see(anna, 'Ответ принят');
    await anna.locator('#view .mask-value').first().waitFor(); // свой ответ виден сразу
    await panel.locator('.pl li').filter({hasText: 'Аня'}).getByLabel('верно', {exact: true}).waitFor();
    await typeMath(lev, 0, '2');
    await typeMath(lev, 1, '-1');
    await shot(panel, 'mask-host');
    await button(lev, 'Ответить').click();
    await see(anna, 'Верный ответ только у вас');
    await see(lev, 'Неверно');
    await fits(lev);
    await see(screen, 'Верно 1 из 2');
    await shot(screen, 'mask-review'); await shot(lev, 'mask-wrong');

    const next = async () => { await button(panel, 'Дальше').click(); await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click(); };
    await next();
    for (const page of [anna, lev]) {
      await page.locator('#mask select').waitFor();
      await typeMath(page, 0, page === anna ? '(a+1)(a+1)' : 'a^2');
      await page.locator('#mask select').selectOption('>');
      await button(page, 'Ответить').click();
    }
    await see(anna, 'Верный ответ только у вас');
    await next();
    for (const page of [anna, lev]) {
      await page.locator('#mask math-field').waitFor();
      await typeMath(page, 0, page === anna ? 'x>5' : '5');
      if (page === anna) await shot(anna, 'mask-range');
      await button(page, 'Ответить').click();
    }
    await see(lev, 'Неверно');
    await shot(panel, 'mask-host-range');
    await next();
    await anna.locator('.mask-order-item').first().waitFor();
    await shot(anna, 'mask-table'); await shot(screen, 'mask-table-screen');
    await fits(anna);
    await typeMath(anna, 0, '4');
    await typeMath(anna, 1, '9');
    const order = () => anna.locator('.mask-order-item').evaluateAll(all => all.map(li => li.querySelector('annotation')?.textContent.replace(/\\displaystyle /, '')));
    const target = ['\\sqrt{2}', '1{,}5', '2'];
    for (let i = 0; i < 3; i++) {
      for (let at = (await order()).indexOf(target[i]); at > i; at--) await anna.locator('.mask-order-item').nth(at).getByRole('button', {name: 'Выше'}).click();
    }
    await button(anna, 'Ответить').click();
    await see(anna, 'Ответ принят');
    await button(panel, 'Закрыть приём').click();
    await see(anna, 'Верный ответ только у вас');
    await button(panel, 'Дальше').click();
    await see(lev, 'Верно 0 из 4');
    await fits(lev);
    await shot(lev, 'mask-summary');
    await close([anna, lev]);
    assert.deepEqual(panel.errors, []);
  });

  test('без библиотеки формул поля остаются', async () => {
    const panel = await host(), code = await launch(panel, [{kind: 'mask', text: 'Сколько?', data: {answer: '', mask: '{{number: 12,5}}'}}, Q.tf], 'Без библиотеки');
    const anna = await phone(code, null), lev = await phone(code, 'Лев');
    await anna.route('**/mathlive*.js', route => route.abort());
    await anna.reload();
    await anna.getByLabel('Ваше имя').fill('Аня');
    await button(anna, 'Войти').click();
    await see(anna, 'Ждём начала');
    await button(panel, 'Начать').click();
    await anna.locator('#mask input:visible').fill('12,5');
    await button(anna, 'Ответить').click();
    await see(anna, 'Ответ принят');
    await typeMath(lev, 0, '12,5');
    await button(lev, 'Ответить').click();
    await see(panel, 'Верно 2 из 2');
    await close([panel, anna, lev]);
  });
}

if (!part || part === 'fit') {
  // Самые тесные вопросы: длинное условие с рисунком, шесть дробей, промежутки, система
  const seller = 'В магазине два продавца. A — «занят первый продавец», B — «занят второй продавец». P(A) = P(B) = 0,4, P(A ∩ B) = 0,3 (те же данные, что в вопросе 7). Найдите вероятность того, что занят ровно один продавец.';
  const SIZES = {phone: [[320, 568], [360, 640], [390, 664], [430, 932], [568, 320], [740, 360], [844, 390], [768, 1024]], screen: [[1920, 1080], [1280, 720], [1024, 768], [800, 600]]};
  const upload = (page, buffer) => page.evaluate(async data => {
    const body = new FormData();
    body.append('file', new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))], {type: 'image/png'}), 'a.png');
    return (await (await fetch('/img/', {method: 'POST', body, headers: {'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value}})).json()).token;
  }, buffer.toString('base64'));
  // Что не видно целиком и какие точки плашек отвечают за соседний вариант
  const problems = page => page.evaluate(() => {
    const view = document.getElementById('view'), bad = [], main = view.querySelector('.pb');
    for (const el of [document.documentElement, view, main]) if (el && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1)) bad.push('не помещается ' + el.className);
    for (const o of view.querySelectorAll('.an > *')) {
      const r = o.getBoundingClientRect(), k = (o.querySelector('.katex-html') || o.querySelector('.o')).getBoundingClientRect();
      if (r.bottom > innerHeight || k.right > r.right || k.top < r.top - 2 || k.bottom > r.bottom + 2) bad.push('обрезан вариант ' + o.textContent);
      if (o.dataset.answer) for (let y = r.top + 6; y < r.bottom - 6; y++) if (document.elementFromPoint(r.left + 60, y) !== o) { bad.push('чужое касание ' + o.dataset.answer); break; }
    }
    const pic = view.querySelector('.pic img')?.getBoundingClientRect();
    if (pic && pic.width < 200 && pic.height < 85) bad.push('мелкая картинка');
    return bad;
  });

  test('вопрос и варианты видны целиком на любом экране', async () => {
    const panel = await host(), pic = await upload(panel, png(617, 392)), line = await upload(panel, png(1014, 144));
    const code = await launch(panel, [
      {kind: 'one', text: seller, image_token: pic, data: {options: ['0,1', '0,2', '0,48', '0,8'], answer: 1}},
      {kind: 'one', text: 'Вычислите.\n$\\cos 150^\\circ$', data: {options: ['$\\dfrac{\\sqrt{3}}{3}$', '$-\\dfrac{1}{2}$', '$-\\dfrac{\\sqrt{3}}{2}$', '$-\\dfrac{\\sqrt{2}}{2}$', '$\\dfrac{1}{2}$', '$\\dfrac{\\sqrt{3}}{2}$'], answer: 2}},
      {kind: 'one', text: 'Решите неравенство.\n$(x-5)(x+4)(x+3)^2 \\ge 0$', image_token: line, data: {options: ['$(-\\infty;\\ -4] \\cup [5;\\ +\\infty)$', '$(-\\infty;\\ -4] \\cup \\{-3\\} \\cup [5;\\ +\\infty)$', '$[-4;\\ 5]$', '$x < 1 \\;\\text{или}\\; x > 3$'], answer: 1}},
      {kind: 'one', text: 'Как получить график этой функции из графика y = x²?\n$y = (x-3)^2 + 2$', image_token: await upload(panel, png(690, 690)), data: {options: ['влево на 3, вверх на 2', 'вправо на 3, вверх на 2', 'вправо на 3, вниз на 2', 'влево на 2, вверх на 3'], answer: 1}},
      {kind: 'one', text: 'Раскройте скобки.', data: {options: ['$x^6 + 12x^5 + 60x^4 + 160x^3 + 240x^2 + 192x + 64 - 15x^4 - 120x^3 - 360x^2$', '$x^6 - 64$', '$x^6 + 64$', '$x^6 + 12x^5 + 64$'], answer: 0}},
    ], 'Тесные вопросы');
    const screen = await panel.context().newPage(), href = await panel.getByRole('link', {name: 'Общий экран'}).getAttribute('href');
    screen.errors = [];
    screen.on('pageerror', e => screen.errors.push(String(e)));
    await screen.goto(base + href);
    const anna = await phone(code, 'Аня'), lev = await phone(code, 'Лев');
    await button(panel, 'Начать').click();
    for (let no = 1; no <= 5; no++) {
      await anna.locator('[data-answer]').first().waitFor();
      await screen.locator('.an').waitFor();
      for (const [page, sizes] of [[anna, SIZES.phone], [screen, SIZES.screen]]) for (const [width, height] of sizes) {
        await page.setViewportSize({width, height});
        await page.waitForTimeout(60);
        await shot(page, `fit-${no}-${width}`);
        assert.deepEqual(await problems(page), [], `вопрос ${no}, экран ${width}×${height}`);
      }
      await button(panel, 'Закрыть приём').click();
      await button(panel, 'Дальше').click();
      if (no < 5) { await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click(); }
    }
    await close([anna, lev, screen]);
  });

  test('ввод числа, шкала и порядок видны вместе с кнопкой на любом телефоне', async () => {
    const panel = await host(), pic = await upload(panel, png(840, 560));
    const code = await launch(panel, [
      {kind: 'num', text: 'PA — касательная, PB = 4, BC = 5. Найдите PA.', image_token: pic, data: {answer: '6', mask: ''}},
      {kind: 'est', text: 'Отметьте абсциссу вершины параболы.\n$y = x^2 - 7x + 1$', data: {answer: '3,5', label: 'x', from: '-5', to: '5', parts: 10, view: 'line'}},
      {kind: 'mask', text: 'AB = 3, AC = 5, ∠A = 60°. Расставьте шаги, чтобы найти радиус описанной окружности треугольника ABC.', data: {answer: '', mask: '{{order: Теорема косинусов для BC|BC = √19|Теорема синусов|Выразить R}}'}},
    ], 'Тесный ввод');
    const anna = await phone(code, 'Аня'), lev = await phone(code, 'Лев');
    await button(panel, 'Начать').click();
    for (let no = 1; no <= 3; no++) {
      await anna.locator(['.pad', '#mark', '.mask-order'][no - 1]).waitFor();
      for (const [width, height] of SIZES.phone) {
        await anna.setViewportSize({width, height});
        await anna.waitForTimeout(60);
        await shot(anna, `fit-input-${no}-${width}`);
        const found = (await problems(anna)).filter(text => text !== 'мелкая картинка');
        assert.deepEqual(found, [], `вопрос ${no}, экран ${width}×${height}`);
        assert.ok(await button(anna, 'Ответить').evaluate(b => b.getBoundingClientRect().bottom <= innerHeight), `кнопка, вопрос ${no}, экран ${width}×${height}`);
      }
      await button(panel, 'Закрыть приём').click();
      await button(panel, 'Дальше').click();
      if (no < 3) { await see(panel, 'Следующий вопрос'); await button(panel, 'Дальше').click(); }
    }
    await close([anna, lev]);
  });

  test('строки маски не слипаются на телефоне, экране и пульте', async () => {
    const panel = await host();
    const code = await launch(panel, [{kind: 'mask', text: 'Утверждение верно?', data: {answer: '', mask: '$a > 0$ {{yesno: нет}}\n$b > 0$ {{yesno: да}}\n$c > 0$ {{yesno: да}}'}}], 'Строки маски');
    const screen = await panel.context().newPage(), href = await panel.getByRole('link', {name: 'Общий экран'}).getAttribute('href');
    screen.errors = [];
    screen.on('pageerror', e => screen.errors.push(String(e)));
    await screen.goto(base + href);
    const anna = await phone(code, 'Аня'), lev = await phone(code, 'Лев');
    await button(panel, 'Начать').click();
    for (const page of [anna, screen, panel]) {
      await page.locator('.mask-line').nth(2).waitFor();
      const gaps = await page.evaluate(() => [...document.querySelectorAll('.mask-answer')].flatMap(m => {
        const lines = [...m.querySelectorAll('.mask-line')].map(l => ({r: l.getBoundingClientRect(), size: parseFloat(getComputedStyle(l).fontSize)}));
        return lines.slice(1).filter((l, i) => l.r.top < lines[i].r.bottom - 2).map((l, i) => (l.r.left - lines[lines.indexOf(l) - 1].r.right) / l.size);
      }));
      assert.ok(gaps.length && gaps.every(gap => gap > .4), `промежутки ${gaps}`);
    }
    await close([anna, lev, screen]);
  });
}
