"""Условие контрпримера: «не простое(n^2+n+41)» или числа через «;».

Автор вопроса «Контрпример» пишет, при каких n утверждение неверно, а сервер
проверяет этим условием число участника. Разбор — рекурсивный спуск без
``eval``; приоритеты от слабого к сильному: «или», «и», «не», сравнение,
``+ -``, ``* /`` (и умножение без знака: ``2n``), унарный минус, ``^``.
Счёт точный (Fraction). Деление на ноль и дробный показатель означают, что n
не подходит. Если значение не помещается в ``MAX_VALUE``, проверка не гадает,
а бросает ``TooBig``: участник вводит число поменьше, подбор идёт дальше.

Условие пишет человек, поэтому счёт ограничен и по работе (``Run.spend``):
подбор вызывается, пока автор печатает, и не должен занимать сервер.
"""
import math
import re
from fractions import Fraction
from functools import lru_cache

from sympy import isprime

MAX_LENGTH = 300
MAX_DEPTH = 30
MAX_VALUE = 10 ** 300
MAX_BITS = MAX_VALUE.bit_length()
SEARCH_LIMIT = 2000
# Больше участник ввести не может (explanation.md, раздел «Контрпример»)
MAX_COUNTEREXAMPLE = 1_000_000
# Работа в условных единицах, примерно микросекундах
SEARCH_BUDGET = 1_000_000
MATCH_BUDGET = 200_000

NUMBER, BOOL = 'число', 'условие'


class ConditionError(ValueError):
    """Условие не читается."""


class ConditionTooHard(ConditionError):
    """Условие читается, но подбор чисел занял бы слишком много времени."""


class ConditionBusy(ConditionError):
    """Подбор отложен: на него в этом запросе не осталось времени."""


class TooBig(ArithmeticError):
    """Значение при этом n больше предела: верно условие или нет, неизвестно."""


class Unfit(ArithmeticError):
    """Значение при этом n не определено."""


class OutOfBudget(Exception):
    pass


class Run:
    """Один прогон условия: текущее n и остаток работы."""

    def __init__(self, budget):
        self.n = None
        self.left = budget

    def spend(self, cost):
        self.left -= cost
        if self.left < 0:
            raise OutOfBudget


def parse_number(text):
    """``12,5``, ``1/2``, ``604 800``, ``-3`` → Fraction, иначе ``None``."""
    text = re.sub(r'\s', '', str(text)).replace(',', '.').replace('−', '-')
    if not re.fullmatch(r'-?[0-9]{1,30}(\.[0-9]{1,30}|/[0-9]{1,30})?', text):
        return None
    try:
        return Fraction(text)
    except ZeroDivisionError:
        return None


