"""Ответ по маске: S133–S138. Разбор и сверку проверяют тесты assignments/."""
import json
from unittest import mock

from django.core.cache import caches
from django.test import SimpleTestCase

from assignments.checks.formulas import FormulaUnavailable

from . import answers, kinds, masks, payload
from .models import Answer
from .samples import sample
from .test_engine import GameCase, at
from .test_sets import QuizCase

ROOTS = '$x\\in$ {{set: -2; 1}}'


class MaskTests(SimpleTestCase):
    def setUp(self):
        caches['numeric'].clear()

    def code(self, call, *args):
        with self.assertRaises(masks.MaskAnswerError) as caught:
            call(*args)
        return caught.exception.code

    def test_right_and_wrong(self):
        cases = [
            ('{{number: 12}}', '12', True), ('{{number: 12}}', '13', False), ('{{number: \\frac{1}{2}}}', '0,5', True),
            (ROOTS, '1; -2', True), (ROOTS, '1', False), ('{{choice: *да|нет}}', 'да', True), ('{{choice: *да|нет}}', 'нет', False),
            ('{{decimal: -0,5}}', '-0,5', True), ('{{range: (1;2)}}', '(1;2)', True),
            ('{{expression: 2a+3}}', '3+a+a', True), ('{{equation: y=x+5}}', '2y=2x+10', True),
        ]
        for mask, value, expected in cases:
            with self.subTest(mask=mask, value=value):
                self.assertEqual(masks.problems(mask), [])
                self.assertIs(masks.is_correct(mask, masks.clean(mask, {'a_s1': value})), expected)

    def test_every_field_counts(self):
        mask = '{{number: 1}} и {{number: 2}}'
        self.assertTrue(masks.is_correct(mask, masks.clean(mask, {'a_s1': '1', 'a_s2': '2'})))
        self.assertFalse(masks.is_correct(mask, masks.clean(mask, {'a_s1': '1', 'a_s2': '3'})))

    def test_s133_empty_field(self):
        mask = '{{number: 1}} и {{number: 2}}'
        for raw in ({}, {'a_s1': '1'}, {'a_s1': '1', 'a_s2': '  '}, None, 5, 'a', {'a_s1': 1, 'a_s2': 2}):
            with self.subTest(raw):
                self.assertEqual(self.code(masks.clean, mask, raw), 'empty')

    def test_no_solutions_box(self):
        self.assertTrue(masks.is_correct('{{set: }}', masks.clean('{{set: }}', {'a_s1_none': '1'})))

    def test_order_comes_in_tokens(self):
        mask = '{{order: 3|2|1}}'
        slot = masks._spec(mask).slots[0]
        tokens = slot.order_tokens(masks.PREFIX)
        html = masks.fields(mask)
        for token in tokens.values():
            self.assertIn(token, html)
        raw = {f'a_s1_{k}': tokens[k] for k in range(3)}
        self.assertTrue(masks.is_correct(mask, masks.clean(mask, raw)))
        raw['a_s1_0'], raw['a_s1_1'] = raw['a_s1_1'], raw['a_s1_0']
        self.assertFalse(masks.is_correct(mask, masks.clean(mask, raw)))
        self.assertEqual(self.code(masks.clean, mask, {'a_s1_0': tokens[0]}), 'empty')

    def test_s135_unreadable(self):
        self.assertEqual(self.code(masks.is_correct, '{{number: 12}}', {'s1': '1+'}), 'unreadable')
        self.assertEqual(self.code(masks.is_correct, '{{decimal: 0,5}}', {'s1': '1/2'}), 'bad_format')
        self.assertEqual(self.code(masks.clean, '{{number: 12}}', {'a_s1': '1' * 201}), 'unreadable')

    def test_problems(self):
        self.assertEqual(masks.problems(' '), ['Создайте маску'])
        for bad in ('просто текст', '{{number: }}', '{{нет: 1}}', '{{choice: а|б}}', 'я' * 2001, '{{number: 1}}' * 11):
            with self.subTest(bad[:20]):
                self.assertTrue(masks.problems(bad))

    def test_problems_are_remembered(self):
        self.assertEqual(masks.problems('{{number: 77}}', cached_only=True), [masks.NOT_CHECKED])
        masks.problems('{{number: 77}}')
        with mock.patch.object(masks, 'parse_mask', side_effect=AssertionError):
            self.assertEqual(masks.problems('{{number: 77}}', cached_only=True), [])

    def test_draft(self):
        cases = {'12': '{{number: 12}}', '10 см': '{{number: 10}} см', '2,5 кг': '{{number: 2,5}} кг', '-2; 1': '{{set: -2; 1}}',
                 'y=x+5': '{{equation: y=x+5}}', '(2;3)': '{{pair: (2;3)}}', 'да': '{{yesno: да}}', 'на 3 больше': ''}
        for answer, expected in cases.items():
            with self.subTest(answer):
                self.assertEqual(masks.draft(answer, 'Решите задачу'), expected)

    def test_draft_accepts_own_answer(self):
        for answer in ('12', '$\\frac{1}{2}$', '-2; 1', '(1;+\\infty)', '30%'):
            with self.subTest(answer):
                self.assertEqual(masks.problems(masks.draft(answer, '')), [])

    def test_fields_have_no_answers(self):
        for mask, secret in ((ROOTS, '-2'), ('{{number: 77}}', '77'), ('{{expression: 7a}}', '7a'), ('{{choice: да|*нет}}', '*'),
                             ('{{order: 5|6|7}}', '5|6'), ('{{number: 3 ~ 0,25}}', '0,25'), ('| a |\n|---|\n| {{digits: 456}} |', '456')):
            with self.subTest(mask):
                self.assertNotIn(secret, masks.fields(mask))
                self.assertNotIn(secret, masks.filled(mask))
                self.assertIn('mask-value', masks.right(mask))

    def test_typed_html_is_escaped(self):
        self.assertNotIn('<img', masks.filled('{{number: 1}}', {'s1': '<img src=x>'}))
        self.assertNotIn('<img', masks.fields('<img src=x> {{number: 1}}'))


