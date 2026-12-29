"""Двенадцать типов вопросов: ошибки автора, ответ участника, что видно на экранах.

Вопрос здесь — словарь с полями ``kind, text, seconds, double, explanation,
data``: таким его хранит и набор, и копия в раунде. Поля ``data``:

* ``tf``   — ``answer``: 0 «Верно», 1 «Неверно»;
* ``one``, ``err`` — ``options`` и ``answer``, номер варианта с нуля;
* ``num``, ``near`` — ``answer``, число в записи автора («12,5», «1/2»);
* ``word`` — ``answer``: слово, другие верные записи через «|»;
* ``list`` — ``options`` и ``answer``, как у ``one``, но выбор в выпадающем списке;
* ``est``  — ``answer``, ``label``, ``from``, ``to``, ``parts``, ``view``;
* ``ctr``  — ``condition`` (quiz/condition.py) и ``domain``: ``n`` или ``z``;
* ``hint`` — ``hints`` и ``answer``;
* ``mask`` — ``answer``, ответ словами автора, и ``mask`` (quiz/masks.py);
* ``poll`` — ``options``.

У ``num``, ``hint``, ``word`` и ``list`` бывает и своя ``mask``: тогда верный ответ
задаёт она. Без неё слово и список собирает в маску ``mask_text``, а число
вводят в обычное поле.

Ответ участника хранится в JSON: номер варианта или целое число — как int,
остальные числа — строкой точной дроби («25/2»), поля маски — словарём.
"""
import math
import re
from fractions import Fraction

from . import masks
from .condition import (
    MAX_COUNTEREXAMPLE, ConditionBusy, ConditionError, ConditionTooHard, TooBig, find, matches, parse_number,
)
from .models import Kind

# Типы, у которых ответ бывает верным и неверным; только они меняют серию
EXACT = {Kind.TRUE_FALSE, Kind.ONE, Kind.NUMBER, Kind.ERROR, Kind.COUNTER, Kind.HINTS, Kind.WORD, Kind.LIST, Kind.MASK}
# Типы, у которых автор может задать маску
WITH_MASK = {Kind.NUMBER, Kind.HINTS, Kind.WORD, Kind.LIST, Kind.MASK}
CHOICE = {Kind.TRUE_FALSE, Kind.ONE, Kind.ERROR, Kind.POLL}
TRUE_FALSE = ['Верно', 'Неверно']

MAX_TEXT = 1000
MAX_OPTION = 200
# Столько букв и цветов есть у вариантов (static/js/quiz/draw.js, LETTERS)
MAX_OPTIONS = 8
NEED_NUMBER = 'Введите число, например 12,5 или 1/2'


