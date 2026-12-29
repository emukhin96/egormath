"""Маска ответа ученика: авторский шаблон вида
``Меньшая сторона равна {{number: 10}} см``.

Слот открывается только последовательностью ``{{имя_типа:`` — в LaTeX такого
не бывает, поэтому ``\\frac{1}{x^{2}}`` в тексте маски не путается со слотом.
Закрывающие ``}}`` ищутся с подсчётом баланса фигурных скобок (экранированные
``\\{`` ``\\}`` не считаются), так что внутри слота можно писать любой LaTeX.

Разделители: варианты ``choice`` — ``|``, правильный помечен ``*``;
несколько значений (пары, элементы множества) — ``;`` (запятая занята
десятичной дробью).

Таблица — подряд идущие строки вида ``| $AA_1$ | $DC$ | {{number: 1}} |``;
строка ``|---|---|`` обязательна: под шапкой или первой строкой, если
шапки нет. Ячейка — тот же текст со слотами;
``|`` внутри слота и формулы ячейку не делит, ``\\|`` — буквальная черта.
"""
import hashlib
import random
import re
from dataclasses import dataclass, field

from ..check_answer import (FORMAT, OK, UNKNOWN, WRONG, _compact, function_fraction_reading,
                            normalize, unrecognized_function)
from . import expressions, sets, formats, series, formulas

NUMBER = 'number'
DIGITS = 'digits'
DECIMAL = 'decimal'
RATIO = 'ratio'
PROPORTION = 'proportion'
CHOICE = 'choice'
SIMPLIFY = 'simplify'
FACTOR = 'factor'
PAIR = 'pair'
SET = 'set'
EQUATION = 'equation'
RANGE = 'range'
SERIES = 'series'
ORDER = 'order'
EXPRESSION = 'expression'
EXPRESSIONS = 'expressions'
WORD = 'word'

KINDS = {
    NUMBER: 'число',
    DIGITS: 'последовательность цифр',
    DECIMAL: 'десятичное число',
    RATIO: 'отношение с заданным порядком',
    PROPORTION: 'отношение с допустимой перестановкой',
    CHOICE: 'выбор из вариантов',
    SIMPLIFY: 'выражение для упрощения',
    FACTOR: 'разложение на множители',
    PAIR: 'упорядоченная пара (пары)',
    SET: 'конечное множество чисел',
    EQUATION: 'уравнение',
    RANGE: 'числовое множество',
    SERIES: 'серии корней с периодом, кратным π',
    ORDER: 'расставить в порядке',
    EXPRESSION: 'эквивалентное выражение',
    EXPRESSIONS: 'выражения в любом порядке',
    WORD: 'слово или буква',
}

# Пресеты — готовые списки вариантов для choice: имя → варианты
PRESETS = {
    'compare': ('<', '=', '>'),
    'sign': ('+', '0', '−'),
    'yesno': ('да', 'нет'),
    'truefalse': ('верно', 'неверно'),
    'parity': ('чётная', 'нечётная', 'общего вида'),
}

# Справка для формы учителя: (пример, пояснение)
HELP = (
    ('{{digits: 234}}', 'только цифры в точном порядке, без пробелов; 234,00 и 468/2 не принимаются'),
    ('{{decimal: -0,5}}', 'целое или десятичное число с запятой; дроби и выражения не принимаются'),
    ('{{ratio: 1:2}}', 'отношение: 2:4, 1/2:1 и √2:2√2 верны; 2:1 и 0,5 неверны'),
    ('{{ratio: 6:7 | quotient}}', 'отношение или его значение: 6:7 и 6/7 верны; 7:6 и 7/6 неверны'),
    ('{{proportion: 1:2}}', 'отношение с перестановкой: 1:2, 2:1 и 4:2 верны; 0,5 неверно'),
    ('{{proportion: 2:3 | quotient}}', 'отношение с перестановкой или его значение: 2:3, 3:2, 2/3 и 3/2 верны'),
    ('{{number: 10}}', 'число; принимается любая численно равная запись '
                       '(2,5 / 5/2 / \\frac{5}{2}); допуск — {{number: 3,14 ~ 0,01}}'),
    ('{{word: Пифагор|теорема Пифагора}}', 'буква или слово, другие верные записи через |; регистр, '
                                            'ё/е и похожие буквы двух алфавитов не важны'),
    ('{{choice: мальчиков|*девочек}}', 'выпадающий список, правильный вариант со звёздочкой'),
    ('{{compare: >}}', 'пресет < = >'),
    ('{{sign: +}}', 'пресет + 0 −'),
    ('{{yesno: да}}', 'пресет да / нет'),
    ('{{truefalse: верно}}', 'пресет верно / неверно'),
    ('{{parity: чётная}}', 'пресет чётная / нечётная / общего вида '
                           '(к любому пресету можно дописать свои варианты через |)'),
    ('{{simplify: \\frac{2}{a+3}}}', 'выражение: эквивалентно ответу и не менее упрощено'),
    ('{{simplify: \\frac{\\sqrt{5}}{4} | rational}}', 'то же, и без корней в знаменателе '
                                                  '(«освободитесь от иррациональности»)'),
    ('{{expression: 2a | positive: a}}', 'любое эквивалентное выражение; a — положительный параметр'),
    ('{{expression: ab/(a+b) | positive: a,b | domain: a<2b}}',
     'эквивалентное выражение при 0<a<2b; параметры и область берутся из условия задачи'),
    ('{{expressions: a\\sqrt{3}; 2a | positive: a}}', 'все выражения через ; в любом порядке, с учётом кратности'),
    ('{{factor: 2(x-1)(x+1)}}', 'разложение на неприводимые множители, порядок любой'),
    ('{{pair: (2,5; -3); (5; -6)}}', 'упорядоченные пары через ; порядок пар не важен'),
    ('{{pair: (8;12); (5;15) | unordered}}', 'варианты длин сторон; порядок внутри и между парами не важен'),
    ('{{set: -2; 1}}', 'множество чисел, порядок не важен; {{set: }} — «нет решений»'),
    ('{{equation: y=x+5}}', 'уравнение: любая равносильная запись (y-x=5, 2y=2x+10, '
                            'x=y-5 верны); {{equation: y=x+5 | strict}} — только приведённый '
                            'вид (2y=2x+10 и y-2=x+3 — нет)'),
    ('{{range: 1; 4}}', 'корни уравнения: одно поле независимо от количества корней'),
    ('{{series: \\pi+2\\pi*n}}', 'серии корней: сдвиг — кратное π или arcsin, arccos, arctg, '
                                  'arcctg числа, период — кратное π; ±, (-1)^n, n ∈ Z'),
    ('{{range: (-\\infty;-5)\\cup(5;+\\infty)}}', 'числовое множество; неравенства '
                                               '(x<-5, x>5), «и» — пересечение, '
                                               'нет решений / ℝ, границы вроде \\sqrt{2} и 7/3'),
    ('{{order: \\sqrt[6]{5}|\\sqrt[5]{4}|2}}', 'элементы в правильном порядке; '
                                              'ученику показываются перемешанными'),
    ('| $AA_1$ | $DC$ | {{number: 1}} |', 'строка таблицы «Заполните таблицу»: ячейки через |, '
                                        'в ячейке текст, формулы и поля любого типа; подряд '
                                        'идущие строки — одна таблица; строка |---|---| '
                                        'обязательна: под шапкой или первой строкой'),
)

# Предел длины маски: один и тот же при сохранении (problems.forms.clean_mask_text),
# в превью и в проверке «как ученик» (problems.views._mask_request) — сохранённую
# маску всегда можно показать и проверить. Реальные табличные маски — сотни символов.
MASK_MAX_LENGTH = 10_000

_OPEN_RE = re.compile(r'\{\{\s*([a-z]+)\s*:')
_TOLERANCE_RE = re.compile(r'^(.*?)\s*~\s*([^~]+)$')
_ANSWER_MATH_RE = re.compile(r'\$([^$]+)\$')
_COORDINATE_PAIR_RE = re.compile(
    r'(?:(?<![A-Za-zА-Яа-я])'
    r'(?P<label>(?:\\(?:vec|overrightarrow)\s*'
    r'(?:\{[^{}]+\}|[A-Za-zА-Яа-я](?:_\{?[0-9]+\}?)?)|'
    r'(?:[A-Za-z]{1,4}|[А-Я])(?:_\{?[0-9]+\}?)?))\s*)?'
    r'\(\s*(?P<x>[^;()]+?)\s*;\s*(?P<y>[^;()]+?)\s*\)')
_UNIT_TOKEN_RE = re.compile(
    r'сторон(?:а|ы)?|'
    r'(?:мм|см|дм|м|км)(?:\s*/\s*(?:с|мин|ч))|'
    r'(?:мм|см|дм|м|км|г|кг|с|мин|ч|Н)(?:\s*\^\s*[23])?|'
    r'°|градус(?:а|ов)?|раз(?:а)?|'
    r'единиц(?:а|ы)?|кв\.\s*ед\.|куб\.\s*ед\.', re.I)



def _unit_text(unit):
    """«см^2» из ответа «$30$ см$^{2}$» → «см$^{2}$»: вне формулы «^2»
    ученик видел бы буквально."""
    match = re.fullmatch(r'(.+?)\s*\^\s*([23])', unit)
    return f'{match.group(1)}$^{{{match.group(2)}}}$' if match else unit