class KindsWithMaskTests(SimpleTestCase):
    """Своя маска бывает у числа, подсказок, слова и списка."""

    def setUp(self):
        caches['numeric'].clear()

    def right(self, q, raw):
        return kinds.is_correct(q, kinds.clean_answer(q, raw))

    def test_own_mask_replaces_the_answer(self):
        mask = 'Скорость {{number: 60}} {{choice: *км/ч|м/с}}'
        for kind in ('num', 'hint', 'word', 'list'):
            with self.subTest(kind):
                q = sample(kind, mask=mask)
                self.assertEqual(kinds.errors({**q, 'data': {**q['data'], 'answer': None}}), [])
                self.assertTrue(self.right(q, {'a_s1': '60', 'a_s2': 'км/ч'}))
                self.assertFalse(self.right(q, {'a_s1': '60', 'a_s2': 'м/с'}))
                self.assertIn('Скорость', kinds.reveal(q)['answer'])
                self.assertIn('a_s2', kinds.public(q, 1)['fields'])
                self.assertTrue(kinds.errors(sample(kind, mask='без полей')))

    def test_number_without_mask_stays_a_plain_field(self):
        for kind in ('num', 'hint'):
            self.assertNotIn('fields', kinds.public(sample(kind, mask='  '), 1))
        self.assertTrue(self.right(sample('num'), '12,5'))

    def test_hints_are_checked_with_a_mask_too(self):
        self.assertEqual(kinds.errors(sample('hint', mask='{{number: 1}}', hints=['одна'])), ['Нужны хотя бы две подсказки'])

    def test_word(self):
        q = sample('word')
        self.assertEqual(kinds.errors(q), [])
        for value in ('Пифагор', ' ПИФАГОР. ', 'теорема  пифагора', 'Пифaгop'):
            with self.subTest(value):
                self.assertTrue(self.right(q, {'a_s1': value}))
        self.assertFalse(self.right(q, {'a_s1': 'Пифагора'}))
        self.assertTrue(self.right(sample('word', answer='A'), {'a_s1': 'а'}))
        self.assertTrue(self.right(sample('word', answer='ёлка'), {'a_s1': 'елка'}))
        for bad in ('', ' | ', 'да|', '{x}', '$x$', 'я' * 201):
            with self.subTest(bad[:5]):
                self.assertTrue(kinds.errors(sample('word', answer=bad)))

    def test_list(self):
        q = sample('list')
        self.assertEqual(kinds.errors(q), [])
        self.assertTrue(self.right(q, {'a_s1': 'тупой'}))
        self.assertFalse(self.right(q, {'a_s1': 'острый'}))
        self.assertIn('<select', kinds.public(q, 1)['fields'])
        for bad in ({'options': ['a']}, {'answer': None}, {'options': ['a', 'a']}, {'options': ['$x$', 'b']}, {'options': ['*a', 'b']},
                    {'options': ['a|b', 'c']}, {'options': list('abcdefghi')}):
            with self.subTest(bad):
                self.assertTrue(kinds.errors(sample('list', **bad)))
        self.assertTrue(masks.problems('{{choice: $x$|*y}}'))