class AnswerError(ValueError):
    """Ответ не принят: ``not_number``, ``wrong_domain``, ``too_big``, ``bad_choice``
    и коды ``masks.MaskAnswerError``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# --- Поля каждого типа ---

_FIELDS = {
    Kind.TRUE_FALSE: {'answer': int},
    Kind.ONE: {'options': list, 'answer': int},
    Kind.NUMBER: {'answer': str, 'mask': str},
    Kind.WORD: {'answer': str, 'mask': str},
    Kind.LIST: {'options': list, 'answer': int, 'mask': str},
    Kind.NEAREST: {'answer': str},
    Kind.ESTIMATE: {'answer': str, 'label': str, 'from': str, 'to': str, 'parts': int, 'view': str},
    Kind.ERROR: {'options': list, 'answer': int},
    Kind.COUNTER: {'condition': str, 'domain': str},
    Kind.HINTS: {'hints': list, 'answer': str, 'mask': str},
    Kind.MASK: {'answer': str, 'mask': str},
    Kind.POLL: {'options': list},
}


def clean_data(kind, data, clean_text):
    """Только известные поля и только нужного вида: в базу не попадает
    ничего другого. Чужое значение становится пустым, о нём скажет ``errors``."""
    data, cleaned = data if isinstance(data, dict) else {}, {}
    for name, sort in _FIELDS[kind].items():
        value = data.get(name)
        if sort is int:
            cleaned[name] = value if _is_int(value) and abs(value) < 1000 else None
        elif sort is str:
            cleaned[name] = clean_text(value)
        else:
            cleaned[name] = [clean_text(item) for item in value[:20]] if isinstance(value, list) else []
    return cleaned


def mask_text(q):
    """Маска вопроса; пустая строка — ответ вводят без маски."""
    kind, data = q['kind'], q['data']
    own = data.get('mask') or ''
    if kind not in WITH_MASK or own.strip():
        return own if kind in WITH_MASK else ''
    if kind == Kind.WORD:
        return f"{{{{word: {data['answer']}}}}}"
    if kind == Kind.LIST:
        return '{{choice: %s}}' % '|'.join('*' * (i == data['answer']) + item for i, item in enumerate(data['options']))
    return ''


# --- Ошибки автора ---

def errors(q, hurry=False):
    """Что мешает запустить набор с этим вопросом; пустой список — готов.
    ``hurry`` — новых подборов контрпримеров уже не начинать."""
    found = []
    text, explanation, data = q.get('text') or '', q.get('explanation') or '', q.get('data')
    if not str(text).strip():
        found.append('Напишите вопрос')
    if len(str(text)) > MAX_TEXT:
        found.append(f'Вопрос длиннее {MAX_TEXT} знаков')
    if len(str(explanation)) > MAX_TEXT:
        found.append(f'Пояснение длиннее {MAX_TEXT} знаков')
    if not _is_int(q.get('seconds')) or not 5 <= q['seconds'] <= 300:
        found.append('Время от 5 до 300 секунд')
    kind = q.get('kind')
    check = _CHECKS.get(kind) if isinstance(kind, str) else None
    if check is None:
        return found + ['Выберите тип вопроса']
    data = data if isinstance(data, dict) else {}
    if kind in WITH_MASK and str(data.get('mask') or '').strip():
        # Верный ответ задан в маске, отдельное поле ответа не нужно
        rest = _check_hint_items(data) if kind == Kind.HINTS else []
        return found + rest + masks.problems(str(data['mask']), cached_only=hurry)
    return found + (check(data, hurry) if kind == Kind.COUNTER else check(data))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _items(data, key):
    items = data.get(key)
    if not isinstance(items, list):
        return []
    return [item if isinstance(item, str) else '' for item in items]


def _number(data, key='answer'):
    value = data.get(key)
    return None if value is None or isinstance(value, bool) else parse_number(value)


def _check_items(items, few, limit, many, blank, long):
    if len(items) < 2:
        return [few]
    found = []
    if len(items) > limit:
        found.append(many)
    if any(not item.strip() for item in items):
        found.append(blank)
    if any(len(item) > MAX_OPTION for item in items):
        found.append(long)
    return found


def _check_options(data):
    return _check_items(_items(data, 'options'), 'Нужны хотя бы два варианта', MAX_OPTIONS, f'Не больше {MAX_OPTIONS} вариантов',
                        'Заполните пустые варианты', f'Вариант длиннее {MAX_OPTION} знаков')


def _check_choice(data, count, message):
    answer = data.get('answer')
    return [] if _is_int(answer) and 0 <= answer < count else [message]


def _check_one(data):
    return _check_options(data) + _check_choice(data, len(_items(data, 'options')), 'Отметьте верный вариант')


def _check_error(data):
    lines = _items(data, 'options')
    return (_check_items(lines, 'Нужны хотя бы две строки', 6, 'Не больше 6 строк',
                         'Заполните пустые строки', f'Строка длиннее {MAX_OPTION} знаков')
            + _check_choice(data, len(lines), 'Отметьте строку с ошибкой'))


def _check_number(data):
    return [NEED_NUMBER] if _number(data) is None else []


def _check_estimate(data):
    found = _check_number(data)
    start, end, answer = _number(data, 'from'), _number(data, 'to'), _number(data)
    if start is None or end is None:
        found.append('Введите концы шкалы')
    elif start >= end:
        found.append('Конец шкалы должен быть больше начала')
    elif answer is not None and not start <= answer <= end:
        found.append('Верное значение должно лежать на шкале')
    if not _is_int(data.get('parts')) or not 2 <= data['parts'] <= 20:
        found.append('Частей шкалы от 2 до 20')
    if data.get('view') not in ('line', 'glass'):
        found.append('Выберите ползунок или стакан')
    label = data.get('label', '')
    if not isinstance(label, str) or len(label) > MAX_OPTION:
        found.append(f'Подпись длиннее {MAX_OPTION} знаков')
    return found


def check_counter(data, hurry=False):
    if data.get('domain') not in ('n', 'z'):
        return ['Выберите натуральные или целые числа']
    try:
        numbers = find(str(data.get('condition') or ''), data['domain'], cached_only=hurry)
    except ConditionBusy:
        return ['Условие проверить не успели, сохраните ещё раз']
    except ConditionTooHard:
        return ['Условие слишком сложное, упростите его']
    except ConditionError:
        return ['Исправьте условие']
    return [] if numbers else ['До 2000 ничего не подошло']


def _check_hint_items(data):
    return _check_items(_items(data, 'hints'), 'Нужны хотя бы две подсказки', 5, 'Не больше 5 подсказок',
                        'Заполните пустые подсказки', f'Подсказка длиннее {MAX_OPTION} знаков')


def _check_word(data):
    answer = data.get('answer')
    if not isinstance(answer, str) or not all(item.strip(' .') for item in answer.split('|')):
        return ['Введите верный ответ']
    if re.search(r'[{}$\\]', answer):
        return ['В ответе не должно быть знаков { } $ \\']
    return [f'Ответ длиннее {MAX_OPTION} знаков'] if len(answer) > MAX_OPTION else []


def _check_list(data):
    items = _items(data, 'options')
    found = (_check_items(items, 'Нужны хотя бы два варианта', MAX_OPTIONS, f'Не больше {MAX_OPTIONS} вариантов',
                          'Заполните пустые варианты', f'Вариант длиннее {MAX_OPTION} знаков')
             + _check_choice(data, len(items), 'Отметьте верный вариант'))
    if any(re.search(r'[{}$\\|]|^\s*\*', item) for item in items):
        found.append('Список не показывает формулы, запишите вариант знаками: x², ½')
    if len({item.strip() for item in items}) < len(items):
        found.append('Варианты повторяются')
    return found


_CHECKS = {
    Kind.TRUE_FALSE: lambda data: _check_choice(data, 2, 'Отметьте верный вариант'),
    Kind.ONE: _check_one,
    Kind.NUMBER: _check_number,
    Kind.NEAREST: _check_number,
    Kind.ESTIMATE: _check_estimate,
    Kind.ERROR: _check_error,
    Kind.COUNTER: check_counter,
    Kind.HINTS: lambda data: _check_hint_items(data) + _check_number(data),
    Kind.WORD: _check_word,
    Kind.LIST: _check_list,
    # Ответ нужен только редактору, чтобы создать маску
    Kind.MASK: lambda data: masks.problems(''),
    Kind.POLL: _check_options,
}


# --- Ответ участника ---

def options(q):
    return TRUE_FALSE if q['kind'] == Kind.TRUE_FALSE else q['data']['options']


def clean_answer(q, raw):
    """Ответ с телефона → значение для ``Answer.value`` или ``AnswerError``."""
    kind, data = q['kind'], q['data']
    if kind in CHOICE:
        if not _is_int(raw) or not 0 <= raw < len(options(q)):
            raise AnswerError('bad_choice')
        return raw
    if mask_text(q):
        try:
            return masks.clean(mask_text(q), raw)
        except masks.MaskAnswerError as error:
            raise AnswerError(error.code) from None
    if kind == Kind.ESTIMATE and isinstance(raw, float):
        # Ползунок присылает число JS: мелкое в записи 1e-05 parse_number не читает
        number = Fraction(raw) if math.isfinite(raw) else None
    else:
        number = None if raw is None or isinstance(raw, bool) else parse_number(raw)
    if number is None:
        raise AnswerError('not_number')
    if kind == Kind.COUNTER:
        if number.denominator != 1 or (data['domain'] == 'n' and number < 1):
            raise AnswerError('wrong_domain')
        if abs(number) > MAX_COUNTEREXAMPLE:
            raise AnswerError('too_big')
        try:
            matches(data['condition'], int(number))
        except TooBig:
            # Проверить число нельзя: просим другое, а не засчитываем ошибку
            raise AnswerError('too_big') from None
        return int(number)
    if kind == Kind.ESTIMATE:
        number = _on_scale(q, number)
    return str(number)


def _on_scale(q, number):
    """Концы вроде 1/3 экран знает приближённо, поэтому край шкалы — с допуском."""
    start, end, slack = _number(q['data'], 'from'), _number(q['data'], 'to'), scale(q) / 1000
    if not start - slack <= number <= end + slack:
        raise AnswerError('bad_choice')
    return min(max(number, start), end)


def is_correct(q, value):
    """``None`` у «Ближе всех», прикидки и опроса: верных и неверных там нет."""
    if q['kind'] not in EXACT:
        return None
    if mask_text(q):
        try:
            return masks.is_correct(mask_text(q), value)
        except masks.MaskAnswerError as error:
            raise AnswerError(error.code) from None
    if q['kind'] in CHOICE:
        return value == q['data']['answer']
    if q['kind'] == Kind.COUNTER:
        return matches(q['data']['condition'], value)
    return Fraction(value) == _number(q['data'])


def deviation(q, value):
    """Отклонение от точного значения — «Ближе всех» и прикидка."""
    return abs(Fraction(value) - _number(q['data']))


def scale(q):
    """Длина шкалы прикидки."""
    return _number(q['data'], 'to') - _number(q['data'], 'from')


# --- Что видно на экранах ---

def price(q, opened):
    """Цена верного ответа, когда открыто ``opened`` подсказок: от 1000 до 400."""
    last = len(q['data']['hints']) - 1
    return _round(1000 - Fraction(600 * (opened - 1), last))


def _round(x):
    """Округление половины вверх, как ``Math.round`` в прототипе."""
    return int((x + Fraction(1, 2)) // 1)


def public(q, opened):
    """Вопрос для телефона и общего экрана до разбора. Только перечисленные
    поля: верный ответ, пояснение, подпись точного значения, условие и
    закрытые подсказки сюда не попадают."""
    kind, data = q['kind'], q['data']
    shown = {'kind': kind, 'text': q['text'], 'seconds': q['seconds'], 'double': q['double']}
    if kind in CHOICE:
        shown['options'] = options(q)
    elif kind == Kind.ESTIMATE:
        shown.update({'from': float(_number(data, 'from')), 'to': float(_number(data, 'to')),
                      'parts': data['parts'], 'view': data['view']})
    elif kind == Kind.COUNTER:
        shown['domain'] = data['domain']
    elif kind == Kind.HINTS:
        shown.update(hints=data['hints'][:opened], hints_total=len(data['hints']),
                     price=price(q, opened) * (2 if q['double'] else 1))
    if mask := mask_text(q):
        # Без своей маски вокруг поля нет текста: прочерк на общем экране ничего не сказал бы
        shown.update(fields=masks.fields(mask), blank=masks.filled(mask) if (data.get('mask') or '').strip() else '')
    return shown


def display(q, value):
    """Ответ участника для экранов: поля маски — готовой разметкой, остальное как есть."""
    return masks.filled(mask_text(q), value) if value is not None and mask_text(q) else value


def reveal(q):
    """Что экраны получают на разборе в дополнение к ``public``."""
    kind, data = q['kind'], q['data']
    if kind == Kind.POLL:
        answer = None
    elif kind in CHOICE:
        answer = data['answer']
    elif mask_text(q):
        answer = masks.right(mask_text(q))
    elif kind == Kind.COUNTER:
        answer = find(data['condition'], data['domain'], 1)[0]
    else:
        answer = float(_number(data))
    shown = {'answer': answer, 'explanation': q['explanation']}
    if kind == Kind.ESTIMATE:
        shown['label'] = data.get('label') or ''
    if kind == Kind.HINTS:
        shown['hints'] = data['hints']
    return shown