@dataclass
class Slot:
    index: int
    kind: str
    raw: str
    preset: str = None
    reference: str = ''
    options: list = field(default_factory=list)
    correct: str = ''
    items: list = field(default_factory=list)
    tolerance: object = None
    data: object = None
    error: str = ''
    unordered_pair: bool = False
    allow_quotient: bool = False
    strict_equation: bool = False
    # simplify | rational: корень в знаменателе — не ответ, а условие.
    rational_denominator: bool = False
    reference_unavailable: bool = False
    tolerance_reference: str = ''
    degree_unit: bool = False
    # Эталон числа для сверки, если он отличается от показываемого:
    # {{number: \cot 40}}° сверяется как \cot 40°.
    check_reference: str = ''

    @property
    def name(self):
        return f's{self.index}'

    @property
    def type_name(self):
        return self.preset or self.kind

    @property
    def is_valid(self):
        return not self.error

    @property
    def uses_math_field(self):
        return self.kind in (SIMPLIFY, FACTOR, EQUATION, EXPRESSION, EXPRESSIONS, SERIES)

    @property
    def format_hint(self):
        """Подсказка о записи для строгих полей бланка (digits/decimal/ratio)."""
        return formats.format_hint(self.kind, allow_quotient=self.allow_quotient)

    @property
    def label(self):
        if self.kind == RATIO and self.allow_quotient:
            return 'отношение с заданным порядком или его значение'
        if self.kind == PROPORTION and self.allow_quotient:
            return 'отношение в любом порядке или его значение'
        if self.kind == PAIR and self.unordered_pair:
            return 'группы чисел (порядок не важен)'
        return KINDS.get(self.kind, self.kind)

    def shuffled(self, seed=''):
        """Элементы ``order`` в перемешанном (но стабильном для seed) порядке:
        список (исходный индекс, текст)."""
        indices = list(range(len(self.items)))
        if len(indices) > 1:
            digest = hashlib.sha1(f'{seed}:{self.index}'.encode()).hexdigest()
            random.Random(digest).shuffle(indices)
            if indices == sorted(indices):
                indices = indices[1:] + indices[:1]
        return [(i, self.items[i]) for i in indices]

    def order_tokens(self, seed=''):
        """Исходный индекс → непрозрачный токен формы. Без SECRET_KEY
        клиент не восстановит правильную перестановку ``0|1|2|…``."""
        from django.conf import settings
        out = {}
        for i in range(len(self.items)):
            raw = f'{settings.SECRET_KEY}\0{seed}\0{self.index}\0{i}'.encode()
            out[i] = hashlib.sha1(raw).hexdigest()[:12]
        return out


@dataclass
class MaskTable:
    """Таблица в маске: строки → ячейки → фрагменты (текст и слоты).
    Первые ``header`` строк — шапка (над разделителем ``|---|``)."""
    rows: list = field(default_factory=list)
    header: int = 0

    @property
    def slots(self):
        return [f for row in self.rows for cell in row for f in cell
                if isinstance(f, Slot)]


@dataclass
class MaskSpec:
    source: str
    fragments: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def slots(self):
        out = []
        for f in self.fragments:
            if isinstance(f, Slot):
                out.append(f)
            elif isinstance(f, MaskTable):
                out.extend(f.slots)
        return out

    @property
    def is_valid(self):
        return bool(self.slots) and not self.errors \
            and all(s.is_valid for s in self.slots)

    def slot(self, name):
        for s in self.slots:
            if s.name == name:
                return s
        return None


def _find_close(text, start):
    """Индекс закрывающих ``}}`` для слота, открытого перед ``start``;
    -1 — не закрыт. Экранированные скобки пропускаются."""
    depth = 2
    i = start
    while i < len(text):
        ch = text[i]
        if ch == '\\':
            i += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return i - 1
        i += 1
    return -1


def _split_options(payload):
    return [p.strip() for p in payload.split('|')]


def _parse_choice(slot, payload):
    options = [o for o in _split_options(payload) if o]
    if slot.preset:
        # Пресет: первый (или помеченный *) вариант — правильный, остальные
        # дописываются к стандартному списку
        if not options:
            slot.error = 'не указан правильный вариант'
            return
        starred = [o.lstrip('*').strip() for o in options if o.startswith('*')]
        if len(starred) > 1:
            slot.error = 'правильный вариант должен быть один'
            return
        plain = [o.lstrip('*').strip() for o in options]
        canonical = {o.casefold().replace('ё', 'е'): o for o in PRESETS[slot.preset]}
        def preset_value(value):
            return canonical.get(value.casefold().replace('ё', 'е'), value)
        slot.correct = preset_value(starred[0] if starred else plain[0])
        slot.options = list(dict.fromkeys([*PRESETS[slot.preset], *(preset_value(o) for o in plain)]))
    else:
        if len(options) < 2:
            slot.error = 'нужно минимум два варианта через |'
            return
        starred = [o for o in options if o.startswith('*')]
        if len(starred) != 1:
            slot.error = 'ровно один вариант помечается звёздочкой как правильный'
            return
        slot.options = [o.lstrip('*').strip() for o in options]
        slot.correct = starred[0].lstrip('*').strip()
        if len(set(slot.options)) != len(slot.options):
            slot.error = 'варианты повторяются'
            return
    slot.reference = slot.correct


def _parse_number(slot, payload):
    tolerance = None
    m = _TOLERANCE_RE.match(payload)
    if m:
        payload, tol_text = m.group(1), m.group(2)
        tolerance = sets.numeric_value(tol_text)
        if tolerance is None or tolerance < 0:
            slot.error = 'допуск после ~ должен быть числом'
            return
        slot.tolerance_reference = tol_text.strip()
    value = sets.numeric_value(payload)
    if value is None:
        slot.error = 'ответ не разобран как число'
        return
    reference = _trig_degrees(slot, payload.strip())
    if reference != payload.strip():
        degrees = sets.numeric_value(reference)
        if degrees is not None:
            value, slot.check_reference = degrees, reference
    slot.data, slot.tolerance, slot.reference = value, tolerance, payload.strip()


def _parse_format(slot, payload):
    # Парные |...| принадлежат модулю числа, опция — только в конце.
    option = (re.search(r'\|\s*quotient\s*$', payload)
              if slot.kind in (RATIO, PROPORTION) else None)
    if option:
        payload = payload[:option.start()].strip()
        slot.allow_quotient = True
    if slot.kind == DIGITS:
        value = payload if formats.digits(payload) else None
        hint = 'ответ должен содержать только цифры 0–9 без пробелов'
    elif slot.kind == DECIMAL:
        value = formats.decimal(payload)
        hint = 'ответ: целое или десятичное число с запятой'
    else:
        from . import numeric
        try:
            value = (formats.proportion(payload) if slot.kind == PROPORTION
                     else formats.ratio(payload))
        except numeric.Uncertain:
            value = None
        hint = 'ответ: два числа через двоеточие, второе не равно нулю'
    if value is None:
        slot.error = hint
        return
    slot.data, slot.reference = value, payload


def _parse_expression(slot, payload):
    from sympy import Eq, Expr
    if slot.kind == EQUATION:
        option = re.search(r'\|\s*strict\s*$', payload)
        if option:
            payload = payload[:option.start()].strip()
            slot.strict_equation = True
    expr = expressions.parse_expr(payload)
    if slot.kind == EQUATION:
        if not isinstance(expr, Eq):
            slot.error = 'ответ должен быть уравнением с «=»'
            return
    elif not isinstance(expr, Expr) or isinstance(expr, Eq):
        slot.error = 'ответ не разобран как выражение'
        return
    slot.data, slot.reference = expr, payload.strip()


def _parse_pair(slot, payload):
    if len(payload) > sets.MAX_COLLECTION_LEN:
        slot.error = 'слишком длинный ответ из пар'
        return
    option = re.search(r'\|\s*unordered\s*$', payload)
    if option:
        payload = payload[:option.start()].strip()
        slot.unordered_pair = True
    pairs = sets.parse_pairs(payload)
    if not pairs:
        slot.error = 'ответ: пары вида (a; b), несколько пар через ;'
        return
    slot.data, slot.reference = pairs, payload.strip()


def _parse_formula(slot, payload, *, validate=False):
    if slot.kind == SIMPLIFY:
        option = re.search(r'\|\s*rational\s*$', payload)
        if option:
            payload = payload[:option.start()].strip()
            slot.rational_denominator = True
    try:
        slot.data, slot.reference = formulas.parse_reference(
            payload, multiple=slot.kind == EXPRESSIONS, validate=validate,
            mode=slot.kind if slot.kind in (SIMPLIFY, FACTOR) else 'expression')
    except formulas.FormulaUnavailable as error:
        slot.reference_unavailable = True
        slot.error = str(error)
    except ValueError as error:
        slot.error = str(error)


def _parse_set(slot, payload):
    values = sets.parse_set(payload) if payload.strip() else []
    if values is None:
        slot.error = 'ответ: числа через ; (пусто — «нет решений»)'
        return
    slot.data = values
    slot.reference = payload.strip() or '∅'


def _parse_range(slot, payload):
    value = sets.parse_range(payload)
    if value is None:
        slot.error = 'ответ не разобран как число, множество чисел, промежуток или неравенство'
        return
    slot.data, slot.reference = value, payload.strip()

def _parse_series(slot, payload):
    value = series.parse(payload)
    if value is None or series.canonical(value) is None:
        slot.error = 'ответ: объединение серий вида π+2π*n'
        return
    slot.data, slot.reference = value, payload.strip()


# Буквы, одинаковые на вид в двух алфавитах: «А» на чертеже набирают в любой раскладке
_LOOKALIKES = str.maketrans('abcehkmoptxy', 'авсенкмортху')


def _word(text):
    text = text.casefold().replace('ё', 'е').translate(_LOOKALIKES)
    return ' '.join(re.sub(r'[‐‑–—−]', '-', text).split()).rstrip('.')


