// Сквозная проверка викторин в настоящем браузере. Запуск из корня проекта:
//   node tools/quiz_e2e.js --part editor [--shots каталог]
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
const site = path.join(__dirname, '../public_html'), port = 8765, base = `http://game.localhost:${port}`;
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
