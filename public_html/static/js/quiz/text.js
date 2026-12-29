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

  /* Длинная формула ужимается до ширины своего места. Если она стала бы мельче
     80%, варианты встают в один столбец на телефоне и в два на общем экране. */
  function fit(el) {
    const size = k => parseFloat(getComputedStyle(k).fontSize);
    const go = () => {
      let min = 1;
      for (const k of el.querySelectorAll('.katex')) {
        k.style.fontSize = '';
        const box = k.closest('.o,p,li>span,b');
        if (!box) continue;
        const w = k.getBoundingClientRect().width, room = box.clientWidth;
        if (room && w > room) {
          const f = Math.max(.5, room / w * .98);
          k.style.fontSize = size(k) * f + 'px';
          if (box.matches('.o')) min = Math.min(min, f);
        }
        if (!box.matches('.o')) continue;
        const h = Math.max(...[...k.querySelectorAll('.base')].map(b => b.getBoundingClientRect().height));
        const high = box.parentElement.clientHeight - 10;
        if (high > 0 && h > high) k.style.fontSize = size(k) * high / h + 'px';
      }
      return min;
    };
    const options = el.querySelector('.an'), wide = el.querySelector('.pb.w');
    options?.classList.remove('l', 'two');
    if (go() < .8 && options) {
      if (el.closest('.ph')) options.classList.add('l');
      else if (wide) options.classList.add('two');
      go();
    }
  }

  return {render, maths, badFormulas, formulaAt, number, format, plural, esc, fit};
});
