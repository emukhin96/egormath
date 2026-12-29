"""Условие контрпримера: «не простое(n^2+n+41)» или числа через «;».

Автор вопроса «Контрпример» пишет, при каких n утверждение неверно, а сервер
проверяет этим условием число участника. Разбор — рекурсивный спуск без
``eval``; приоритеты от слабого к сильному: «или», «и», «не», сравнение,
``+ -``, ``* /`` (и умножение без знака: ``2n``), унарный минус, ``^``.
Счёт точный (Fraction). Деление на ноль, дробный показатель и числа больше
``MAX_VALUE`` означают, что n не подходит, а не ошибку.
"""
import math
import re
from fractions import Fraction
from functools import lru_cache

from sympy import isprime

MAX_LENGTH = 300
MAX_DEPTH = 30
MAX_VALUE = 10 ** 30
MAX_BITS = MAX_VALUE.bit_length()
SEARCH_LIMIT = 2000

NUMBER, BOOL = 'число', 'условие'


class ConditionError(ValueError):
    """Условие не читается."""


class Unfit(ArithmeticError):
    """Значение не вычисляется при этом n."""


def parse_number(text):
    """``12,5``, ``1/2``, ``604 800``, ``-3`` → Fraction, иначе ``None``."""
    text = re.sub(r'\s', '', str(text)).replace(',', '.').replace('−', '-')
    if not re.fullmatch(r'-?[0-9]{1,30}(\.[0-9]{1,30}|/[0-9]{1,30})?', text):
        return None
    try:
        return Fraction(text)
    except ZeroDivisionError:
        return None


def _is_prime(x):
    return x.denominator == 1 and x > 1 and bool(isprime(x.numerator))


def _is_composite(x):
    return x.denominator == 1 and x > 3 and not isprime(x.numerator)


def _is_square(x):
    return x.denominator == 1 and x >= 0 and math.isqrt(x.numerator) ** 2 == x


FUNCTIONS = {'простое': _is_prime, 'составное': _is_composite, 'квадрат': _is_square}


def _checked(x):
    if abs(x.numerator) > MAX_VALUE or x.denominator > MAX_VALUE:
        raise Unfit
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
            raise Unfit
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
    """Каждый метод возвращает пару «вид значения, функция от n»."""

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
            node = BOOL, lambda n, a=left, b=right: a(n) or b(n)
        return node

    def both(self):
        node = self.negation()
        while self.eat('и'):
            left, right = self.want(BOOL, node), self.want(BOOL, self.negation())
            node = BOOL, lambda n, a=left, b=right: a(n) and b(n)
        return node

    def negation(self):
        if self.eat('не'):
            inner = self.want(BOOL, self.nested(self.negation))
            return BOOL, lambda n: not inner(n)
        return self.comparison()

    def comparison(self):
        node = self.total()
        sign = self.eat(*COMPARISONS)
        if not sign:
            return node
        left, right, compare = self.want(NUMBER, node), self.want(NUMBER, self.total()), COMPARISONS[sign]
        return BOOL, lambda n: compare(left(n), right(n))

    def binary(self, sign, node, other):
        left, right, action = self.want(NUMBER, node), self.want(NUMBER, other), ARITHMETIC[sign]
        return NUMBER, lambda n: _checked(action(left(n), right(n)))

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
            return NUMBER, lambda n: -inner(n)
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
            return NUMBER, Fraction
        if token == '(':
            node = self.nested(self.either)
            self.need(')')
            return node
        if token in FUNCTIONS:
            self.need('(')
            inner, test = self.want(NUMBER, self.nested(self.total)), FUNCTIONS[token]
            self.need(')')
            return BOOL, lambda n: test(inner(n))
        if token and token[0] in '0123456789':
            value = Fraction(token)
            if abs(value) > MAX_VALUE or value.denominator > MAX_VALUE:
                raise ConditionError
            return NUMBER, lambda n: value
        raise ConditionError


def _listed(text):
    """Числа через «;» или ``None``, если это не список."""
    values = [parse_number(part) for part in text.split(';')]
    if None in values:
        return None
    if any(value.denominator != 1 for value in values):
        raise ConditionError
    return [int(value) for value in values]


def _clean(text):
    text = str(text).strip()
    if not text or len(text) > MAX_LENGTH:
        raise ConditionError
    return text


@lru_cache(maxsize=256)
def compile_condition(text):
    text = _clean(text)
    listed = _listed(text)
    if listed is not None:
        return frozenset(listed).__contains__
    func = _Parser(text).parse()

    def check(n):
        try:
            return bool(func(n))
        except Unfit:
            return False
    return check


def matches(text, n):
    return compile_condition(text)(n)


def find(text, domain, limit=5):
    """Первые подходящие числа до 2000. ``domain``: ``'n'`` — натуральные,
    ``'z'`` — целые (после каждого n проверяется −n)."""
    check = compile_condition(text)
    listed = _listed(_clean(text))
    if listed is not None:
        return [n for n in listed if domain == 'z' or n > 0][:limit]
    found = []
    for n in range(1, SEARCH_LIMIT + 1):
        for candidate in (n, -n) if domain == 'z' else (n,):
            if check(candidate):
                found.append(candidate)
                if len(found) == limit:
                    return found
    return found