def _parse_word(slot, payload):
    slot.options = [o for o in _split_options(payload) if o]
    slot.data = {_word(o) for o in slot.options}
    if not slot.options or '' in slot.data:
        slot.error = 'не указано слово'
        return
    slot.reference = slot.options[0]


def _parse_order(slot, payload):
    items = [o for o in _split_options(payload) if o]
    if len(items) < 2:
        slot.error = 'нужно минимум два элемента через |'
        return
    slot.items, slot.reference = items, ', '.join(items)


_PARSERS = {
    DIGITS: _parse_format, DECIMAL: _parse_format,
    RATIO: _parse_format, PROPORTION: _parse_format,
    NUMBER: _parse_number, CHOICE: _parse_choice, SIMPLIFY: _parse_formula,
    FACTOR: _parse_formula, EQUATION: _parse_expression, PAIR: _parse_pair,
    SET: _parse_set, RANGE: _parse_range, SERIES: _parse_series, ORDER: _parse_order, WORD: _parse_word,
    EXPRESSION: _parse_formula, EXPRESSIONS: _parse_formula,
}


# Единица относится только к непосредственно предшествующему полю.
_DEGREE_UNIT = r'(?:°|\^\s*(?:\{\s*\\circ\s*\}|\\circ\b)|\\degree\b)'
_DEGREE_SUFFIX_RE = re.compile(r'^\s*(?:\$|\\\(|\\\[)?\s*' + _DEGREE_UNIT)
_DEGREE_END_RE = re.compile(_DEGREE_UNIT + r'\s*$')
# Единица длины, площади или объёма не является единицей угла.
_NONANGULAR_UNIT_END_RE = re.compile(
    r'(?:\\(?:text|mathrm)\s*\{\s*(?:мм|см|дм|км|м)\s*\}|(?:мм|см|дм|км|м))'
    r'(?:\^\s*(?:\{\s*[23]\s*\}|[23])|[²³])?\s*$', re.I)


def _wrong_angle_unit(slot, value):
    """Явная единица не того вида после числовой величины угла."""
    from ..check_answer import MAX_EXPR_LEN
    from . import numeric
    if (not slot.degree_unit or slot.kind not in (NUMBER, EXPRESSIONS)
            or len(value) > MAX_EXPR_LEN):
        return False
    parts = normalize(value).split(';') if slot.kind == EXPRESSIONS else [normalize(value)]
    for part in parts:
        match = _NONANGULAR_UNIT_END_RE.search(part)
        # Не делаем вывод о размерности выражений с переменными или
        # сокращающимися единицами: здесь распознаётся только числовая часть.
        if match and numeric.prepare(part[:match.start()].strip()) is not None:
            return True
    return False



# Голое число аргументом тригонометрической функции: \cot 40, \sin^2 30.
_TRIG_NUMBER_RE = re.compile(
    r'(\\(?:sin|cos|tan|cot)(?![A-Za-z])\s*(?:\^\s*(?:\{\s*\d+\s*\}|\d)\s*)?)'
    r'(\d+(?:\.\d+)?)(?![\d.]|\s*(?:°|\^\s*\{?\s*\\circ|\\degree|\\pi|π|[A-Za-z(]))')


def _trig_degrees(slot, text):
    r"""В числовом поле с «°» после него голые аргументы sin/cos/tg/ctg — градусы.

    Ответ «ctg 40°» — не угол, поэтому знак градуса после поля
    {{number: \cot 40}}° относится к аргументу функции, а не к значению
    (ревизия Зива 06.12.2026: такие эталоны считались в радианах). Так же
    читается и «ctg 40» ученика рядом с напечатанным «°».
    """
    if not slot.degree_unit or slot.kind != NUMBER:
        return text
    normalized = normalize(text)
    if not _TRIG_NUMBER_RE.search(normalized):
        return text
    return _TRIG_NUMBER_RE.sub(lambda m: m[1] + m[2] + '°', normalized)


def _number_reference(slot):
    return slot.check_reference or slot.reference


def _degree_input(slot, value):
    """Повторённые градусы в числовом поле угла, без смены смысла формул."""
    from ..check_answer import MAX_EXPR_LEN
    from . import numeric
    if not slot.degree_unit or slot.kind not in (NUMBER, EXPRESSIONS):
        return value
    if len(value) > MAX_EXPR_LEN:
        return value
    # Пробельные команды LaTeX не должны стать разделителями списка.
    parts = normalize(value).split(';') if slot.kind == EXPRESSIONS else [normalize(value)]
    out = []
    for part in parts:
        match = _DEGREE_END_RE.search(part)
        bare = part[:match.start()].strip() if match else part
        # sin 30° — градусы аргумента функции, а не единица всего ответа.
        # Чистую арифметику проверим дальше вместе с исходными делениями.
        out.append(bare if match and numeric.prepare(bare) is not None else part)
    value = ';'.join(out)
    if slot.check_reference:
        # Эталон с градусами в аргументе функции — ответ «ctg 40» тоже в градусах.
        value = _trig_degrees(slot, value)
    return value


def _parse_slot(name, payload, index, after, validate_references):
    kind = CHOICE if name in PRESETS else name
    slot = Slot(index=index, kind=kind, raw=payload,
                preset=name if name in PRESETS else None,
                degree_unit=bool(_DEGREE_SUFFIX_RE.match(after)))
    if kind in (EXPRESSION, EXPRESSIONS, SIMPLIFY, FACTOR):
        _parse_formula(slot, payload, validate=validate_references)
    elif kind in (SET, PAIR, RANGE) and validate_references:
        option = re.search(r'\|\s*unordered\s*$', payload) if kind == PAIR else None
        reference = payload[:option.start()].strip() if option else payload.strip()
        reference = reference or ('∅' if kind == SET else reference)
        # Сначала синтаксис (понятное сообщение об ошибке), затем
        # нелитеральный эталон проходит тот же вычислитель, что и ответ.
        _PARSERS[kind](slot, payload)
        if not slot.error:
            try:
                formats.validate_collection_reference(reference, kind=kind,
                                                      unordered=bool(option))
            except formulas.FormulaUnavailable as error:
                slot.reference_unavailable = True
                slot.error = str(error)
            except ValueError as error:
                slot.error = str(error)
    else:
        _PARSERS[kind](slot, payload)
    return slot


def _parse_inline(text, spec, counter, validate_references):
    """Текст со слотами → фрагменты; ``counter[0]`` — сквозной номер слота,
    чтобы слоты таблицы и текста вокруг неё нумеровались по порядку чтения."""
    fragments = []
    pos = 0
    while True:
        m = _OPEN_RE.search(text, pos)
        if not m:
            break
        name = m.group(1)
        if name not in KINDS and name not in PRESETS:
            spec.errors.append(f'неизвестный тип слота «{name}»')
            pos = m.end()
            continue
        end = _find_close(text, m.end())
        if end < 0:
            spec.errors.append(f'слот {{{{{name}: …}}}} не закрыт двойной скобкой')
            break
        if m.start() > pos:
            fragments.append(text[pos:m.start()])
        counter[0] += 1
        index = counter[0]
        slot = _parse_slot(name, text[m.end():end].strip(), index,
                           text[end + 2:], validate_references)
        if slot.error:
            spec.errors.append(f'слот {index} ({{{{{name}: …}}}}): {slot.error}')
        fragments.append(slot)
        pos = end + 2
    if pos < len(text):
        fragments.append(text[pos:])
    return fragments


# Строка таблицы — целая строка маски между крайними «|».
_TABLE_ROW_RE = re.compile(r'^[ \t]*\|[^\n]*\|[ \t]*\r?$', re.M)
_TABLE_RULE_RE = re.compile(r'^\s*:?-{3,}:?\s*$')
_CELL_MATH_RE = re.compile(r'\$\$.*?\$\$|\\\[.*?\\\]|\$.*?\$|\\\(.*?\\\)')


def _split_tables(text):
    """Текст маски → части: строки текста и списки строк таблиц.
    Таблица — только блок со строкой-разделителем ``|---|``: строка вроде
    ``|x| = {{number: 2}} или |y|`` (модули по краям) остаётся текстом.
    Пустые строки вокруг таблицы не нужны — она и так отдельный блок."""
    runs = []
    for m in _TABLE_ROW_RE.finditer(text):
        # Соседние строки — одна таблица; пустая строка начинает новую.
        if runs and text[runs[-1][1]:m.start()].strip(' \t\r') == '\n':
            runs[-1][1] = m.end()
            runs[-1][2].append(m.group().strip())
        else:
            runs.append([m.start(), m.end(), [m.group().strip()]])
    runs = [run for run in runs if any(_is_rule(line) for line in run[2])]
    if not runs:
        return [text]
    parts = []
    pos = 0
    for start, end, rows in runs:
        before = text[pos:start]
        before = before.rstrip() if pos == 0 else before.strip()
        if before:
            parts.append(before)
        parts.append(rows)
        pos = end
    if text[pos:].strip():
        parts.append(text[pos:].strip())
    return parts


def _split_cells(line):
    """``| a | b |`` → ['a', 'b']. Черта внутри слота ``{{…}}`` или формулы
    ячейку не делит; ``\\|`` вне формулы — буквальная черта."""
    cells, current = [], []
    i = 0
    while i < len(line):
        if line.startswith('{{', i):
            m = _OPEN_RE.match(line, i)
            end = _find_close(line, m.end()) if m else -1
            if end >= 0:
                current.append(line[i:end + 2])
                i = end + 2
                continue
        math = _CELL_MATH_RE.match(line, i)
        if math:
            current.append(math.group())
            i = math.end()
            continue
        if line.startswith('\\|', i):
            current.append('|')
            i += 2
            continue
        if line[i] == '\\':
            current.append(line[i:i + 2])
            i += 2
            continue
        if line[i] == '|':
            cells.append(''.join(current).strip())
            current = []
        else:
            current.append(line[i])
        i += 1
    cells.append(''.join(current).strip())
    # Крайние «|» строки дают пустые края списка.
    return cells[1:-1]


