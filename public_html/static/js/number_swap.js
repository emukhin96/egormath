/* Подмена чисел в скопированном условии: задания и самостоятельные
   (work_activity.js), викторина (quiz/guard.js). Тесты: tools/test_quiz.js */
(function (root, make) {
  if (typeof module === 'object') module.exports = make();
  else root.EgorSwap = make();
})(typeof window === 'undefined' ? this : window, function () {
  'use strict';
  // Подмена чисел: показатели степени, индексы, номера точек (A1), 0, 1 и
  // «круглые» углы не трогаем — условие остаётся правдоподобным, но ответ по
  // нему другой. Одно и то же число на странице подменяется одинаково.
  const swaps = new Map();
  const KEEP = new Set(['0', '1', '90', '180', '360', '100']);
  function randomInt(low, high) { return low + Math.floor(Math.random() * (high - low + 1)); }
  function swapInteger(digits) {
    const value = Number(digits);
    if (digits.length === 1) {
      let other = value;
      while (other === value) other = randomInt(2, 9);
      return String(other);
    }
    const low = 10 ** (digits.length - 1), high = 10 ** digits.length - 1;
    const step = Math.max(1, Math.round(value * 0.15));
    for (let tries = 0; tries < 20; tries++) {
      const other = value + randomInt(1, step) * (Math.random() < 0.5 ? -1 : 1);
      if (other >= low && other <= high && other !== value) return String(other);
    }
    return String(value === high ? value - 1 : value + 1);
  }
  function candidate(token) {
    const match = token.match(/^(\d+)([.,])(\d+)$/);
    if (!match) return swapInteger(token);
    if (Number(match[1]) >= 2) return swapInteger(match[1]) + match[2] + match[3];
    // 0,25 → 0,29: меняется последняя цифра дробной части
    const last = match[3].slice(-1);
    let other = last;
    while (other === last) other = String(randomInt(1, 9));
    return match[1] + match[2] + match[3].slice(0, -1) + other;
  }
  function swapNumber(token) {
    if (KEEP.has(token)) return token;
    if (!swaps.has(token)) {
      // Разные числа условия не должны совпасть после подмены
      const used = new Set([...swaps.keys(), ...swaps.values()]);
      let other = candidate(token);
      for (let tries = 0; tries < 10 && used.has(other); tries++) other = candidate(token);
      swaps.set(token, other);
    }
    return swaps.get(token);
  }
  function swapNumbers(text) {
    return text.replace(/\d+(?:[.,]\d+)?/g, (token, offset) => {
      const before = text.slice(Math.max(0, offset - 7), offset);
      if (/(\^|_)\{?$|\\sqrt\[$|[A-Za-zА-Яа-яЁё]$/.test(before)) return token;
      return swapNumber(token);
    });
  }

  return {swapNumbers};
});
