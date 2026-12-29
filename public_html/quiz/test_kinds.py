"""Девять типов вопросов: ошибки автора, ответ участника, что видно до разбора."""
import json
from fractions import Fraction

from django.test import SimpleTestCase

from . import kinds
from .models import Kind
from .samples import SAMPLES, sample


class ErrorsTests(SimpleTestCase):
    def assert_error(self, q, text):
        self.assertIn(text, kinds.errors(q))

    def test_samples_are_ready(self):
        self.assertEqual(set(SAMPLES), set(Kind.values))
        for kind in Kind.values:
            with self.subTest(kind):
                self.assertEqual(kinds.errors(sample(kind)), [])

    def test_common(self):
        self.assert_error({**sample('tf'), 'text': '  '}, 'Напишите вопрос')
        for seconds in (4, 301, None, '20', True):
            with self.subTest(seconds):
                self.assert_error({**sample('tf'), 'seconds': seconds}, 'Время от 5 до 300 секунд')
        self.assert_error({**sample('tf'), 'text': 'я' * 1001}, 'Вопрос длиннее 1000 знаков')
        self.assert_error({**sample('tf'), 'explanation': 'я' * 1001}, 'Пояснение длиннее 1000 знаков')
        self.assert_error({**sample('tf'), 'kind': 'xx'}, 'Выберите тип вопроса')

    def test_each_kind(self):
        cases = [
            ('tf', {'answer': None}, 'Отметьте верный вариант'),
            ('one', {'options': ['1']}, 'Нужны хотя бы два варианта'),
            ('one', {'options': list('123456789')}, 'Не больше 8 вариантов'),
            ('one', {'options': ['1', ' ', '3']}, 'Заполните пустые варианты'),
            ('one', {'options': ['1', 'я' * 201]}, 'Вариант длиннее 200 знаков'),
            ('one', {'answer': 3}, 'Отметьте верный вариант'),
            ('one', {'answer': True}, 'Отметьте верный вариант'),
            ('one', {'options': None}, 'Нужны хотя бы два варианта'),
            ('err', {'options': ['1']}, 'Нужны хотя бы две строки'),
            ('err', {'options': list('1234567')}, 'Не больше 6 строк'),
            ('err', {'answer': None}, 'Отметьте строку с ошибкой'),
            ('poll', {'options': []}, 'Нужны хотя бы два варианта'),
            ('num', {'answer': 'abc'}, 'Введите число, например 12,5 или 1/2'),
            ('near', {'answer': ''}, 'Введите число, например 12,5 или 1/2'),
            ('est', {'answer': '2'}, 'Верное значение должно лежать на шкале'),
            ('est', {'to': '0'}, 'Конец шкалы должен быть больше начала'),
            ('est', {'from': 'x'}, 'Введите концы шкалы'),
            ('est', {'parts': 1}, 'Частей шкалы от 2 до 20'),
            ('est', {'view': 'cube'}, 'Выберите ползунок или стакан'),
            ('est', {'label': 'я' * 201}, 'Подпись длиннее 200 знаков'),
            ('est', {'label': {}}, 'Подпись длиннее 200 знаков'),
            ('ctr', {'condition': ' и '.join(['простое(2^521-1+0n)'] * 9) + ' и n<n'},
             'Условие слишком сложное, упростите его'),
            ('ctr', {'condition': 'n+1'}, 'Исправьте условие'),
            ('ctr', {'condition': 'n < 0'}, 'До 2000 ничего не подошло'),
            ('ctr', {'condition': '2000000'}, 'До 2000 ничего не подошло'),
            ('ctr', {'domain': 'q'}, 'Выберите натуральные или целые числа'),
            ('hint', {'hints': ['Одна']}, 'Нужны хотя бы две подсказки'),
            ('hint', {'hints': list('123456')}, 'Не больше 5 подсказок'),
            ('hint', {'answer': None}, 'Введите число, например 12,5 или 1/2'),
        ]
        for kind, data, text in cases:
            with self.subTest(kind=kind, data=data):
                self.assert_error(sample(kind, **data), text)

    def test_broken_data_is_an_error_not_a_crash(self):
        for kind in (None, [], {}, 5):
            self.assertIn('Выберите тип вопроса', kinds.errors({**sample('tf'), 'kind': kind}))
        for kind in Kind.values:
            for data in (None, [], 'x', {}, {'options': [1, None], 'answer': [], 'hints': {}, 'condition': 5}):
                with self.subTest(kind=kind, data=data):
                    self.assertTrue(kinds.errors({**sample(kind), 'data': data}))