def _is_rule(line):
    cells = _split_cells(line)
    return bool(cells) and all(_TABLE_RULE_RE.match(c) for c in cells)


def _parse_table(lines, spec, counter, validate_references):
    table = MaskTable()
    width = None
    ruled = False
    for line in lines:
        if _is_rule(line):
            # Разделитель первой строкой — таблица без шапки.
            if ruled:
                spec.errors.append('таблица: строка-разделитель |---| ставится '
                                   'один раз — под шапкой или первой строкой')
            ruled = True
            table.header = len(table.rows)
            continue
        cells = _split_cells(line)
        if width is None:
            width = len(cells)
        elif len(cells) != width:
            spec.errors.append(
                f'таблица: в строке {len(table.rows) + 1} ячеек {len(cells)}, '
                f'а в первой — {width}')
        table.rows.append([
            _parse_inline(cell, spec, counter, validate_references)
            for cell in cells])
    return table


def parse_mask(text, *, validate_references=False):
    """Текст маски → ``MaskSpec`` (фрагменты текста, слоты и таблицы, ошибки).

    При показе сохранённых expression-полей не запускаем вычислитель.
    Формы сохранения и импорта передают validate_references=True, чтобы
    проверить математический эталон до записи.
    """
    text = text or ''
    spec = MaskSpec(source=text)
    counter = [0]
    for part in _split_tables(text):
        if isinstance(part, list):
            spec.fragments.append(
                _parse_table(part, spec, counter, validate_references))
        else:
            spec.fragments.extend(
                _parse_inline(part, spec, counter, validate_references))
    if not spec.slots and not spec.errors and text.strip():
        spec.errors.append('в маске нет ни одного слота {{тип: …}}')
    return spec


# --- проверка -----------------------------------------------------------------

def _parse_order_positions(value, count):
    """Позиции слота order: список длины ``count`` (``None`` — пусто).
    Неполная перестановка допустима для показа формы; для сверки — нет."""
    parts = (value or '').split('|')
    if len(parts) != count:
        return None
    try:
        chosen = [int(p) if p.strip() != '' else None for p in parts]
    except ValueError:
        return None
    used = [i for i in chosen if i is not None]
    if any(i < 0 or i >= count for i in used) or len(used) != len(set(used)):
        return None
    return chosen


def _parse_order_value(value, count):
    chosen = _parse_order_positions(value, count)
    if chosen is None or any(i is None for i in chosen):
        return None
    if sorted(chosen) != list(range(count)):
        return None
    return chosen


def _number_literals(value, reference):
    from ..check_answer import parse_number
    return (parse_number(normalize(sets._strip_var(value))),
            parse_number(normalize(reference)))


def _number_needs_worker(slot, value):
    from ..check_answer import MAX_EXPR_LEN, parse_number
    if not (value or '').strip() or len(value) > MAX_EXPR_LEN:
        return False
    literals = _number_literals(_degree_input(slot, value), _number_reference(slot))
    if slot.tolerance not in (None, 0):
        literals += (parse_number(normalize(slot.tolerance_reference)),)
    return any(number is None for number in literals)


# Координаты: {{equation: x=2}} — обычно прямая (ось симметрии, ГМТ),
# и голое «2» уравнением прямой не является.
_LINE_VARIABLES = {'x', 'y'}
# Выражение с координатой слева (\frac{1}{2}y = 1, xy = 4) — линия или
# поверхность, а не имя величины.
_COORDINATES = {'x', 'y', 'z'}
# Имя угла в конце левой части: \sin\varphi, \mathrm{tg}\,\alpha, \cos A_{1}.
_ANGLE_NAME_RE = re.compile(
    r'(?:\\[A-Za-z]+|[A-Za-z])(?:_\{[^{}]*\}|_[A-Za-z0-9])?\s*$')


def _named_quantity(lhs):
    """Левая часть эталона — имя величины: буква (``\\alpha``, ``S``),
    функция угла (``\\sin\\varphi``, ``\\mathrm{tg}\\,2\\alpha``), отрезок
    или отношение (``AC``, ``\\frac{V_1}{V_2}``). Не имя: ``x``, ``y``,
    любое выражение с координатой, суммы (``x+2y``, ``\\alpha+\\beta``),
    числовой множитель (``2a``) и степени (``a^2``) — там голое число было
    бы другим ответом, а не значением левой части."""
    from sympy import Pow, Symbol
    from sympy.functions.elementary.trigonometric import TrigonometricFunction
    if isinstance(lhs, Symbol):
        return lhs.name not in _LINE_VARIABLES
    names = {symbol.name for symbol in lhs.free_symbols}
    if not names or names & _COORDINATES:
        return False
    if isinstance(lhs, TrigonometricFunction):
        return len(names) == 1
    if lhs.is_Mul:
        return all(isinstance(factor, Symbol)
                   or isinstance(factor, Pow) and isinstance(factor.base, Symbol)
                   and factor.exp == -1
                   for factor in lhs.args)
    return False


def _bare_value(slot, value):
    """Текст ответа, если это одно значение без «=» и букв при маске
    «величина = число»; иначе None."""
    from sympy import Expr
    data = slot.data
    text = (value or '').strip()
    if (not text or '=' in text or data.rhs.free_symbols
            or not _named_quantity(data.lhs)):
        return None
    try:
        _, expr = expressions.parse(text)
    except Exception:  # noqa: BLE001 — не разобрано, проверка как была
        return None
    if not isinstance(expr, Expr) or expr.free_symbols:
        return None
    return text


def equation_value(slot, value):
    """Ответ без левой части для маски «величина = число».

    Поле ученика не показывает «α =», и одно значение — естественный ответ:
    ``\\arcsin\\frac{1}{\\sqrt3}`` при эталоне ``\\alpha=\\operatorname{arctg}
    \\frac{1}{\\sqrt2}`` (Шабунин 16195), ``-6`` при ``a=-6``,
    ``\\frac{\\sqrt6}{3}`` при ``\\sin\\varphi=\\frac{\\sqrt6}{3}`` (Смирнов
    42351), ``10`` при ``AC=10``. Такой ответ читается как «левая часть
    эталона = значение». Только если слева в эталоне имя величины
    (``_named_quantity``), справа нет переменных, а в ответе нет «=» и букв:
    ``x+5`` при ``y=x+5`` остаётся «не проверено»."""
    text = _bare_value(slot, value)
    if text is None:
        return value
    return slot.reference.split('=', 1)[0].strip() + '=' + text


# Главная ветвь обратной функции в долях π: значение функции угол не
# задаёт (sin(π−a)=sin a, cos(−a)=cos a, tg(a+π)=tg a), и тупой угол вместо
# острого — типичная ошибка, а не верный ответ. arcctg — школьный, (0; π).
_ANGLE_BRANCH = {'sin': (-0.5, 0.5), 'cos': (0, 1), 'tan': (-0.5, 0.5), 'cot': (0, 1)}


def _angle_reading(slot, value):
    """Сам угол вместо значения его функции: ``\\arccos\\frac14`` при эталоне
    ``\\cos\\varphi=\\frac14`` («найдите угол между прямыми», Смирнов 41524)
    читается как ``\\cos\\varphi=\\cos\\left(\\arccos\\frac14\\right)``.
    Только для ответа с обратной функцией: число ``\\frac34`` — значение
    функции, а не угол в радианах. И только для угла из главной ветви
    обратной функции (``_ANGLE_BRANCH``): ``-\\arccos\\frac14`` при
    ``\\cos\\varphi=\\frac14`` — другой угол с тем же косинусом. Ответ с
    ``\\pi`` сюда не доходит: в уравнении ``\\pi`` разбирается буквой, и
    такой ответ остаётся учителю. None — такого чтения нет."""
    import math

    from sympy import Symbol, acos, acot, asin, atan, pi
    lhs = slot.data.lhs
    branch = _ANGLE_BRANCH.get(type(lhs).__name__)
    if branch is None or len(lhs.args) != 1 or not isinstance(lhs.args[0], Symbol):
        return None
    text = _bare_value(slot, value)
    if text is None:
        return None
    left = slot.reference.split('=', 1)[0].strip()
    applied, found = _ANGLE_NAME_RE.subn(lambda _: r'\left(' + text + r'\right)', left)
    if not found:
        return None
    try:
        _, expr = expressions.parse(applied)
        _, angle = expressions.parse(text)
    except Exception:  # noqa: BLE001
        return None
    # pi — табличное значение: SymPy сразу считает arccos(1/2) = pi/3.
    if angle is None or not angle.has(asin, acos, atan, acot, pi):
        return None
    try:
        size = float(angle.evalf())
    except (TypeError, ValueError):
        return None
    if not branch[0] * math.pi - 1e-9 <= size <= branch[1] * math.pi + 1e-9:
        return None
    # Подстановка должна разобраться как та же функция от ответа ученика.
    if expr is None or expr != lhs.func(angle):
        return None
    return left + '=' + applied


def equation_readings(slot, value):
    """Чтения ответа в слоте уравнения: сам ответ (или «левая часть =
    значение») и, для функции угла, «функция от ответа»."""
    readings = [equation_value(slot, value)]
    angle = _angle_reading(slot, value)
    if angle:
        readings.append(angle)
    return readings


