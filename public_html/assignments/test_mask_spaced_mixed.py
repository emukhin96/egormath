"""Смешанное число через пробел: «5 1/3», «−1 4/7», «6 31/125».

Ревизия Зива 06.12.2026: такую запись не принимал ни один тип поля, хотя
5\\frac{1}{3} принимался. Пробел между целой частью и правильной дробью из
цифр — сумма, знак перед целой частью относится ко всему числу.
"""
from django.test import SimpleTestCase

from .check_answer import normalize
from .checks import formulas
from .checks.mask import check_slot, parse_mask


class SpacedMixedNumberTests(SimpleTestCase):
    def setUp(self):
        formulas._checked.cache_clear()
        with formulas._failed_lock:
            formulas._failed_inputs.clear()

    def assertVerdicts(self, mask, ok=(), wrong=()):
        spec = parse_mask(mask, validate_references=True)
        self.assertTrue(spec.is_valid, spec.errors)
        for value in ok:
            with self.subTest(mask=mask, value=value):
                self.assertEqual(check_slot(spec.slots[0], value), 'ok')
        for value in wrong:
            with self.subTest(mask=mask, value=value):
                self.assertEqual(check_slot(spec.slots[0], value), 'wrong')

    def test_number(self):
        self.assertVerdicts('{{number: 16/3}}', ok=['5 1/3', r'5\frac13', '16/3'],
                            wrong=['5 2/3', '-5 1/3'])
        self.assertVerdicts('{{number: -11/7}}', ok=['-1 4/7', '−1 4/7', '– 1 4/7'],
                            wrong=['1 4/7', '-1+4/7'])
        self.assertVerdicts('{{number: 781/125}}', ok=['6 31/125', '6,248'],
                            wrong=['6 31/126'])

    def test_collections(self):
        self.assertVerdicts('{{set: 16/3; -2}}', ok=['5 1/3; -2', '-2; 5 1/3', 'x=5 1/3; x=-2'],
                            wrong=['5; 1/3; -2'])
        self.assertVerdicts('{{range: x>16/3}}', ok=['x>5 1/3', r'(5 1/3; +\infty)'],
                            wrong=['x<5 1/3'])
        self.assertVerdicts('{{pair: (16/3; -11/7)}}', ok=['(5 1/3; -1 4/7)'],
                            wrong=['(-1 4/7; 5 1/3)'])

    def test_with_explicit_product(self):
        self.assertVerdicts(r'{{expression: \frac{7}{2}a}}', ok=['3 1/2*a', r'3 1/2 \cdot a'],
                            wrong=['3*1/2*a'])

    def test_other_spaced_digits_are_not_mixed_numbers(self):
        # Неправильная дробь, нуль в числителе, соседство с дробью, степенью,
        # десятичной точкой или буквой — не смешанное число.
        for text in ('5 4/3', '5 0/3', '2/5 1/3', 'x^2 1/3', '1.5 1/3',
                     '5 1/3x', 'a2 1/3', '5 1/3/2', '5 1/3.5'):
            with self.subTest(text=text):
                self.assertNotIn(r'\frac', normalize(text))
        self.assertEqual(normalize('-5 1/3'), r'-5\frac{1}{3}')
        self.assertEqual(normalize('5 1/3; 2 1/2'), r'5\frac{1}{3}; 2\frac{1}{2}')