class AnswerTests(SimpleTestCase):
    def test_correct(self):
        cases = [
            ('tf', 1, True), ('tf', 0, False), ('one', 1, True), ('one', 2, False), ('err', 2, True),
            ('num', '25/2', True), ('num', '12.50', True), ('num', '12', False),
            ('ctr', '40', True), ('ctr', '81', True), ('ctr', '39', False),
            ('hint', ' 36 ', True), ('hint', '81', False),
            ('near', '600000', None), ('est', 0.42, None), ('poll', 0, None),
        ]
        for kind, raw, expected in cases:
            with self.subTest(kind=kind, raw=raw):
                q = sample(kind)
                value = kinds.clean_answer(q, raw)
                self.assertEqual(json.loads(json.dumps(value)), value)
                self.assertIs(kinds.is_correct(q, value), expected)

    def test_rejected(self):
        cases = [
            ('num', 'abc', 'not_number'), ('num', '', 'not_number'), ('num', None, 'not_number'),
            ('near', '1/0', 'not_number'), ('hint', '²', 'not_number'),
            ('ctr', '-3', 'wrong_domain'), ('ctr', '0', 'wrong_domain'), ('ctr', '2,5', 'wrong_domain'),
            ('ctr', '2 000 000', 'too_big'), ('ctr', 'x', 'not_number'),
            ('one', 3, 'bad_choice'), ('one', -1, 'bad_choice'), ('one', '1', 'bad_choice'), ('tf', True, 'bad_choice'),
            ('poll', 2, 'bad_choice'), ('est', 1.01, 'bad_choice'), ('est', None, 'not_number'),
            ('est', float('nan'), 'not_number'),
        ]
        for kind, raw, code in cases:
            with self.subTest(kind=kind, raw=raw), self.assertRaises(kinds.AnswerError) as caught:
                kinds.clean_answer(sample(kind), raw)
            self.assertEqual(caught.exception.code, code)

    def test_integers_domain(self):
        q = sample('ctr', condition='n < -1', domain='z')
        self.assertTrue(kinds.is_correct(q, kinds.clean_answer(q, '-3')))
        with self.assertRaises(kinds.AnswerError) as caught:
            kinds.clean_answer(q, '-1000001')
        self.assertEqual(caught.exception.code, 'too_big')

    def test_value_too_big_to_check_is_not_marked_wrong(self):
        q = sample('ctr', condition='не простое(2^n-1)')
        with self.assertRaises(kinds.AnswerError) as caught:
            kinds.clean_answer(q, '500000')
        self.assertEqual(caught.exception.code, 'too_big')

    def test_estimate_ends_of_scale(self):
        q = sample('est', answer='1/2', **{'from': '1/3', 'to': '2/3'})
        shown = kinds.public(q, 1)
        for end, exact in (('from', 1 / 3), ('to', 2 / 3)):
            self.assertAlmostEqual(float(Fraction(kinds.clean_answer(q, shown[end]))), exact)
        self.assertEqual(kinds.clean_answer(q, 0.6667), '2/3')
        tiny = sample('est', answer='0', **{'from': '0', 'to': '0,000000001'})
        self.assertAlmostEqual(float(Fraction(kinds.clean_answer(tiny, 4e-10))) * 1e10, 4)

    def test_small_estimate_from_slider(self):
        q = sample('est')
        self.assertAlmostEqual(float(Fraction(kinds.clean_answer(q, 1e-05))), 1e-05)


class PublicTests(SimpleTestCase):
    def test_no_secrets_before_review(self):
        """Верный ответ, пояснение, условие и закрытые подсказки не уходят на экраны."""
        secrets = {'num': ['12,5', '25/2'], 'near': ['604'], 'est': ['3/8', '0.375', 'label'],
                   'ctr': ['простое(', 'condition'], 'hint': ['квадрат', 'чётное', '36'], 'mask': ['-2', '{{'],
                   'word': ['Пифагор', '{{'], 'list': ['*', '{{']}
        for kind in Kind.values:
            with self.subTest(kind):
                q = {**sample(kind), 'text': 'Текст'}
                text = json.dumps(kinds.public(q, 1), ensure_ascii=False)
                for secret in ['"answer"', 'explanation', 'Пояснение', *secrets.get(kind, [])]:
                    self.assertNotIn(secret, text)

    def test_public_fields(self):
        self.assertEqual(kinds.public(sample('tf'), 1)['options'], ['Верно', 'Неверно'])
        hint = kinds.public(sample('hint', double=True), 2)
        self.assertEqual(hint['hints'], ['Оно двузначное', 'Это точный квадрат'])
        self.assertEqual((hint['hints_total'], hint['price']), (4, 1600))
        est = kinds.public(sample('est'), 1)
        self.assertEqual((est['from'], est['to'], est['parts'], est['view']), (0, 1, 4, 'glass'))

    def test_reveal(self):
        self.assertEqual(kinds.reveal(sample('one'))['answer'], 1)
        self.assertEqual(kinds.reveal(sample('ctr'))['answer'], 40)
        self.assertEqual(kinds.reveal(sample('num'))['answer'], 12.5)
        self.assertEqual(len(kinds.reveal(sample('hint'))['hints']), 4)
        self.assertEqual(kinds.reveal(sample('est'))['label'], '$\\frac{3}{8}$')
        self.assertIsNone(kinds.reveal(sample('poll'))['answer'])