def _equation_needs_worker(slot, value):
    return any(expressions.check_equation(reading, slot.data, strict=slot.strict_equation,
                                          numeric=False) is None
               for reading in equation_readings(slot, value))


def _check_equation(slot, value):
    """Слот уравнения: верно, если верно хоть одно чтение ответа; неверно —
    только если неверны все."""
    results = []
    for reading in equation_readings(slot, value):
        result = expressions.check_equation(reading, slot.data, strict=slot.strict_equation,
                                            numeric=False)
        if result is None:
            # Численное сравнение — в вычислителе: там зафиксированы зерно
            # SymPy и PYTHONHASHSEED, а время ограничено.
            result = formulas.check(reading, formulas.FormulaSpec(
                slot.reference, False, 'equation', strict=slot.strict_equation))
        if result == OK:
            return OK
        results.append(result)
    return WRONG if all(result == WRONG for result in results) else UNKNOWN


# Запятая вплотную между цифрами: в {−8,5} — разделитель или десятичная.
_SET_DECIMAL_COMMA_RE = re.compile(r'(?<=\d),(?=\d)')


def check_slot(slot, value):
    """Значение ученика для одного слота → '' / ok / wrong / unknown."""
    result = _check_slot(slot, value)
    if result != WRONG or slot.kind in (DIGITS, DECIMAL, CHOICE, ORDER, WORD):
        return result
    # {-8,5}: без «;» запятая в фигурных скобках разделяет элементы ({0,1}
    # — два числа), но так же пишут и десятичную дробь −8,5 (Зив 26181).
    # Если неверно первое чтение, а верно второе — засчитываем: неверный
    # ответ, при другом чтении совпавший цифрами с верным, — почти невероятен.
    if (slot.kind in (SET, RANGE) and re.search(r'\{|\\lbrace', value or '')
            and _SET_DECIMAL_COMMA_RE.search(value)):
        decimal = _SET_DECIMAL_COMMA_RE.sub('{,}', value)
        if _check_slot(slot, decimal) == OK:
            return OK
    # «arccos 1/6» без скобок: если верно чтение arccos(1/6), числовая дробь
    # засчитывается, а буквенная (sin x/2 — sin(x)/2 или sin(x/2)) уходит учителю.
    reading = function_fraction_reading(value or '')
    if reading and _check_slot(slot, reading[0]) == OK:
        return OK if reading[1] else UNKNOWN
    # Нераспознанное имя функции (Arccos, sinx) разбирается как произведение
    # букв: «неверно» по такому вводу было бы ложным, решает учитель.
    if unrecognized_function(value or ''):
        return UNKNOWN
    return result


def _check_slot(slot, value):
    value = (value or '').strip()
    if not value or not slot.is_valid:
        return ''
    if slot.kind == WORD:
        return OK if _word(value) in slot.data else WRONG
    if _wrong_angle_unit(slot, value):
        return WRONG
    value = _degree_input(slot, value)
    kind = slot.kind
    if kind in (DIGITS, DECIMAL, RATIO, PROPORTION) and formats.wrong_format(
            kind, value, allow_quotient=slot.allow_quotient):
        # Запись не как на бланке: для отметки это «неверно», но ученику
        # нужна подсказка о формате, а не о значении.
        return FORMAT
    if kind == DIGITS:
        return OK if value == slot.data else WRONG
    if kind == DECIMAL:
        return OK if formats.decimal(value) == slot.data else WRONG
    if kind == PROPORTION:
        from . import numeric
        from fractions import Fraction
        try:
            student = formats.ratio(value, allow_quotient=slot.allow_quotient)
        except numeric.Uncertain:
            return formats.check_proportion_exact(
                value, slot.reference, allow_quotient=slot.allow_quotient)
        if student is None:
            return WRONG
        if isinstance(student, Fraction) and isinstance(slot.data, Fraction):
            equal = student == slot.data or student != 0 and 1 / student == slot.data
            return OK if equal else WRONG
        return formats.check_proportion_exact(
            value, slot.reference, allow_quotient=slot.allow_quotient)
    if kind == RATIO:
        from fractions import Fraction
        from . import numeric
        try:
            student = formats.ratio(value, allow_quotient=slot.allow_quotient)
        except numeric.Uncertain:
            return formats.check_ratio_exact(value, slot.reference,
                                             allow_quotient=slot.allow_quotient)
        if student is None:
            return WRONG
        if isinstance(student, Fraction) and isinstance(slot.data, Fraction):
            return OK if student == slot.data else WRONG
        # При корнях и π приближение не доказывает точное равенство.
        return formats.check_ratio_exact(value, slot.reference,
                                         allow_quotient=slot.allow_quotient)
    if kind == CHOICE:
        if _compact(value).replace('ё', 'е') == _compact(slot.correct).replace('ё', 'е'):
            return OK
        # Непустое значение вне конечного списка вариантов недопустимо.
        # Его нельзя считать неопределённым математическим вычислением.
        return WRONG
    if kind == NUMBER:
        if slot.tolerance is None or slot.tolerance == 0:
            from ..check_answer import MAX_EXPR_LEN
            if len(value) > MAX_EXPR_LEN:
                return UNKNOWN
            # Целые и школьные дроби не требуют процесса. Для выражений
            # запрещённые промежуточные операции нельзя скрыть сокращением.
            reference = _number_reference(slot)
            student_literal, reference_literal = _number_literals(value, reference)
            if student_literal is not None and reference_literal is not None:
                return OK if student_literal == reference_literal else WRONG
            return formats.check_number_exact(value, reference)
        return formats.check_number_with_tolerance(value, _number_reference(slot),
                                                  slot.tolerance_reference)
    if kind == PAIR:
        return formats.check_collection_exact(value, slot.reference, kind='pair',
                                              unordered=slot.unordered_pair)
    if kind == SET:
        return formats.check_collection_exact(value, slot.reference, kind='set')
    if kind == RANGE:
        return formats.check_collection_exact(value, slot.reference, kind='range')
    if kind == SERIES:
        student = series.parse(value)
        equal = series.equal(student, slot.data)
        return UNKNOWN if equal is None else (OK if equal else WRONG)
    if kind == SIMPLIFY and slot.rational_denominator \
            and expressions.root_in_denominator(value):
        # «Освободитесь от иррациональности»: равная условию запись с корнем
        # в знаменателе не ответ (Зив 27107, 26401). Без вычислителя.
        return WRONG
    if kind in (EXPRESSION, EXPRESSIONS, SIMPLIFY, FACTOR):
        return formulas.check(value, slot.data, multiple=kind == EXPRESSIONS)
    if kind == EQUATION:
        return _check_equation(slot, value)
    if kind == ORDER:
        order = _parse_order_value(value, len(slot.items))
        if order is None:
            return UNKNOWN
        return OK if order == list(range(len(slot.items))) else WRONG
    return UNKNOWN


def check_mask(spec, values, known=None):
    """Все слоты → (итог по задаче, {имя слота: результат}).
    Итог: ``ok`` — все слоты верны; ``wrong`` — хоть один неверен;
    ``unknown`` — что-то не разобрано или не заполнено; '' — пусто.
    ``known`` — готовые результаты слотов, чьё значение не менялось: их не
    пересчитываем (формульные слоты стоят дочернего процесса)."""
    results = {}
    unavailable = None
    for slot in spec.slots:
        if known and slot.name in known:
            results[slot.name] = known[slot.name]
            continue
        if unavailable is not None and not _wrong_angle_unit(
                slot, (values.get(slot.name, '') or '').strip()) and (
                slot.kind in (EXPRESSION, EXPRESSIONS, SIMPLIFY, FACTOR, PROPORTION, RATIO)
                or slot.kind == NUMBER and _number_needs_worker(slot, values.get(slot.name, ''))
                or slot.kind == EQUATION and _equation_needs_worker(slot, values.get(slot.name, ''))
                or slot.kind in (SET, PAIR, RANGE) and formats.collection_needs_worker(
                    values.get(slot.name, ''), slot.reference, kind=slot.kind)):
            # После сбоя не ждём вычислитель заново для каждой формулы;
            # продолжаем только дешёвые проверки остальных полей.
            results[slot.name] = UNKNOWN
            continue
        try:
            results[slot.name] = check_slot(slot, values.get(slot.name, ''))
        except formulas.FormulaUnavailable as error:
            results[slot.name] = UNKNOWN
            # Собираем и остальные поля: сбой формулы не должен стирать
            # вердикты числовых полей до или после неё.
            if unavailable is None or isinstance(unavailable, formulas.FormulaBusy):
                unavailable = error
    if unavailable is not None:
        unavailable.slot_checks = results
        raise unavailable
    verdicts = list(results.values())
    if not any(verdicts):
        return '', results
    if WRONG in verdicts or FORMAT in verdicts:
        return WRONG, results
    if UNKNOWN in verdicts or '' in verdicts:
        return UNKNOWN, results
    return OK, results


def has_values(values):
    return any((v or '').strip() for v in (values or {}).values())


# --- представление -----------------------------------------------------------

def slot_display(slot, value):
    """Значение слота в человекочитаемом виде (для учителя и итогов)."""
    value = (value or '').strip()
    if not value:
        return ''
    if slot.kind == ORDER:
        order = _parse_order_value(value, len(slot.items))
        if order is None:
            return value
        return ', '.join(slot.items[i] for i in order)
    if slot.kind == SET and normalize(value).lower() in sets.EMPTY_WORDS:
        return 'нет решений'
    if slot.uses_math_field and not value.startswith('$'):
        # Из math-field приходит голый LaTeX — ученик и учитель должны
        # видеть формулу, а не код
        return f'${value}$'
    return value


