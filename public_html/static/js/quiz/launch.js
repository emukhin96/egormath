/* Окно «Новая игра»: кнопка с data-launch называет адрес запуска набора */
(function () {
  'use strict';
  const box = document.getElementById('launch');
  document.addEventListener('click', e => {
    const open = e.target.closest('[data-launch]');
    if (open) { box.querySelector('form').action = open.dataset.launch; box.showModal(); }
    if (e.target.closest('[data-shut]')) box.close();
  });
})();
