"""Ответ по маске: «$x=${{number: 12}}» — текст с полями, в которые вводит участник.

Разбор, проверка, вид полей и заготовка из ответа — общие с заданиями
math.egor.am (assignments/checks/mask.py). Здесь только то, чего там нет:
игра не ждёт учителя, поэтому ответ либо верный, либо неверный, либо телефон
просит его исправить.
"""
import hashlib
import re
from functools import lru_cache

from django.core.cache import caches
from django.template.loader import render_to_string

from assignments.check_answer import FORMAT, OK, WRONG
from assignments.checks import (  # noqa: F401 — HELP показывает редактор
    HELP, check_mask, collect_values, draft_mask, parse_mask, render_fragments,
)
from assignments.checks.formulas import FormulaUnavailable, without_worker_wait
from assignments.checks.mask import CHOICE, ORDER, SET

PREFIX = 'a'
MAX_MASK = 2000
MAX_FIELDS = 10
MAX_VALUE = 200
NOT_CHECKED = 'Маску проверить не успели, сохраните ещё раз'


class MaskAnswerError(ValueError):
    """``empty``, ``bad_format``, ``unreadable`` или ``busy``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


@lru_cache(maxsize=256)
def _spec(text):
    return parse_mask(text)


def problems(text, cached_only=False):
    """Ошибки автора. Верные ответы внутри маски проверяет вычислитель, это
    доли секунды, поэтому итог запоминается: набор сохраняют много раз."""
    if not text.strip():
        return ['Создайте маску']
    if len(text) > MAX_MASK:
        return [f'Маска длиннее {MAX_MASK} знаков']
    key = 'quiz-mask:' + hashlib.sha256(text.encode()).hexdigest()
    found = caches['numeric'].get(key)
    if found is None:
        if cached_only:
            return [NOT_CHECKED]
        spec = parse_mask(text, validate_references=True)
        if any(slot.reference_unavailable for slot in spec.slots):
            return [NOT_CHECKED]
        found = [f'Маска: {error}' for error in spec.errors]
        if any(re.search(r'[$\\]', option) for slot in spec.slots if slot.kind == CHOICE for option in slot.options):
            found.append('Список не показывает формулы, запишите вариант знаками: x², ½')
        if len(spec.slots) > MAX_FIELDS:
            found.append(f'Не больше {MAX_FIELDS} полей в маске')
        caches['numeric'].set(key, found, 86400)
    return found


def _html(fragments, editable=False):
    return render_to_string('assignments/_mask.html', {'fragments': fragments, 'editable': editable}).strip()


def fields(text):
    """Поля для телефона. Верных ответов в разметке нет."""
    return _html(render_fragments(_spec(text), PREFIX), editable=True)


def filled(text, values=None):
    """Маска с ответами вместо полей; без них — с прочерками."""
    return _html(render_fragments(_spec(text), PREFIX, values))


def right(text):
    """Маска с верными ответами."""
    return filled(text, {slot.name: _reference(slot) for slot in _spec(text).slots})


def _reference(slot):
    if slot.kind == CHOICE:
        return slot.correct
    if slot.kind == ORDER:
        return '|'.join(map(str, range(len(slot.items))))
    return slot.reference or ('∅' if slot.kind == SET else '')


def clean(text, raw):
    """Поля формы с телефона → {имя поля: ответ}. Пустых полей быть не должно."""
    if not isinstance(raw, dict):
        raise MaskAnswerError('empty')
    form = {k: v for k, v in raw.items() if isinstance(v, str) and len(k) < 20}
    if any(len(v) > MAX_VALUE for v in form.values()):
        raise MaskAnswerError('unreadable')
    spec = _spec(text)
    values = collect_values(form, PREFIX, spec)
    for slot in spec.slots:
        value = values.get(slot.name, '')
        if not value or slot.kind == ORDER and '' in value.split('|'):
            raise MaskAnswerError('empty')
    return values


def is_correct(text, values):
    """Верны ли все поля. Запись, которую сервер не понял, — не ошибка участника:
    телефон просит её исправить. ``busy`` — вычислитель занят, надо повторить."""
    try:
        with without_worker_wait():
            verdict, checks = check_mask(_spec(text), values)
    except FormulaUnavailable:
        raise MaskAnswerError('busy') from None
    if FORMAT in checks.values():
        raise MaskAnswerError('bad_format')
    if verdict not in (OK, WRONG):
        raise MaskAnswerError('unreadable')
    return verdict == OK


def draft(answer, condition):
    """Маска по верному ответу; пустая строка — вид ответа не распознан."""
    answer = answer.strip()
    with without_worker_wait():
        found = draft_mask(answer, condition) or draft_mask(answer, '')
    # «10 см» и «30%»: в заданиях такие ответы записывают формулой, в викторине — просто текстом
    unit = re.fullmatch(r'(-?\d+(?:[.,/]\d+)?)\s*([%°]|[а-яё][а-яё./²³ ]{0,30})', answer, re.I)
    return found or (f'{{{{number: {unit[1]}}}}} {unit[2]}' if unit else '')