def _tabular_cell(text):
    """Ячейка для ``tabular``: ``&`` и переносы вне формул не должны
    ломать строки таблицы."""
    out = []
    pos = 0
    for m in _CELL_MATH_RE.finditer(text):
        out.append(text[pos:m.start()])
        out.append(m.group())
        pos = m.end()
    out.append(text[pos:])
    for i in range(0, len(out), 2):
        out[i] = re.sub(r'(?<!\\)&', r'\\&', re.sub(r'\s*\n\s*', ' ', out[i]))
    return ''.join(out).strip()


def _tabular(table, cell_text):
    """Таблица маски → ``tabular``: её понимают и LaTeX, и ``web_answer``
    (tex-table), так что текстовые формы маски остаются таблицей."""
    width = max((len(row) for row in table.rows), default=1) or 1
    lines = ['\\begin{tabular}{|' + 'l|' * width + '}', '\\hline']
    for row in table.rows:
        cells = [_tabular_cell(cell_text(cell)) for cell in row]
        cells += [''] * (width - len(cells))
        lines.append(' & '.join(cells) + ' \\\\ \\hline')
    lines.append('\\end{tabular}')
    return '\n'.join(lines)


def _mask_text(fragments, slot_text):
    """Текст маски, где каждый слот заменён на ``slot_text(slot)``,
    а таблица — на ``tabular`` с отдельной строки."""
    parts = []
    after_table = False
    for frag in fragments:
        if isinstance(frag, MaskTable):
            if parts:
                parts.append('\n')
            parts.append(_tabular(frag, lambda cell: _mask_text(cell, slot_text)))
            after_table = True
            continue
        if after_table:
            parts.append('\n')
            after_table = False
        parts.append(slot_text(frag) if isinstance(frag, Slot) else frag)
    return ''.join(parts)


def filled_text(spec, values, placeholder='___'):
    """Текст маски с подставленными значениями ученика: так учитель видит
    «Меньшая сторона равна [10] см»."""
    def shown(slot):
        value = slot_display(slot, values.get(slot.name, ''))
        return f'[{value}]' if value else placeholder
    return _mask_text(spec.fragments, shown)


def reference_text(spec):
    """Текст маски с эталонами вместо слотов (для учителя)."""
    def shown(slot):
        ref = slot.reference
        if slot.uses_math_field and ref and not ref.startswith('$'):
            ref = f'${ref}$'
        return f'[{ref}]'
    return _mask_text(spec.fragments, shown)


def _render_slot(frag, prefix, values, checks, seed):
    value = values.get(frag.name, '')
    item = {
        'slot': frag,
        'kind': frag.kind,
        'name': f'{prefix}_{frag.name}',
        'value': value,
        'display': slot_display(frag, value),
        'check': checks.get(frag.name, ''),
    }
    if frag.kind == ORDER:
        chosen = _parse_order_positions(value, len(frag.items))
        if chosen is None:
            chosen = [None] * len(frag.items)
        seed_key = seed or prefix
        tokens = frag.order_tokens(seed_key)
        item['order_items'] = [
            (tokens[i], text) for i, text in frag.shuffled(seed_key)]
        item['order_positions'] = [
            {'k': k,
             'selected': tokens[chosen[k]] if chosen[k] is not None else None}
            for k in range(len(frag.items))]
    return item


def render_fragments(spec, prefix, values=None, checks=None, seed=''):
    """Данные для шаблона ``assignments/_mask.html``: текст и слоты с именами
    полей формы ``{prefix}_s1``…, текущими значениями и результатами.
    Таблица — ``{'table': True, 'rows': [{'header', 'cells'}]}``, ячейка —
    такой же список фрагментов."""
    values = values or {}
    checks = checks or {}

    def render(fragments):
        out = []
        for frag in fragments:
            if isinstance(frag, Slot):
                out.append(_render_slot(frag, prefix, values, checks, seed))
            elif isinstance(frag, MaskTable):
                out.append({'table': True, 'rows': [
                    {'header': i < frag.header,
                     'cells': [render(cell) for cell in row]}
                    for i, row in enumerate(frag.rows)]})
            else:
                out.append({'text': frag})
        return out
    return render(spec.fragments)


def collect_values(data, prefix, spec):
    """Значения слотов из POST: ``{prefix}_s1``…; у ``order`` — по одному
    полю на позицию ``{prefix}_s1_0``…, у ``set`` — флажок «решений нет»."""
    values = {}
    for slot in spec.slots:
        key = f'{prefix}_{slot.name}'
        if slot.kind == ORDER:
            pos_keys = [f'{key}_{k}' for k in range(len(slot.items))]
            if any(k in data for k in pos_keys):
                rev = {tok: i for i, tok in slot.order_tokens(prefix).items()}
                parts = []
                for pos_key in pos_keys:
                    raw = (data.get(pos_key) or '').strip()
                    parts.append(str(rev[raw]) if raw in rev else '')
                values[slot.name] = '|'.join(parts) if any(parts) else ''
        elif slot.kind == SET and data.get(f'{key}_none'):
            values[slot.name] = '∅'
        elif key in data:
            values[slot.name] = (data.get(key) or '').strip()
    return values


def _unwrap_set_braces(text):
    """Снять только внешнюю оболочку множества ``{…}`` / ``\\{…\\}``,
    не трогая скобки LaTeX-команд вроде ``\\frac{1}{2}``."""
    text = text.strip()
    if text.startswith('\\{') and text.endswith('\\}'):
        return text[2:-2].strip()
    if text.startswith('{') and text.endswith('}'):
        return text[1:-1].strip()
    return text


def _numeric_math_set(answer, condition=''):
    """Несколько отдельных чисел в формулах превращает в поля.

    Между формулами допускаются только перечислительные связки. Поэтому
    предложение с пояснением не станет коротким проверяемым ответом.
    """
    source = re.sub(
        r'([A-Za-zА-Яа-я.]+)\$\^\{?([23])\}?\$',
        r'\1^\2', answer or '')
    matches = list(_ANSWER_MATH_RE.finditer(source))
    if len(matches) < 2:
        return ''
    values = []
    degrees = []
    for match in matches:
        degrees.append(bool(re.search(r'\^\{?\\circ\}?', match.group(1))))
        value = re.sub(r'\^\{?\\circ\}?', '', match.group(1)).strip()
        if '=' in value or sets.numeric_value(value) is None:
            return ''
        values.append(value)
    repeated = len(set(values)) != len(values)
    outside = _ANSWER_MATH_RE.sub(' ', source)
    has_or = bool(re.search(r'\bили\b', outside, re.I))
    outside = re.sub(r'\b(?:и|или)\b', ' ', outside, flags=re.I)
    outside = re.sub(r'(?:°|\\circ|\^\{?\\circ\}?)', ' ', outside)
    units = [re.sub(r'\s+', '', match.group())
             for match in _UNIT_TOKEN_RE.finditer(outside)]
    if len({unit.casefold() for unit in units}) > 1:
        return ''
    outside = _UNIT_TOKEN_RE.sub(' ', outside)
    if re.sub(r'[\s,;./]', '', outside):
        return ''
    if any(degrees) and not all(degrees):
        return ''
    degree = all(degrees)
    suffix = '°' if degree else (f' {_unit_text(units[0])}' if units else '')
    question = ' '.join(_question_sentences(condition))
    named, measure = _named_objects(condition, with_measure=True)
    if (named and not has_or and len(named) == len(values)
            and degree == (measure == 'angular')):
        # «Найдите углы ACB и ACD» → ответ «50°, 60°» отвечает каждому углу
        # по порядку; множество потеряло бы соответствие и приняло бы
        # перепутанные значения. При ином числе имён или несоответствии
        # вида (углы и дуги — градусы, отрезки — длины) имена не подходят —
        # ниже обычные ветки: однородный набор или поля по порядку.
        candidate = '; '.join(
            f'${label} =$ {{{{{NUMBER}: {value}}}}}{suffix}'
            for label, value in zip(named, values))
    elif not has_or and (_homogeneous_question(question) or (
            not re.search(_QUANTITY_WORDS, question, re.I)
            and re.search(r'\b(?:сторон|угл)[а-яё]*\b', condition or '', re.I))):
        # Однородные величины без имён («углы параллелограмма», «катеты»,
        # «величины углов»; «Углы относятся как 2:3:4. Найдите их.»):
        # порядок любой, но кратность важна — 56; 56; 68 не равно 56; 68.
        # Перечисление разных объектов («радиусы вписанной и описанной»,
        # «скорость лодки … и скорость течения», «меньший и больший катеты»)
        # задаёт порядок — поля по порядку ниже.
        candidate = f'{{{{{EXPRESSIONS}: {"; ".join(values)}}}}}{suffix}'
    elif repeated:
        return ''
    elif has_or or re.search(r'\b(?:корн\w*|решени\w*|все\s+значени\w*)\b',
                             condition or '', re.I):
        candidate = f'{{{{{SET}: {"; ".join(values)}}}}}{suffix}'
    else:
        candidate = ', '.join(
            f'{{{{{NUMBER}: {value}}}}}{suffix}' for value in values)
    if not parse_mask(candidate).is_valid:
        return ''
    return candidate


_QUANTITY_STEMS = (r'(?:сторон|угл|отрезк|основани|диагонал|катет|высот|радиус|медиан'
                   r'|биссектрис|хорд|дуг|длин|скорост|периметр|площад|объ[её]м)')
_QUANTITY_WORDS = r'\b' + _QUANTITY_STEMS + r'[а-яё]*\b'
# «радиусы вписанной и описанной окружностей», «периметр и площадь»,
# «площадь треугольника ABC и его периметр»: союз «и» в именной группе
# после слова-величины перечисляет разные объекты по порядку.
_QUANTITY_ENUM_RE = re.compile(
    r'\b' + _QUANTITY_STEMS + r'[а-яё]*(?:\s+[A-Za-zа-яё-]+){0,3}\s+и\s+[A-Za-zа-яё]', re.I)