def _prime(run, x):
    bits = x.numerator.bit_length()
    run.spend(30 + bits * bits // 100 + bits ** 3 // 100_000)
    return bool(isprime(x.numerator))


def _is_prime(run, x):
    return x.denominator == 1 and x > 1 and _prime(run, x)


def _is_composite(run, x):
    return x.denominator == 1 and x > 3 and not _prime(run, x)


def _is_square(run, x):
    return x.denominator == 1 and x >= 0 and math.isqrt(x.numerator) ** 2 == x


FUNCTIONS = {'простое': _is_prime, 'составное': _is_composite, 'квадрат': _is_square}


def _checked(run, x):
    run.spend(2 + (x.numerator.bit_length() + x.denominator.bit_length()) // 50)
    if abs(x.numerator) > MAX_VALUE or x.denominator > MAX_VALUE:
        raise TooBig
    return x


def _divide(a, b):
    if b == 0:
        raise Unfit
    return a / b


def _power(a, b):
    if b.denominator != 1 or (a == 0 and b < 0):
        raise Unfit
    if abs(a) != 1 and a != 0:
        # Размер результата известен заранее: огромную степень не считаем
        size = max(abs(a.numerator), a.denominator).bit_length() - 1
        if size * abs(b.numerator) > MAX_BITS:
            raise TooBig
        return a ** b.numerator
    if a == 0:
        return Fraction(1 if b == 0 else 0)
    return Fraction(1) if a == 1 or b.numerator % 2 == 0 else Fraction(-1)


ARITHMETIC = {
    '+': lambda a, b: a + b, '-': lambda a, b: a - b, '*': lambda a, b: a * b, '/': _divide, '^': _power,
}
COMPARISONS = {
    '=': lambda a, b: a == b, '!=': lambda a, b: a != b, '<': lambda a, b: a < b, '>': lambda a, b: a > b,
    '<=': lambda a, b: a <= b, '>=': lambda a, b: a >= b,
    'делится на': lambda a, b: _divide(a, b).denominator == 1,
}
SYNONYMS = {'≤': '<=', '≥': '>=', '≠': '!=', '−': '-', '×': '*', '·': '*'}
TOKEN = re.compile(r'делится\s+на(?![а-яё])|[а-яё]+|n|[0-9]+(?:\.[0-9]+)?|<=|>=|!=|\S')


class _Parser:
    """Каждый метод возвращает пару «вид значения, функция от Run»."""

    def __init__(self, text):
        tokens = TOKEN.findall(text.lower().replace(',', '.'))
        self.tokens = [SYNONYMS.get(t, ' '.join(t.split())) for t in tokens]
        self.pos = 0
        self.depth = 0

    def parse(self):
        kind, func = self.either()
        if self.pos < len(self.tokens) or kind != BOOL:
            raise ConditionError
        return func

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def eat(self, *variants):
        token = self.peek()
        if token in variants:
            self.pos += 1
            return token
        return None

    def need(self, token):
        if not self.eat(token):
            raise ConditionError

    def nested(self, method):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ConditionError
        result = method()
        self.depth -= 1
        return result

    @staticmethod
    def want(kind, node):
        if node[0] != kind:
            raise ConditionError
        return node[1]

    def either(self):
        node = self.both()
        while self.eat('или'):
            left, right = self.want(BOOL, node), self.want(BOOL, self.both())
            node = BOOL, lambda run, a=left, b=right: a(run) or b(run)
        return node

    def both(self):
        node = self.negation()
        while self.eat('и'):
            left, right = self.want(BOOL, node), self.want(BOOL, self.negation())
            node = BOOL, lambda run, a=left, b=right: a(run) and b(run)
        return node

    def negation(self):
        if self.eat('не'):
            inner = self.want(BOOL, self.nested(self.negation))
            return BOOL, lambda run: not inner(run)
        return self.comparison()

    def comparison(self):
        node = self.total()
        sign = self.eat(*COMPARISONS)
        if not sign:
            return node
        left, right, compare = self.want(NUMBER, node), self.want(NUMBER, self.total()), COMPARISONS[sign]
        return BOOL, lambda run: compare(left(run), right(run))

    def binary(self, sign, node, other):
        left, right, action = self.want(NUMBER, node), self.want(NUMBER, other), ARITHMETIC[sign]
        return NUMBER, lambda run: _checked(run, action(left(run), right(run)))

    def total(self):
        node = self.product()
        while sign := self.eat('+', '-'):
            node = self.binary(sign, node, self.product())
        return node

    def product(self):
        node = self.signed()
        while True:
            sign = self.eat('*', '/')
            if not sign and self.peek() not in ('n', '('):
                return node
            node = self.binary(sign or '*', node, self.signed())

    def signed(self):
        if self.eat('-'):
            inner = self.want(NUMBER, self.nested(self.signed))
            return NUMBER, lambda run: -inner(run)
        return self.power()

    def power(self):
        node = self.atom()
        if self.eat('^'):
            return self.binary('^', node, self.nested(self.signed))
        return node

    def atom(self):
        token = self.peek()
        self.pos += 1
        if token == 'n':
            return NUMBER, lambda run: run.n
        if token == '(':
            node = self.nested(self.either)
            self.need(')')
            return node
        if token in FUNCTIONS:
            self.need('(')
            inner, test = self.want(NUMBER, self.nested(self.total)), FUNCTIONS[token]
            self.need(')')
            return BOOL, lambda run: test(run, inner(run))
        if token and token[0] in '0123456789':
            value = Fraction(token)
            if abs(value) > MAX_VALUE or value.denominator > MAX_VALUE:
                raise ConditionError
            return NUMBER, lambda run: value
        raise ConditionError


def _listed(text):
    """Числа через «;» без повторов или ``None``, если это не список."""
    values = [parse_number(part) for part in text.split(';')]
    if None in values:
        return None
    if any(value.denominator != 1 for value in values):
        raise ConditionError
    return list(dict.fromkeys(int(value) for value in values))


@lru_cache(maxsize=256)
def _compiled(text):
    """Список чисел или функция от Run."""
    text = text.strip()
    if not text or len(text) > MAX_LENGTH:
        raise ConditionError
    listed = _listed(text)
    return _Parser(text).parse() if listed is None else listed


def _check(func, run, n):
    run.n = Fraction(n)
    try:
        return bool(func(run))
    except Unfit:
        return False


def compile_condition(text):
    """Функция «подходит ли n»; бросает ``TooBig``, если проверить n нельзя."""
    source = _compiled(text)
    if isinstance(source, list):
        return source.__contains__

    def check(n):
        try:
            return _check(source, Run(MATCH_BUDGET), n)
        except OutOfBudget:
            raise TooBig from None
    return check


def matches(text, n):
    return compile_condition(text)(n)


def _candidates(domain):
    for n in range(1, SEARCH_LIMIT + 1):
        yield n
        if domain == 'z':
            yield -n


def _found(text, domain, limit):
    source = _compiled(text)
    if isinstance(source, list):
        return tuple(n for n in source
                     if abs(n) <= MAX_COUNTEREXAMPLE and (domain == 'z' or n > 0))[:limit]
    found, run = [], Run(SEARCH_BUDGET)
    for n in _candidates(domain):
        try:
            if _check(source, run, n):
                found.append(n)
        except TooBig:
            continue
        except OutOfBudget:
            if not found:
                raise ConditionTooHard from None
            break
        if len(found) == limit:
            break
    return tuple(found)


# (условие, domain, сколько искали) → числа или None, если подбор слишком долгий.
# lru_cache не годится: он не помнит исключений, и сложное условие считалось бы снова
_cache = {}
CACHE_SIZE = 512
# Редактор спрашивает 6 чисел, проверка набора 5, разбор 1: ищем один раз
USUAL_LIMIT = 6


def find(text, domain, limit=5, cached_only=False):
    """Первые подходящие числа до 2000. ``domain``: ``'n'`` — натуральные,
    ``'z'`` — целые (после каждого n проверяется −n). С ``cached_only``
    вместо нового подбора — ``ConditionBusy``."""
    key = (text, domain, max(limit, USUAL_LIMIT))
    if key not in _cache:
        if cached_only:
            raise ConditionBusy
        try:
            numbers = _found(*key)
        except ConditionTooHard:
            numbers = None
        while len(_cache) >= CACHE_SIZE:
            _cache.pop(next(iter(_cache), None), None)
        _cache[key] = numbers
        # Соседний поток мог уже вытеснить запись, поэтому её не перечитываем
    else:
        numbers = _cache.get(key)
    if numbers is None:
        raise ConditionTooHard
    return list(numbers[:limit])
