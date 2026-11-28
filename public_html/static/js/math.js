// Рендер математики KaTeX внутри элементов с классом .math-content.
// Команды egor.sty, которых KaTeX не знает, остаются текстом (throwOnError:false).
// Десятичную запятую (0,6) защищаем как {,}: иначе KaTeX ставит пробел.
// Нужно и здесь: часть шаблонов кладёт сырой TeX в .math-content без web_text.
function protectDecimalCommas(html) {
  return html.replace(
    /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\$[^$]*\$|\\\([\s\S]*?\\\))/g,
    function (math) {
      return math.replace(/(\d),(\d)/g, '$1{,}$2');
    }
  );
}

// Тот же рендер для разметки, вставленной скриптами (превью маски и т.п.)
var renderedMathContents = new WeakMap();
function renderMathContent(el) {
  if (typeof renderMathInElement !== 'function') return;
  if (el.closest('.ws-answers[hidden]')) return;
  if (renderedMathContents.get(el) === el.innerHTML) return;
  el.innerHTML = protectDecimalCommas(el.innerHTML);
  renderMathInElement(el, {
    delimiters: [
      {left: '$$', right: '$$', display: true},
      {left: '\\[', right: '\\]', display: true},
      {left: '$', right: '$', display: false},
      {left: '\\(', right: '\\)', display: false},
    ],
    // Команды egor.sty, которых KaTeX не знает
    macros: {'\\degr': '^{\\circ}', '\\divby': '\\mathrel{\\mathchoice{\\footnotesize\\varvdots}{\\footnotesize\\varvdots}{\\scriptscriptstyle\\varvdots}{\\scriptscriptstyle\\varvdots}}'},
    throwOnError: false,
  });
  glueMathPunctuation(el);
  // Запоминаем результат, а не флаг: после редактирования рендер нужен снова.
  renderedMathContents.set(el, el.innerHTML);
}

// Знак после формулы («$A_1B_1C_1$.») не переносится на строку один: браузер
// разрешает разрыв после формулы KaTeX (inline-block), а нулевой «склеивающий»
// символ (U+2060) Chrome не учитывает. Формулу и знаки за ней оборачиваем в
// .math-glue (white-space: nowrap, screens/math-glue.css). Только короткие
// формулы — до MATH_GLUE_MAX_BASES частей .base: длинную формулу KaTeX
// переносит внутри по знакам «=», «+», и nowrap лишил бы её этого.
var MATH_GLUE_MAX_BASES = 3;
var MATH_GLUE_PUNCT = /^[.,;:!?)\]»…%]+/;
function glueMathPunctuation(el) {
  el.querySelectorAll('.katex').forEach(function (katexEl) {
    var formula = katexEl.parentElement;
    if (!formula || formula === el || katexEl.closest('.katex-display')) return;
    if (formula.parentElement && formula.parentElement.classList.contains('math-glue')) return;
    var next = formula.nextSibling;
    if (!next || next.nodeType !== Node.TEXT_NODE) return;
    var match = MATH_GLUE_PUNCT.exec(next.data);
    if (!match) return;
    if (katexEl.querySelectorAll('.katex-html > .base').length > MATH_GLUE_MAX_BASES) return;
    if (next.data.length > match[0].length) next.splitText(match[0].length);
    var glue = document.createElement('span');
    glue.className = 'math-glue';
    formula.parentNode.insertBefore(glue, formula);
    glue.appendChild(formula);
    glue.appendChild(next);
  });
}

// Ленивый рендер больших страниц (быстродействие 11.2026): на книжном листке
// 6 800 формул, и рендер всех сразу держал DOMContentLoaded ~5 с. Если блоков
// .math-content больше LAZY_THRESHOLD, сразу рендерятся только блоки в
// пределах LAZY_SCREENS экранов от видимой области, остальные —
// IntersectionObserver'ом при приближении (запас — тот же rootMargin).
// Маленькие страницы ведут себя как раньше: всё сразу, наблюдателя нет.
// До рендера блок показывает исходный TeX ($…$): поиск по странице (Ctrl-F)
// найдёт его, копирование даст тот же $…$, что katex_copy.js делает из формул.
var LAZY_THRESHOLD = 300;
var LAZY_SCREENS = 1.5;
var lazyMathObserver = null;
var lazyMathPending = new Set();

function observeMathContent(el) {
  if (!lazyMathObserver) { renderMathContent(el); return; }
  lazyMathPending.add(el);
  lazyMathObserver.observe(el);
}

function renderLazyMath(el) {
  if (lazyMathObserver) lazyMathObserver.unobserve(el);
  lazyMathPending.delete(el);
  renderMathContent(el);
}

// Все отложенные блоки сразу — перед печатью и для снимков целиком
function renderAllMath(root) {
  if (root) {
    root.querySelectorAll('.math-content').forEach(renderLazyMath);
    if (root.matches && root.matches('.math-content')) renderLazyMath(root);
    return;
  }
  Array.from(lazyMathPending).forEach(renderLazyMath);
}

function startLazyMath(blocks) {
  lazyMathObserver = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (entry.isIntersecting) renderLazyMath(entry.target);
    });
  }, {rootMargin: Math.round(LAZY_SCREENS * 100) + '% 0px'});
  // Положение всех блоков читается до первого рендера: каждый рендер меняет
  // раскладку, и чередование чтения с записью стоило бы 6 800 перерасчётов
  var margin = window.innerHeight * LAZY_SCREENS;
  var near = blocks.map(function (el) {
    var rect = el.getBoundingClientRect();
    // Скрытый блок (display:none, размеров нет) рендерится сразу, как раньше:
    // наблюдатель его не увидит, а показать его может любой скрипт
    return (rect.width === 0 && rect.height === 0)
      || (rect.bottom > -margin && rect.top < window.innerHeight + margin);
  });
  blocks.forEach(function (el, index) {
    if (near[index]) renderMathContent(el); else observeMathContent(el);
  });
  window.addEventListener('beforeprint', function () { renderAllMath(); });
}

window.EgorMath = {
  render: renderMathContent,
  observe: observeMathContent,
  renderAll: renderAllMath,
  isLazy: function () { return lazyMathObserver !== null; },
};

document.addEventListener('DOMContentLoaded', function () {
  var blocks = Array.from(document.querySelectorAll('.math-content'));
  if (blocks.length > LAZY_THRESHOLD && typeof IntersectionObserver === 'function') {
    startLazyMath(blocks);
  } else {
    blocks.forEach(renderMathContent);
  }
});