# Явное множественное число величины (именительный или родительный:
# «углы», «величины углов», «меры углов») означает однородный набор.
_QUANTITY_PLURAL_RE = re.compile(
    r'\b(?:сторон[ы]?|угл(?:ы|ов)|отрезк(?:и|ов)|основани[яй]|диагонал(?:и|ей)'
    r'|катет(?:ы|ов)|высот[ы]?|радиус(?:ы|ов)|медиан[ы]?|биссектрис[ы]?|хорд[ы]?|дуг[и]?'
    r'|длин[ы]?|скорост(?:и|ей)|периметр(?:ы|ов)|площад(?:и|ей)|объ[её]м(?:ы|ов))\b', re.I)
# Формы, совпадающие с родительным падежом единственного числа.
_AMBIGUOUS_PLURAL_RE = re.compile(
    r'(?:стороны|диагонали|высоты|медианы|биссектрисы|хорды|дуги|длины|скорости|площади)', re.I)
_GOVERNING_NOUN_RE = re.compile(
    r'(?:значени|изменени|величин|мер|модул|знак|сумм|разност|произведени|отношени|квадрат)'
    r'[а-яё]*\s+$', re.I)
# «Меньший и больший катеты», «острый и тупой углы»: порядок задан прилагательными.
_ORDERING_ADJECTIVES_RE = re.compile(
    r'\b(?:меньш|больш|остр|туп|перв|втор|одн|друг|наибольш|наименьш|внутренн|внешн'
    r'|ближн|дальн|верхн|нижн|лев|прав)[а-яё]*\s+и\s+[а-яё]+\s+$', re.I)


def _homogeneous_question(question):
    """Вопрос про однородный набор величин без заданного порядка:
    первое слово-величина после глагола вопроса стоит во множественном числе
    («найдите углы параллелограмма»), и ни перед ним, ни после него нет
    перечисления разных объектов. «Найдите скорость лодки … и скорость
    течения», «радиус … и радиус …», «меньший и больший катеты» — порядок."""
    verb = _QUESTION_RE.search(question)
    start = verb.end() if verb else 0
    first = re.compile(_QUANTITY_WORDS, re.I).search(question, start)
    if not first or not _QUANTITY_PLURAL_RE.fullmatch(first.group(0)):
        return False
    before = question[start:first.start()]
    if _ORDERING_ADJECTIVES_RE.search(before):
        return False
    # «Значения скорости при t=1 и t=2»: форма на -и/-ы совпадает с
    # родительным единственного числа — управляющее существительное
    # перед ней означает одну величину в нескольких точках, по порядку.
    if _AMBIGUOUS_PLURAL_RE.fullmatch(first.group(0)) and _GOVERNING_NOUN_RE.search(before):
        return False
    return not _QUANTITY_ENUM_RE.search(question, first.start())
_OBJECT_NAME = r'(?:\\angle\s*)?[A-Z](?:[A-Z]{1,2}|_\{?\d\}?)?'
_NAMED_LIST_RE = re.compile(
    r'(?:угл|сторон|отрезк|основани|диагонал|катет|высот|радиус|медиан|биссектрис|хорд|дуг)'
    r'[а-яё]*\s+(' + _OBJECT_NAME + r'(?:\s*(?:,|и)\s*' + _OBJECT_NAME + r')*)', re.I)
_PLAIN_LIST_RE = re.compile(
    r'(?:найдите|вычислите|определите)\s+(' + _OBJECT_NAME
    + r'(?:\s*(?:,|и)\s*' + _OBJECT_NAME + r')+)', re.I)
_SIMPLIFY_CONTEXT_RE = re.compile(
    r'вынесите|внесите|упростите|сократите|освободитесь|избавьтесь|представьте', re.I)
_RATIONAL_CONTEXT_RE = re.compile(r'иррациональност\w*\s+в\s+знаменател', re.I)
_INTERVAL_CONTEXT_RE = re.compile(
    r'неравенств|при каких значениях|множество значений|область\s+(?:определения|значений)'
    r'|промежут', re.I)
_UNORDERED_RATIO_RE = re.compile(r'как относятся|в каком отношении', re.I)


_QUESTION_RE = re.compile(
    r'найдите|вычислите|определите|чему равн|как относ|в каком отношени'
    r'|каков|какой|какие|какую|сколько', re.I)
# Придаточное с данными: «…, если катеты AC и BC равны 3 и 3√3».
_CLAUSE_RE = re.compile(r',\s*(?:если|при условии|когда|где|причём|зная)\b', re.I)


def _question_sentences(condition):
    """Предложения-вопросы условия без математических разделителей и без
    придаточных с данными; имена вида «A C B» (Mathpix) склеены в «ACB»."""
    plain = re.sub(r'\\[()\[\]]|\$', ' ', condition or '')
    plain = re.sub(r'(?<=[A-Z])\s+(?=[A-Z])', '', plain)
    out = []
    for sentence in re.split(r'(?<=[.?!])\s+', plain):
        sentence = sentence.strip()
        if not (_QUESTION_RE.search(sentence) or sentence.endswith('?')):
            continue
        clause = _CLAUSE_RE.search(sentence)
        if clause and _QUESTION_RE.search(sentence[:clause.start()]):
            sentence = sentence[:clause.start()]
        out.append(sentence)
    return out


def _named_objects(condition, *, with_measure=False):
    """Имена объектов из вопроса: «углы ACB и ACD» → ['\\angle ACB', '\\angle ACD'],
    «стороны AB и BC» → ['AB', 'BC']. Пусто — объекты не названы.
    С ``with_measure`` — ещё и вид величины: 'angular' (углы и дуги, градусы)
    или 'length'."""
    for sentence in _question_sentences(condition):
        verb = _QUESTION_RE.search(sentence)
        start = verb.end() if verb else 0
        # Имена — только в именной группе искомой величины: у первого
        # слова-величины после глагола вопроса. «Найдите углы, на которые
        # высота BH делит угол B» имён искомых углов не содержит.
        first = re.compile(_QUANTITY_WORDS, re.I).search(sentence, start)
        match = (_NAMED_LIST_RE.match(sentence, first.start()) if first
                 else None) or _PLAIN_LIST_RE.search(sentence)
        if not match:
            continue
        keyword = match.group(0).lower()
        # «Найдите \angle A и \angle B»: вид виден по самим именам.
        angle = keyword.startswith('угл') or '\\angle' in match.group(1)
        measure = 'angular' if angle or keyword.startswith('дуг') else 'length'
        names = []
        for name in re.split(r'\s*(?:,|и)\s*', match.group(1)):
            name = re.sub(r'\\angle\s*', '', name.strip())
            name = re.sub(r'_\{?(\d)\}?', r'_\1', name)
            names.append((r'\angle ' + name) if angle else name)
        if len(names) == len(set(names)):
            return (names, measure) if with_measure else names
    return ([], None) if with_measure else []


def _free_letters(text):
    """Одиночные латинские буквы-переменные вне команд LaTeX."""
    without_commands = re.sub(r'\\[A-Za-z]+', ' ', text or '')
    return set(re.findall(r'(?<![A-Za-z])[A-Za-z](?![A-Za-z])', without_commands))


def _single_numeric_math(answer):
    """Число в единственной формуле с короткой единицей измерения."""
    source = re.sub(
        r'([A-Za-zА-Яа-я.]+)\$\^\{?([23])\}?\$',
        r'\1^\2', answer or '')
    matches = list(_ANSWER_MATH_RE.finditer(source))
    if len(matches) != 1:
        return ''
    raw = matches[0].group(1).strip()
    approximate = bool(re.match(r'^\\approx\b', raw))
    raw = re.sub(r'^\\approx\s*', '', raw)
    degree = bool(re.search(r'\^\{?\\circ\}?', raw))
    value = re.sub(r'\^\{?\\circ\}?', '', raw).strip()
    if '=' in value or sets.numeric_value(value) is None:
        return ''
    outside = (source[:matches[0].start()]
               + source[matches[0].end():]).strip().rstrip('.')
    prefix = ''
    if re.match(r'^(?:в|около)\b', outside, re.I):
        word, outside = outside.split(maxsplit=1)
        prefix = word.capitalize() + ' '
    if re.match(r'^(?:≈|\\approx)\s*', outside):
        approximate = True
        outside = re.sub(r'^(?:≈|\\approx)\s*', '', outside)
    if degree:
        outside = re.sub(r'^(?:°|градус(?:а|ов)?)$', '', outside,
                         flags=re.I).strip()
    units = [match.group().strip() for match in _UNIT_TOKEN_RE.finditer(outside)]
    residue = _UNIT_TOKEN_RE.sub(' ', outside)
    if re.sub(r'[\s,;./]', '', residue):
        return ''
    suffix = '°' if degree else (f' {_unit_text(units[0])}' if len(units) == 1 else '')
    if len(units) > 1:
        return ''
    if approximate:
        prefix += '≈ '
    return f'{prefix}{{{{{NUMBER}: {value}}}}}{suffix}'


