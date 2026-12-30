/* Текст с формулами $…$, числа и слова. Без DOM, кроме fit(). Есть тесты: tools/test_quiz.js */
(function (root, make) {
  if (typeof module === 'object') module.exports = make(() => require('../../vendor/katex/katex.min.js'));
  else root.QuizText = make(() => root.katex);
})(typeof window === 'undefined' ? this : window, function (katex) {
  'use strict';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');

  /* Кусок «\$» или формула вместе со знаком после неё: знак не переносится на новую строку */
  const PARTS = /(\\\$|\$(?:\\.|[^$\\])+\$[.,;:!?)»]*)/;
  const FORMULA = /^\$((?:\\.|[^$\\])+)\$([^$]*)$/;
  const seen = new Map();

  function tex(source, big) {
    // Десятичная запятая: без скобок KaTeX ставит после неё пробел
    const s = source.replace(/(\d),(?=\d)/g, '$1{,}');
    return katex().renderToString((big ? '\\displaystyle ' : '') + s, {throwOnError: true, strict: false, maxSize: 20});
  }

  function render(text) {
    const s = String(text ?? '');
    if (seen.has(s)) return seen.get(s);
    const whole = /^\$(?:\\.|[^$\\])+\$$/.test(s.trim());
    const html = s.split(PARTS).map((part, i) => {
      if (!(i % 2)) return esc(part).replace(/\n/g, '<br>');
      if (part === '\\$') return '$';
      const m = part.match(FORMULA);
      try { return `<span class="fx">${tex(m[1], whole)}${esc(m[2])}</span>`; } catch { return esc(part); }
    }).join('');
    if (seen.size > 500) seen.clear();
    seen.set(s, html);
    return html;
  }

  /* Формулы внутри готовой разметки маски: рисуем только текстовые куски */
  function maths(root) {
    for (const mask of root.querySelectorAll('.mask-answer')) {
      const walk = document.createTreeWalker(mask, 4), texts = [];
      while (walk.nextNode()) if (walk.currentNode.data.includes('$') && !walk.currentNode.parentElement.closest('math-field')) texts.push(walk.currentNode);
      for (const node of texts) {
        const span = document.createElement('span');
        span.innerHTML = render(node.data);
        node.replaceWith(span);
      }
      for (const value of mask.querySelectorAll('.mask-value')) {
        if (/^-[\d.,/]+$/.test(value.textContent.trim())) value.textContent = value.textContent.replace('-', '−');
      }
      /* «x₂ =» не отрывается от своего поля при переносе строки */
      for (const slot of mask.querySelectorAll('.mask-slot')) {
        const text = slot.previousElementSibling, label = text?.matches('.mask-text') && [...text.querySelectorAll('.fx')].pop();
        if (!label || label.nextSibling?.data?.trim() || label.nextElementSibling) continue;
        const line = document.createElement('span');
        line.className = 'mask-line';
        slot.before(line);
        line.append(label, slot);
      }
    }
  }

  /* Формулы, которые KaTeX не читает, и знак доллара без пары */
  function badFormulas(text) {
    return String(text ?? '').split(PARTS).flatMap((part, i) => {
      if (!(i % 2)) return part.includes('$') ? [part.slice(part.indexOf('$')).trim()] : [];
      if (part === '\\$') return [];
      const m = part.match(FORMULA);
      try { tex(m[1]); return []; } catch { return [`$${m[1]}$`]; }
    });
  }

  /* Что откроет кнопка «Формула»: формулу под курсором или пустое место */
  function formulaAt(value, start, end) {
    for (const m of value.matchAll(/\\\$|\$((?:\\.|[^$\\])+)\$/g)) {
      if (m[1] && m.index < start && start < m.index + m[0].length) return {from: m.index, to: m.index + m[0].length, tex: m[1]};
    }
    return {from: start, to: end, tex: ''};
  }

  /* «12,5», «1/2», «604 800» → число, иначе null. Разбор на сервере: quiz/condition.py, parse_number */
  function number(text) {
    const s = String(text ?? '').replace(/\s/g, '').replace(',', '.').replace('−', '-');
    if (/^-?\d{1,30}(\.\d{1,30})?$/.test(s)) return +s;
    const m = s.match(/^(-?\d{1,30})\/(\d{1,30})$/);
    return m && +m[2] ? m[1] / m[2] : null;
  }
  function format(n, digits = 3) {
    const ten = 10 ** digits, [whole, part] = String(Math.round(n * ten) / ten).split('.');
    return whole.replace(/\B(?=(\d{3})+$)/g, ' ') + (part ? ',' + part : '');
  }
  function plural(n, one, few, many) {
    const a = Math.abs(n) % 100, b = a % 10;
    return a > 10 && a < 20 ? many : b === 1 ? one : b > 1 && b < 5 ? few : many;
  }

  /* Экран вопроса целиком помещается в окно. Сначала длинная формула ужимается до
     ширины своего места; если она стала бы мельче 80%, варианты встают в один столбец
     на телефоне и в два на общем экране. Затем уменьшаются плашки и текст. */
  const size = k => parseFloat(getComputedStyle(k).fontSize);
  function formulas(el) {
    let min = 1;
    for (const k of el.querySelectorAll('.katex')) {
      k.style.fontSize = '';
      k.classList.remove('wrap');
      const box = k.closest('.o,p,li>span,b');
      if (!box) continue;
      const w = k.getBoundingClientRect().width, room = box.clientWidth;
      if (room && w > room) {
        const f = room / w * .98, base = size(k);
        if (box.matches('.o')) min = Math.min(min, f);
        k.style.fontSize = base * Math.max(.5, f) + 'px';
        if (f >= .5) continue;
        // Вдвое мельче и всё равно не влезает: переносится по знакам, как в тексте
        k.classList.add('wrap');
        const part = Math.max(...[...k.querySelectorAll('.base')].map(b => b.getBoundingClientRect().width)) / .5;
        k.style.fontSize = base * Math.min(.7, room / part * .98) + 'px';
      }
    }
    return min;
  }
  /* Не помещается: содержимое выше окна или картинка сжата в полоску */
  function crowded(el) {
    const main = el.querySelector('.pb');
    if (el.scrollHeight > el.clientHeight + 1 || main && main.scrollHeight > main.clientHeight + 1) return true;
    const pic = el.querySelector('.pic'), img = pic?.querySelector('img');
    return !!img && pic.clientHeight < el.clientHeight * (el.closest('.ph') ? .3 : .24) && img.clientWidth < pic.clientWidth - 2 && img.clientWidth < parseFloat(img.style.getPropertyValue('--m')) - 2;
  }
  function fit(el) {
    const options = el.querySelector('.an'), wide = el.querySelector('.pb.w'), phone = !!el.closest('.ph');
    el.style.removeProperty('--k');
    options?.classList.remove('l', 'two', 'tight', 'small');
    if (formulas(el) < .8 && options) {
      if (phone) options.classList.add('l');
      else if (wide) options.classList.add('two');
      formulas(el);
    }
    if (phone ? !options : !el.closest('.scr')) return;
    const steps = phone ? ['tight', 'small', .92, .84] : [.95, .9, .85, .8, .75, .7, .65, .6, .55];
    for (const step of steps) {
      if (!crowded(el)) break;
      if (typeof step === 'string') options.classList.add(step);
      else el.style.setProperty('--k', step);
      formulas(el);
    }
  }

  /* Шрифты формул загружаются до вопроса: иначе варианты сдвинулись бы под пальцем */
  function loadFonts() {
    for (const font of document.fonts || []) if (/KaTeX_(Main|Math|Size\d|AMS)/.test(font.family)) font.load().catch(() => {});
  }

  return {render, maths, badFormulas, formulaAt, number, format, plural, esc, fit, loadFonts};
});
