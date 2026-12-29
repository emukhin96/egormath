/* Рисунки вопроса: одни и те же в редакторе, на телефоне и на общем экране.
   Вопрос — то, что отдаёт kinds.public (quiz/kinds.py), и image {url, width, height}. */
(function (root, make) {
  if (typeof module === 'object') module.exports = make(require('./text.js'));
  else root.QuizDraw = make(root.QuizText);
})(typeof window === 'undefined' ? this : window, function (T) {
  'use strict';
  const tx = T.render, LETTERS = 'АБВГДЕЖЗ';
  const line = (d, width, more = '') => `<path d="${d}" stroke="var(--ink)" stroke-width="${width}" ${more}/>`;

  const liquid = (w, h, y) => y >= h - 7 ? '' : `M5 ${y}H${w - 5}V${Math.max(y, h - 11)}q0 6-6 6H11q-6 0-6-6z`;

  /* Стакан. o: knob — отметка, exact — черта точного значения, fit — размер задаёт CSS */
  function glass(q, value = null, o = {}) {
    const w = o.w || 130, h = o.h || 240, step = (q.to - q.from) / q.parts;
    const y = v => 6 + (1 - (v - q.from) / (q.to - q.from)) * (h - 12), level = value == null ? h - 6 : y(value);
    let s = `<rect x="3" y="4" width="${w - 6}" height="${h - 7}" rx="6" fill="#fff"/>`
      + `<path class="liq" d="${liquid(w, h, level)}" fill="var(--blue)" opacity=".75"/>`;
    for (let k = 1; k < q.parts; k++) s += line(`M5 ${y(q.from + k * step)}h${w * (k * 2 === q.parts ? .3 : .2)}`, 3, 'data-tick');
    s += line(`M3 4V${h - 11}q0 8 8 8H${w - 11}q8 0 8-8V4`, 4, 'fill="none" stroke-linecap="round"');
    if (o.exact != null) s += `<path d="M-8 ${y(o.exact)}H${w + 8}" stroke="var(--red)" stroke-width="5"/>`;
    if (o.knob) s += `<circle class="knob" cx="${w / 2}" cy="${level}" r="15" fill="var(--ink)" stroke="#fff" stroke-width="3"/>`;
    return `<svg viewBox="-10 -10 ${w + 20} ${h + 20}" ${o.fit ? '' : `width="${w + 20}" height="${h + 20}"`} role="img" aria-label="Стакан">${s}</svg>`;
  }

  /* Шкала. o: knob, exact, all — отметки всех участников */
  function ruler(q, value = null, o = {}) {
    const step = (q.to - q.from) / q.parts, x = v => 10 + (v - q.from) / (q.to - q.from) * 260;
    let s = '<rect x="8" y="26" width="264" height="10" rx="5" fill="#fff" stroke="var(--ink)" stroke-width="3"/>';
    for (let k = 0; k <= q.parts; k++) s += line(`M${x(q.from + k * step)} 44v${k % q.parts === 0 || k * 2 === q.parts ? 16 : 9}`, 2, 'data-tick');
    for (const [at, v] of [[10, q.from], [270, q.to]]) {
      s += `<text x="${at}" y="80" text-anchor="middle" font-size="17" font-weight="600" fill="var(--ink)">${T.format(v)}</text>`;
    }
    for (const v of o.all || []) s += `<circle cx="${x(v)}" cy="31" r="6" fill="var(--blue)" stroke="#fff" stroke-width="2"/>`;
    if (o.exact != null) s += `<path d="M${x(o.exact)} 10V52" stroke="var(--red)" stroke-width="4"/>`;
    if (o.knob || value != null) {
      s += `<circle class="knob" cx="${x(value == null ? q.from : value)}" cy="31" r="14" fill="var(--ink)" stroke="#fff" stroke-width="3"${o.exact != null ? ' opacity=".75"' : ''}/>`;
    }
    return `<svg viewBox="-8 0 296 88" width="100%" role="img" aria-label="Шкала">${s}</svg>`;
  }

  /* Варианты и строки решения. tag — button на телефоне в игре, иначе div */
  const answer = (tag, i) => tag === 'button' ? `button data-answer="${i}"` : tag;
  const lines = (q, tag = 'div') => `<div class="lns">${q.options.map((o, i) =>
    `<${answer(tag, i)}><b>${i + 1}</b><span class="o">${tx(o)}</span></${tag}>`).join('')}</div>`;
  function options(q, tag = 'div') {
    if (q.kind === 'err') return lines(q, tag);
    const tf = q.kind === 'tf';
    return `<div class="an mt ${tf ? 'v' : q.options.length > 4 ? 'many' : ''}">${q.options.map((o, i) =>
      `<${answer(tag, i)} class="a${tf ? (i ? 0 : 2) : i}">${tf ? '' : `<b>${LETTERS[i]}</b>`}<span class="o">${tx(o)}</span></${tag}>`).join('')}</div>`;
  }
  const hints = q => `<div class="cl"><ol>${q.hints.map(h => `<li><span>${tx(h)}</span></li>`).join('')}</ol>`
    + `<p class="pr">Сейчас ${q.price} ${T.plural(q.price, 'очко', 'очка', 'очков')}</p></div>`;

  /* Цифровая клавиатура телефона. Своя, потому что на iPhone в системной нет минуса и дроби.
     Она часть экрана и ничего не закрывает. Контрпримеру дробь не нужна, натуральному и минус */
  const NAMES = {'⌫': 'Стереть', '−': 'Минус', '/': 'Дробная черта', ',': 'Запятая'};
  function pad(q, tag = 'div') {
    const key = k => `<${tag === 'button' ? `button type="button" data-key="${k}"${NAMES[k] ? ` aria-label="${NAMES[k]}"` : ''}` : tag}>${k}</${tag}>`;
    const side = ['⌫', ...(q.domain === 'n' ? [] : ['−']), ...(q.kind === 'ctr' ? [] : ['/', ','])];
    return `<div class="pad" role="group" aria-label="Цифры"><div>${[...'1234567890'].map(key).join('')}</div><div>${side.map(key).join('')}</div></div>`;
  }

  /* Картинка видна целиком, пропорции свои, увеличение не больше двух раз */
  const picture = g => `<img src="${T.esc(g.url)}" alt="Картинка к вопросу" style="--r:${g.width / g.height};--m:${2 * g.width}px" draggable="false">`;

  /* Широкая картинка стоит над вариантами, остальные рядом с ними */
  function beside(q, extra) {
    const long = q.options?.some(o => !o.includes('$') && o.length > 12);
    const over = q.kind === 'est' ? q.view === 'line' : q.kind !== 'err' && q.kind !== 'hint' && q.image.width / q.image.height > (long ? 2.4 : 1.6);
    return `<div class="pb ${extra ? (over ? 'w' : 'h') : ''}"><div class="pic">${picture(q.image)}</div>${extra}</div>`;
  }

  const clock = q => `<span class="num" data-left>${q.seconds}</span>`;
  const count = at => `<span>${at.no} из ${at.total}</span>`;
  const scale = q => q.view === 'glass' ? `<span class="flask">${glass(q, null, {fit: true})}</span>` : `<div class="mida">${ruler(q)}</div>`;
  const blank = q => q.blank ? `<div class="mida blank">${q.blank}</div>` : '';
  const extra = q => q.options ? options(q) : q.hints ? hints(q) + blank(q) : q.kind === 'est' ? scale(q) : blank(q);

  /* Вопрос на общем экране: [классы, разметка] */
  function screen(q, at) {
    if (q.image || q.kind === 'err' || q.kind === 'hint' || q.options?.length > 4) {
      const top = `<div class="row top-row"><div>${count(at)}<p class="mid">${tx(q.text)}</p></div>${clock(q)}</div>`;
      return ['lv' + (q.image ? ' wh' : ''), top + (q.image ? beside(q, extra(q)) : extra(q))];
    }
    const top = `<div class="row">${count(at)}${clock(q)}</div>`, text = `<p class="big">${tx(q.text)}</p>`;
    if (q.kind !== 'est') return ['lv', top + text + extra(q)];
    return ['lv', top + (q.view === 'glass'
      ? `<div class="row grow">${text}${scale(q)}</div>` : text + scale(q))];
  }

  /* Вопрос на телефоне без управления: так его показывает редактор */
  function phone(q, at) {
    const top = `<div class="row">${count(at)}${clock(q)}</div><p class="q">${tx(q.text)}</p>`
      + (q.image ? `<div class="pic">${picture(q.image)}</div>` : '') + (q.kind === 'poll' ? '<p>Без очков</p>' : '');
    const send = '<span class="btn">Ответить</span>', cls = 'lv' + (q.image ? ' im wh' : '');
    if (q.options) return [cls, top + options(q)];
    if (q.kind === 'est') return [cls, top + `<div class="mida c">${(q.view === 'glass' ? glass : ruler)(q, null, {knob: true})}</div>` + send];
    if (q.fields !== undefined) return [cls, top + (q.hints ? hints(q) : '') + `<form class="mida mask" id="trial-form">${q.fields}</form><button class="btn" form="trial-form" ${q.fields ? '' : 'disabled'}>Проверить</button>`];
    return [cls, top + (q.hints ? hints(q) : '') + '<div class="mida"><span class="in">Число</span>'
      + (q.kind === 'near' ? '<p>Чем ближе, тем больше очков. Скорость не важна.</p>' : '') + '</div>' + pad(q) + send];
  }

  return {glass, ruler, liquid, lines, options, hints, pad, picture, screen, phone, LETTERS};
});