def _coordinate_pair_mask(answer, condition):
    """Координаты точек: подписи берём из ответа, числа не решаем."""
    if not re.search(r'координат', condition or '', re.I):
        return ''
    plain = (answer or '').replace('$', '')
    matches = list(_COORDINATE_PAIR_RE.finditer(plain))
    if not matches:
        return ''
    residue = _COORDINATE_PAIR_RE.sub(' ', plain)
    residue = re.sub(r'\b(?:и|или)\b', ' ', residue, flags=re.I)
    if re.sub(r'[\s,;.]', '', residue):
        return ''
    pairs = []
    for match in matches:
        pair = f'({match.group("x").strip()}; {match.group("y").strip()})'
        candidate = f'{{{{{PAIR}: {pair}}}}}'
        if not parse_mask(candidate).is_valid:
            return ''
        pairs.append(pair)
    labels = [
        None if str(match.group('label') or '').casefold() in {'и', 'или'}
        else re.sub(
            r'([A-Za-zА-Яа-я])_\{?([0-9]+)\}?', r'\1_\2',
            str(match.group('label') or '').strip())
        for match in matches
    ]
    if len(set(labels)) == 1:
        candidate = f'{{{{{PAIR}: {"; ".join(pairs)}}}}}'
        if not parse_mask(candidate).is_valid:
            return ''
        return (f'${labels[0]} =$ ' if labels[0] else '') + candidate
    if any(not label for label in labels) or len(set(labels)) != len(labels):
        return ''
    return ', '.join(
        f'${label} =$ {{{{{PAIR}: {pair}}}}}'
        for label, pair in zip(labels, pairs))


def _draft_mask(answer, condition="", exam_codes=None, *, source_number="", subitem_label=""):
    """Черновик маски из текстового «Ответа» для тривиальных случаев;
    '' — не угадали, учитель пишет маску сам."""
    from .ege_policy import ege_draft
    ege = ege_draft(answer, condition, exam_codes, source_number=source_number,
                    subitem_label=subitem_label)
    if ege is not None:
        return ege
    # Стиль формулы (\displaystyle при сохранении задачи) — не часть ответа.
    answer = re.sub(r'\\(?:display|text)style(?![A-Za-z])\s*', '', answer or '')
    kind = formats.oge_kind(exam_codes)
    if kind == '':
        return ''
    if kind:
        text = (answer or '').replace('$', '').strip()
        text = text.replace('{,}', ',')
        candidate = f'{{{{{kind}: {text}}}}}'
        return candidate if parse_mask(candidate).is_valid else ''
    answer = answer.replace('\\operatorname{tg}', '\\tan')
    answer = answer.replace('\\operatorname{ctg}', '\\cot')
    numeric_set = _numeric_math_set(answer, condition)
    if numeric_set:
        return numeric_set
    coordinates = _coordinate_pair_mask(answer, condition)
    if coordinates:
        return coordinates
    ratio_text = answer.replace('$', '').strip()
    # Смысл отношения берём из вопроса, а не из данных («стороны
    # относятся как 3:4:5» ничего не говорит о виде ответа).
    question = ' '.join(_question_sentences(condition))
    # «Как относятся площади треугольников ABD и CBD?» — порядок задан
    # перечислением объектов; без имён и перечисления порядок свободный.
    unordered_ratio = bool(_UNORDERED_RATIO_RE.search(question)
                           and not re.search(r'считая от', condition or '', re.I)
                           and not _QUANTITY_ENUM_RE.search(question)
                           and not _named_objects(condition))
    if ':' in ratio_text:
        from . import numeric
        try:
            ratio = formats.ratio(ratio_text)
        except numeric.Uncertain:
            # Черновик не должен падать или предлагать непроверенный эталон.
            return ''
        if ratio is not None:
            # «Как относятся площади», «в каком отношении делит» без
            # «считая от» — порядок частей условием не задан.
            kind = PROPORTION if unordered_ratio else RATIO
            return f'{{{{{kind}: {ratio_text}}}}}'
    fraction = re.fullmatch(r'\\[dt]?frac\{(\d+)\}\{(\d+)\}|(\d+)/(\d+)', ratio_text)
    if fraction and re.search(r'отношени|относ[яи]тся', question, re.I):
        # Авторский ответ дробью на «найдите отношение»: принимаем и
        # отношение через двоеточие, и его значение.
        numerator, denominator = [g for g in fraction.groups() if g is not None]
        if int(denominator):
            kind = PROPORTION if unordered_ratio else RATIO
            return f'{{{{{kind}: {numerator}:{denominator} | quotient}}}}'
    from .drafting import contextual_draft
    contextual = contextual_draft(answer, condition)
    if contextual:
        return contextual if parse_mask(contextual).is_valid else ''
    if contextual == '' and re.search(
            r'реши\w*\s+(?:следующ\w*\s+)?(?:уравнен|систем)|'
            r'найди\w*\s+(?:все\s+)?корни', condition or '', re.I):
        return ''
    stripped = re.sub(r'\s+', ' ', answer.replace('$', ' ')).strip().rstrip('.')
    if (re.fullmatch(r'\\?\{[^;,{}]*\\?\}', stripped) and sets.parse_set(stripped)
            and sets.numeric_value(stripped) is not None):
        # Ответ-множество из одного элемента {3}: поле множества, а не число;
        # несколько элементов {-2;1} разбирает общая ветка set ниже.
        return f'{{{{{SET}: {_unwrap_set_braces(stripped)}}}}}'
    if (_SIMPLIFY_CONTEXT_RE.search(condition or '') and re.search(r'\\sqrt|\^', stripped)
            and '=' not in stripped and sets.numeric_value(stripped) is not None):
        # «Вынесите множитель из-под знака корня»: число совпадает и у
        # \sqrt{8}, требование к виду записи держит только simplify.
        # «Освободитесь от иррациональности»: корень в знаменателе — условие.
        option = ' | rational' if _RATIONAL_CONTEXT_RE.search(condition) else ''
        return f'{{{{{SIMPLIFY}: {stripped}{option}}}}}'
    single_numeric = _single_numeric_math(answer)
    if single_numeric:
        return single_numeric
    text = answer.replace('$', ' ').strip()
    if not text:
        return ''
    text = re.sub(r'\s+', ' ', text)
    low = normalize(text).lower().rstrip('.')
    if re.fullmatch(r'да(?:\s*\(см\.[^)]*\))?', low):
        return '{{yesno: да}}'
    if re.fullmatch(r'нет(?:\s*\(см\.[^)]*\))?', low):
        return '{{yesno: нет}}'
    if re.search(r'существу(?:ет|ют)\s+ли', condition or '', re.I) \
            and low in {'существует', 'существуют'}:
        return '{{yesno: да}}'
    if re.search(r'могут\s+ли', condition or '', re.I) \
            and low == 'не могут':
        return '{{yesno: нет}}'
    for preset, options in PRESETS.items():
        if low in options or (preset == 'parity' and low in ('четная', 'нечетная')):
            return f'{{{{{preset}: {low}}}}}'
    if sets.numeric_value(text) is not None and '=' not in text:
        return f'{{{{{NUMBER}: {text}}}}}'
    # «При каких значениях k и b …» — два параметра: ответ (2; 3) — пара,
    # а не промежуток одной переменной.
    parameters = re.search(
        r'при каких значениях\s+(?:параметр[а-яё]*\s+)?((?:\$?\\?[a-z]\$?)(?:\s*(?:,|и)\s*\$?\\?[a-z]\$?)*)',
        condition or '', re.I)
    several = bool(parameters and len(re.findall(r'[a-z]', parameters.group(1))) > 1)
    interval = bool(_INTERVAL_CONTEXT_RE.search(condition or '') and not several
                    and re.fullmatch(r'[(\[][^;()]+;[^;()]+[)\]]', text))
    if interval and sets.parse_range(text) is not None:
        # Промежуток-ответ неравенства, а не координаты точки.
        return f'{{{{{RANGE}: {text}}}}}'
    if '(' in text and not interval and sets.parse_pairs(text, coordinate_comma=False):
        return f'{{{{{PAIR}: {text}}}}}'
    if re.search(r'[<>≤≥\[\]∪]|\\infty|\\le|\\ge|\\cup', text) \
            and len(_free_letters(text)) <= 1 and sets.parse_range(text) is not None:
        return f'{{{{{RANGE}: {text}}}}}'
    if (';' in text or '\\pm' in text or low in sets.EMPTY_WORDS) \
            and sets.parse_set(text) is not None:
        payload = '' if low in sets.EMPTY_WORDS else _unwrap_set_braces(text)
        draft = f'{{{{{SET}: {payload}}}}}'
        return draft if parse_mask(draft).is_valid else ''
    expr = expressions.parse_expr(text)
    if expr is None:
        return ''
    from sympy import Eq, Expr
    if isinstance(expr, Eq):
        return f'{{{{{EQUATION}: {text}}}}}'
    if isinstance(expr, Expr):
        return f'{{{{{SIMPLIFY}: {text}}}}}'
    return ''


def _mask_accepts_own_references(source):
    """Не предлагаем маску, которая отвергает свой же эталон."""
    if not source:
        return False
    spec = parse_mask(source)
    if not spec.is_valid or not spec.slots:
        return False
    try:
        # Черновик необязателен: занятый вычислитель не задерживает импорт
        # и не превращает подсказку редактора в ошибку HTTP 500.
        with formulas.without_worker_wait():
            for slot in spec.slots:
                if slot.kind == CHOICE:
                    value = slot.correct
                elif slot.kind == ORDER:
                    value = '|'.join(str(index) for index in range(len(slot.items)))
                else:
                    value = slot.reference
                if check_slot(slot, value) != OK:
                    return False
    except formulas.FormulaUnavailable:
        return False
    return True


def draft_mask(answer, condition="", exam_codes=None, *, source_number="", subitem_label=""):
    """Безопасный черновик маски; ``''`` означает ручную сверку."""
    candidate = _draft_mask(
        answer, condition, exam_codes,
        source_number=source_number, subitem_label=subitem_label)
    return candidate if _mask_accepts_own_references(candidate) else ''