class MaskGameTests(GameCase):
    # S134, S136, S138: после отправки поля закрыты, повтор возвращает «принят»
    STATES = ('S134', 'S136', 'S138')

    def setUp(self):
        super().setUp()
        caches['numeric'].clear()

    def send(self, value, seconds, who=0):
        return answers.submit(self.people[who], 1, {'a_s1': value}, at(seconds))

    def test_answer_is_shown_and_scored(self):
        self.start(sample('mask'), names=('Аня', 'Лев', 'Юля'))
        self.assertEqual(self.send('1;-2', 5), 'accepted')
        self.assertEqual(self.send('5', 6), 'accepted')
        self.assertEqual(Answer.objects.get().value, {'s1': '1;-2'})
        self.assertEqual(self.send('3', 6, who=1), 'accepted')
        people = payload.host(self.game, at(7))['people']
        self.assertEqual([p.get('correct') for p in people], [True, False, None])
        self.assertIn('1;-2', people[0]['value'])
        self.do('close', 8)
        with mock.patch.object(masks, 'is_correct', side_effect=AssertionError('повторная сверка')):
            state = payload.player(self.game, self.people[0], at(9))
        self.assertEqual((state['result']['points'], state['result']['only']), (1000, True))
        self.assertIn('-2; 1', state['answer']['answer'])
        self.assertEqual(payload.screen(self.game, at(9))['review'], {'total': 3, 'right': 1})

    def test_s133_s135_phone_asks_again(self):
        self.start(sample('mask'))
        self.assertEqual(self.send('', 5), 'empty')
        self.assertEqual(self.send('1;;(', 5), 'unreadable')
        self.assertFalse(Answer.objects.exists())
        self.assertEqual(self.send('1;-2', 6), 'accepted')

    def test_s137_busy_keeps_the_first_time(self):
        self.start(sample('mask'))
        with mock.patch.object(masks, 'check_mask', side_effect=FormulaUnavailable):
            self.assertEqual(self.send('1;-2', 5), 'busy')
            self.assertEqual(self.send('1;-2', 6), 'busy')
        self.assertEqual(self.send('1;-2', 9), 'accepted')
        self.assertEqual(Answer.objects.get().elapsed_ms, 3000)
        # Другой ответ получает своё время
        self.assertEqual(self.send('3', 10, who=1), 'accepted')
        self.assertEqual(Answer.objects.latest('pk').elapsed_ms, 8000)

    def test_scoring_uses_the_stored_verdict(self):
        self.start(sample('mask'))
        self.send('1;-2', 5)
        with mock.patch.object(kinds.masks, 'is_correct', side_effect=AssertionError):
            self.do('close', 6)
        self.assertTrue(Answer.objects.get().correct)
