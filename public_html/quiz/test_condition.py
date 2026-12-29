"""Условие контрпримера: разбор, подбор чисел и пределы."""
import time

from django.test import SimpleTestCase

from .condition import ConditionError, ConditionTooHard, TooBig, compile_condition, find, matches


class ConditionTests(SimpleTestCase):
    def test_find(self):
        self.assertEqual(find('не простое(n^2+n+41)', 'n'), [40, 41, 44, 49, 56])
        self.assertEqual(find('n делится на 6 и n > 10', 'n', 3), [12, 18, 24])
        self.assertEqual(find('n^2 < n', 'z'), [])
        self.assertEqual(find('n^3 < n', 'z', 2), [-2, -3])
        self.assertEqual(find('4; 9; 25', 'n'), [4, 9, 25])

    def test_listed_numbers_outside_domain_are_dropped(self):
        self.assertEqual(find('-3; 0; 5', 'n'), [5])
        self.assertEqual(find('-3; 0; 5', 'z'), [-3, 0, 5])

    def test_accepts_answer_the_author_did_not_expect(self):
        self.assertTrue(matches('не простое(n^2+n+41)', 81))
        self.assertFalse(matches('не простое(n^2+n+41)', 39))

    def test_grammar(self):
        cases = [
            ('2n+1 = 7', 3, True), ('2(n+1)(n-1) = 16', 3, True), ('-n^2 = -9', 3, True),
            ('2^n^2 = 512', 3, True), ('n/2 = 1,5', 3, True), ('n <= 3 и n ≥ 3', 3, True),
            ('n = 1 или n = 3 и n > 5', 1, True), ('не n = 1 или n = 1', 1, True),
            ('(n = 1 или n = 3) и n > 5', 1, False), ('N ≠ 3', 3, False), ('n != 3', 4, True),
            ('квадрат(n+1)', 8, True), ('квадрат(-n)', 4, False), ('составное(n)', 4, True),
            ('составное(n)', 3, False), ('составное(n)', 1, False), ('простое(n/2)', 5, False),
            ('n+3 делится  на 5', 7, True), ('n − 1 = 2 × 3', 7, True), ('40', 40, True), ('40', 41, False),
        ]
        for text, n, expected in cases:
            with self.subTest(text, n=n):
                self.assertIs(matches(text, n), expected)

    def test_bad_text(self):
        for text in ('', '  ', 'n+1', 'простое(', 'простое n', 'n > 1)', 'импорт(n)', 'n^n^n > 1 и',
                     '(' * 5000, '-' * 299 + 'n', 'не ' * 90 + 'n > 1', '(n > 1) + 2 > 0', 'не n', 'n > 1 > 0',
                     'n > 1; 3', '1,5; 2', 'простое(n > 1)', 'n $ 1 > 0'):
            with self.subTest(text[:20]), self.assertRaises(ConditionError):
                compile_condition(text)

    def test_long_flat_text_works(self):
        self.assertTrue(matches('n' + '+n' * 140 + ' > 1', 1))

    def test_huge_power_is_quick(self):
        started = time.perf_counter()
        for text in ('n^n^n > 1', '2^(-n) > 0', 'n^400 > 1', '(1/n)^n^n < 1'):
            with self.subTest(text), self.assertRaises(TooBig):
                matches(text, 1_000_000)
        self.assertLess(time.perf_counter() - started, 0.5)

    def test_division_by_zero_does_not_match(self):
        self.assertFalse(matches('1/(n-1) > 0', 1))
        self.assertFalse(matches('не 1/(n-1) > 0', 1))
        self.assertFalse(matches('5 делится на (n-1)', 1))
        self.assertFalse(matches('(n-1)^(-1) > 0', 1))
        self.assertTrue(matches('n = 1 или 1/(n-1) > 0', 1))

    def test_big_values_are_checked_not_guessed(self):
        """Подходит любое число, для которого значение помещается в предел."""
        self.assertTrue(matches('простое(n) и не простое(2^n-1)', 101))
        self.assertTrue(matches('не простое(n^6+n+41)', 410_000))
        self.assertEqual(find('составное(n) и 2^n-2 делится на n', 'n', 1), [341])

    def test_too_big_candidates_are_skipped_in_search(self):
        self.assertEqual(find('n = 3 или 10^n > 10^200', 'n', 2), [3, 201])

    def test_heavy_search_stops(self):
        """Редактор проверяет условие, пока автор печатает: худший случай — доли секунды."""
        heavy = (
            'и '.join(['простое(2^94-3) '] * 16) + 'и n<n',
            ' и '.join(['простое(10^29+319+0n)'] * 12) + ' и n<n',
            '+'.join(['1/n^9'] * 45) + ' = 7',
            'простое(2^521-1+0n) и n<n',
        )
        for text in heavy:
            with self.subTest(text[:30]):
                started = time.perf_counter()
                try:
                    self.assertEqual(find(text, 'z'), [])
                except ConditionTooHard:
                    pass
                self.assertLess(time.perf_counter() - started, 1.5)

    def test_search_result_is_cached_and_not_shared(self):
        find('n > 1990', 'n').append(0)
        self.assertEqual(find('n > 1990', 'n'), [1991, 1992, 1993, 1994, 1995])
        started = time.perf_counter()
        for _ in range(100):
            find('n > 1990', 'n')
        self.assertLess(time.perf_counter() - started, 0.05)

    def test_listed_numbers_over_a_million_and_repeats_are_dropped(self):
        self.assertEqual(find('2000001;2000002;2000003;2000004;2000005;5;5', 'n'), [5])
