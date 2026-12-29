"""Тесты ядра масок ответа: грамматика, слоты, проверки по типам."""
from fractions import Fraction

from django.test import SimpleTestCase, TestCase

from .check_answer import OK, UNKNOWN, WRONG, check_answer, parse_number
from .checks import (Slot, check_mask, check_slot, collect_values, filled_text,
                     parse_mask, reference_text)
from .checks import expressions, sets


def slot(mask_text):
    spec = parse_mask(mask_text)
    assert spec.is_valid, spec.errors
    return spec.slots[0]


class MaskGrammarTests(SimpleTestCase):
    def test_text_and_slots(self):
        spec = parse_mask(
            'Меньшая сторона равна {{number: 10}} см, большая — '
            '{{number: 30}} см, площадь {{number: 300}} см^2.')
        self.assertTrue(spec.is_valid)
        self.assertEqual(len(spec.slots), 3)
        self.assertEqual([s.name for s in spec.slots], ['s1', 's2', 's3'])
        self.assertEqual(spec.fragments[0], 'Меньшая сторона равна ')
        self.assertIsInstance(spec.fragments[1], Slot)
        self.assertEqual(spec.fragments[-1], ' см^2.')

    def test_latex_double_braces_are_not_slots(self):
        spec = parse_mask(r'Упростите $\frac{1}{x^{2}}$: {{simplify: x^{-2}}}')
        self.assertTrue(spec.is_valid, spec.errors)
        self.assertEqual(len(spec.slots), 1)
        self.assertEqual(spec.slots[0].raw, 'x^{-2}')
        self.assertIn(r'\frac{1}{x^{2}}', spec.fragments[0])

    def test_brace_balance_inside_slot(self):
        spec = parse_mask(r'{{simplify: \frac{2}{a+3}}} и {{set: \{-2;1\}}}')
        self.assertTrue(spec.is_valid, spec.errors)
        self.assertEqual(spec.slots[0].raw, r'\frac{2}{a+3}')
        self.assertEqual(spec.slots[1].data, [-2, 1])

    def test_errors(self):
        cases = {
            '{{foo: 1}}': 'неизвестный тип',
            '{{number: abc}}': 'не разобран как число',
            '{{number: 1': 'не закрыт',
            '{{choice: a}}': 'минимум два варианта',
            '{{choice: a|b}}': 'звёздочкой',
            '{{choice: *a|*b}}': 'звёздочкой',
            'просто текст': 'ни одного слота',
            '{{equation: x+1}}': 'уравнением',
            '{{range: abc}}': 'промежуток',
            '{{pair: 1}}': 'пары вида',
            '{{order: a}}': 'минимум два элемента',
        }
        for text, fragment in cases.items():
            spec = parse_mask(text)
            self.assertFalse(spec.is_valid, text)
            self.assertTrue(
                any(fragment in e for e in spec.errors), (text, spec.errors))

    def test_empty_mask_is_invalid_without_errors(self):
        spec = parse_mask('')
        self.assertFalse(spec.is_valid)
        self.assertEqual(spec.errors, [])

    def test_presets(self):
        s = slot('{{compare: >}}')
        self.assertEqual(s.kind, 'choice')
        self.assertEqual(s.preset, 'compare')
        self.assertEqual(s.options, ['<', '=', '>'])
        self.assertEqual(s.correct, '>')
        s = slot('{{parity: общего вида|периодическая}}')
        self.assertEqual(
            s.options, ['чётная', 'нечётная', 'общего вида', 'периодическая'])
        self.assertEqual(s.correct, 'общего вида')
        s = slot('{{yesno: нет|*не знаю}}')
        self.assertEqual(s.correct, 'не знаю')
        self.assertEqual(s.options, ['да', 'нет', 'не знаю'])

    def test_choice(self):
        s = slot('В классе больше {{choice: мальчиков|*девочек}}')
        self.assertEqual(s.options, ['мальчиков', 'девочек'])
        self.assertEqual(check_slot(s, 'девочек'), OK)
        self.assertEqual(check_slot(s, 'мальчиков'), WRONG)
        self.assertEqual(check_slot(s, ''), '')

    def test_choice_rejects_nonempty_values_outside_available_options(self):
        for payload, correct, wrong in [
            ('{{yesno: нет}}', 'НЕТ', 'да'),
            ('{{choice: чётная|*нечётная}}', 'НЕЧЕТНАЯ', 'чётная'),
            ('{{compare: >}}', '>', '<'),
        ]:
            with self.subTest(payload=payload):
                s = slot(payload)
                self.assertEqual(check_slot(s, correct), OK)
                self.assertEqual(check_slot(s, wrong), WRONG)
                self.assertEqual(check_slot(s, ''), '')
                for invalid in ('0', 'нет;да', 'неизвестно', '>' * 1000):
                    self.assertEqual(check_slot(s, invalid), WRONG)

    def test_display(self):
        spec = parse_mask('Ответ: {{number: 10}} см, {{order: a|b|c}}, {{set: }}')
        self.assertEqual(
            filled_text(spec, {'s1': '10', 's3': '∅'}),
            'Ответ: [10] см, ___, [нет решений]')
        self.assertEqual(
            filled_text(spec, {'s2': '2|0|1'}), 'Ответ: ___ см, [c, a, b], ___')
        self.assertEqual(reference_text(spec), 'Ответ: [10] см, [a, b, c], [∅]')

    def test_order_shuffle_is_stable_and_not_identity(self):
        s = slot(r'{{order: \sqrt[6]{5}|\sqrt[5]{4}|2}}')
        first = s.shuffled('seed')
        self.assertEqual(first, s.shuffled('seed'))
        self.assertNotEqual([i for i, _ in first], [0, 1, 2])
        self.assertEqual(sorted(i for i, _ in first), [0, 1, 2])

    def test_order_form_tokens_hide_indices(self):
        spec = parse_mask('{{order: a|b|c}}')
        slot = spec.slots[0]
        tokens = slot.order_tokens('p')
        self.assertEqual(len(set(tokens.values())), 3)
        self.assertFalse(any(tok in ('0', '1', '2') for tok in tokens.values()))
        data = {f'p_s1_{k}': tokens[k] for k in range(3)}
        self.assertEqual(collect_values(data, 'p', spec), {'s1': '0|1|2'})
        leaked = {f'p_s1_{k}': str(k) for k in range(3)}
        self.assertEqual(collect_values(leaked, 'p', spec), {'s1': ''})


class MaskCheckTests(SimpleTestCase):
    def test_proportion_accepts_numeric_expressions_without_reversing_ratio(self):
        s = slot('{{proportion: 2:1}}')
        for value in ('1/2:1', r'\frac12:1', '1:2', '4:2',
                      '0,5:1', r'2\sqrt{2}:\sqrt{2}', '{1}:2',
                      r'1\frac{1}{2}:3', r'\pi:(\pi/2)', 'π:π/2', 'pi:pi/2'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('3:1', '1:0', '1:2:3', 'x:x', r'\{1\}:2',
                      'x=1:y=2', '1:y=2'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        # Без двоеточия — ошибка записи, а не значения.
        self.assertEqual(check_slot(s, '0,5'), 'format')
        strict = slot('{{ratio: 2:1}}')
        self.assertEqual(check_slot(strict, '1:2'), WRONG)
        self.assertEqual(check_slot(strict, '1/2:1/4'), OK)

    def test_ratio_accepts_equivalent_forms_and_preserves_order(self):
        s = slot('{{ratio: 3:8}}')
        for value in ('6:16', '6/2:8', r'\frac{3}{2}:4', '1.5:4',
                      '1,5:4', '(1+2):8', r'3\sqrt2:8\sqrt2',
                      r'3\pi:8\pi', '-3:-8', r'1\frac12:4'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('8:3', '16:6', '8/2:1.5', r'8\sqrt2:3\sqrt2',
                      '3:0', '3:8:1', 'x:x', r'\{3\}:8'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        self.assertEqual(check_slot(s, '0.375'), 'format')
        # Маски13.15/13.22: дробная запись и общий иррациональный множитель.
        for reference, values in (
                ('3:2', (r'\frac32:1', r'3\sqrt2:2\sqrt2', '1.5:1')),
                ('1:12', (r'\frac1{12}:1', r'\sqrt2:12\sqrt2'))):
            for value in values:
                self.assertEqual(check_slot(slot('{{ratio: '+reference+'}}'), value), OK)

    def test_ratio_is_exact_for_irrational_reference_and_small_scales(self):
        s = slot(r'{{ratio: \sqrt2:1}}')
        for value in (r'\sqrt8:2', r'2:\sqrt2'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in (r'(\sqrt2+10^{-10}):1', '1.4142135623730951:1',
                      r'1:\sqrt2'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        tiny = slot('{{ratio: 1:10^{20}}}')
        self.assertEqual(check_slot(tiny, r'\sqrt2:10^{20}'), WRONG)
        self.assertEqual(check_slot(tiny, r'2:2*10^{20}'), OK)
        zero = slot('{{ratio: 0:1}}')
        self.assertEqual(check_slot(zero, r'(\sqrt2*\sqrt2-2):1'), OK)
        self.assertEqual(check_slot(zero, r'(\sqrt{2+1/10^{100}}-\sqrt2):1'), WRONG)

    def test_ratio_preserves_definedness_and_computation_limits(self):
        s = slot('{{ratio: 2:1}}')
        for value in (r'(2+0*(1/0)):1', r'2:(1+0*\sqrt{-1})',
                      r'2^{1000000000}:1', r'2^{2^{1000}}:1',
                      r'2^{0^0}:1', r'2:(\sqrt2*\sqrt2-2)',
                      r'(2+1/(\sqrt2*\sqrt2-2)):1', '1'*301+':1'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        for value in (r'\sqrt[3]{-8}:-1', r'\sqrt{16}:2',
                      r'(-8)^{1/3}:-1'):
            self.assertEqual(check_slot(s, value), OK, value)

    def test_ratio_checker_unavailability_does_not_save_a_verdict(self):
        from unittest.mock import patch
        from .checks import formulas
        s = slot('{{ratio: 2:1}}')
        with patch.object(formulas, 'check',
                          side_effect=formulas.FormulaUnavailable('занято')) as worker:
            for value in (r'2\sqrt2:\sqrt2', r'(\sqrt2+10^{-60}):1'):
                with self.assertRaises(formulas.FormulaUnavailable):
                    check_slot(s, value)
            self.assertEqual(worker.call_count, 2)

    def test_ratio_drafting_does_not_raise_for_uncertain_reference(self):
        from .checks import draft_mask
        from .checks.ege_policy import ege_draft
        value = r'(\sqrt2+10^{-60}):1'
        self.assertEqual(draft_mask(value), '')
        self.assertEqual(ege_draft(value, '', ['EGE_PROFILE_2027_15']), '')
        self.assertEqual(draft_mask('6/2:8'), '{{ratio: 6/2:8}}')

    def test_ratio_stops_waiting_after_unavailable_worker_and_keeps_numbers(self):
        from unittest.mock import patch
        from .checks import formulas
        spec = parse_mask('{{ratio: 2:1}}; {{ratio: 3:2}}; {{number: 5}}')
        with patch.object(formulas, 'check',
                          side_effect=formulas.FormulaUnavailable('занято')) as worker:
            with self.assertRaises(formulas.FormulaUnavailable) as failure:
                check_mask(spec, {'s1': r'2\sqrt2:\sqrt2',
                                  's2': r'3\sqrt2:2\sqrt2', 's3': '5'})
            worker.assert_called_once()
        self.assertEqual(failure.exception.slot_checks,
                         {'s1': UNKNOWN, 's2': UNKNOWN, 's3': OK})

    def test_proportion_preserves_definedness_and_limits_computation(self):
        s = slot('{{proportion: 2:1}}')
        for value in (r'(2+1/(1/0)):1', r'2:(1+0/(1/0))',
                      r'(2+0*\sqrt{-1}):1', r'2^{1000000000}:1',
                      r'2^{2^{1000}}:1', r'2^{0^0}:1'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        for value in (r'\sqrt[3]{-8}:-1', r'\sqrt{16}:2',
                      r'2^{-1}:1', r'(-8)^{1/3}:-1'):
            self.assertEqual(check_slot(s, value), OK, value)
        zero = slot('{{proportion: 0:1}}')
        for value in (r'\sqrt2/10^{20}:1', r'\sqrt2/10^{400}:1',
                      r'(1/\sqrt2)^{1000}:1'):
            self.assertEqual(check_slot(zero, value), WRONG, value)
        self.assertEqual(check_slot(zero, '0:2'), OK)

    def test_proportion_checker_unavailability_is_not_a_verdict(self):
        from unittest.mock import patch
        from .checks import formulas
        from .checks import formats
        # Пограничная арифметика уходит в воркер; его недоступность — не
        # unknown, а исключение наверх: вердикт не сохраняется, сверка повторится.
        with patch.object(formulas, 'check',
                          side_effect=formulas.FormulaUnavailable('занято')):
            with self.assertRaises(formulas.FormulaUnavailable):
                formats.check_proportion_exact('2:1', '2:1')
        with patch.object(formulas, 'check', side_effect=ValueError('эталон')):
            self.assertEqual(formats.check_proportion_exact('2:1', '2:1'), UNKNOWN)
        # То же через слот: сумма с разницей порядков идёт в точную проверку
        s = slot('{{proportion: 2:1}}')
        with patch.object(formulas, 'check',
                          side_effect=formulas.FormulaUnavailable('занято')) as worker:
            with self.assertRaises(formulas.FormulaUnavailable):
                check_slot(s, r'(\sqrt2+10^{-60}):1')
            worker.assert_called()

    def test_proportion_small_scales_and_irrational_cancellation(self):
        tiny = slot('{{proportion: 1:10^{20}}}')
        self.assertEqual(check_slot(tiny, r'\sqrt{2}:10^{20}'), WRONG)
        self.assertEqual(check_slot(tiny, r'2:2*10^{20}'), OK)
        for reference in ('2:1', '0:1'):
            s = slot('{{proportion: ' + reference + '}}')
            tail = '+2' if reference == '2:1' else ''
            value = r'(10^{20}+\sqrt{2}-10^{20}' + tail + '):1'
            self.assertEqual(check_slot(s, value), WRONG, value)
        self.assertEqual(check_slot(slot('{{proportion: 2:1}}'),
                                   r'(10^{20}+\sqrt{4}-10^{20}):1'), OK)
        self.assertEqual(check_slot(tiny, r'\sqrt2:10^{20}'), WRONG)
        self.assertEqual(check_slot(slot('{{proportion: 0:1}}'),
                                   r'(\sqrt{2}*\sqrt{2}-2):1'), OK)
        self.assertEqual(check_slot(slot('{{proportion: 2:1}}'),
                                   r'(2+1/(\sqrt{2}*\sqrt{2}-2)):1'), WRONG)
        self.assertEqual(check_slot(slot('{{proportion: 0:1}}'),
                                   r'1:(\sqrt{2}*\sqrt{2}-2)'), WRONG)
        self.assertEqual(check_slot(slot('{{proportion: 0:1}}'),
                                   r'(\sqrt{2+1/10^{100}}-\sqrt{2}):1'), WRONG)
        mixed = r'((\sqrt{2}*\sqrt{2}-2)+1):1\frac{1}{2}'
        self.assertEqual(check_slot(slot('{{proportion: 2:1}}'), mixed), WRONG)
        self.assertEqual(check_slot(slot('{{proportion: 2:3}}'), mixed), OK)
        self.assertEqual(check_slot(slot('{{proportion: 0:1}}'),
                                   r'(\sqrt{2}*\sqrt{2}-2):\{1\}'), WRONG)
        for value in (r'((\sqrt{2}*\sqrt{2}-2)-2):\sqrt[3]{-1}',
                      r'((\sqrt{2}*\sqrt{2}-2)+\sqrt[3]{-8}):-1',
                      r'((\sqrt{2}*\sqrt{2}-2)+(-8)^{1/3}):-1'):
            self.assertEqual(check_slot(slot('{{proportion: 2:1}}'), value), OK, value)

    def test_overall_verdict(self):
        spec = parse_mask('{{number: 10}} и {{number: 30}}')
        self.assertEqual(check_mask(spec, {})[0], '')
        self.assertEqual(check_mask(spec, {'s1': '10'})[0], UNKNOWN)
        self.assertEqual(check_mask(spec, {'s1': '10', 's2': '30'})[0], OK)
        self.assertEqual(check_mask(spec, {'s1': '10', 's2': '31'})[0], WRONG)
        overall, per_slot = check_mask(spec, {'s1': 'abc', 's2': '30'})
        self.assertEqual(overall, WRONG)
        self.assertEqual(per_slot, {'s1': WRONG, 's2': OK})
        # Буквенное выражение не является числовым ответом; текст, который
        # не разобран математической грамматикой, остаётся на ручную проверку.
        overall, per_slot = check_mask(spec, {'s1': 'не знаю', 's2': '30'})
        self.assertEqual(overall, UNKNOWN)
        self.assertEqual(per_slot, {'s1': UNKNOWN, 's2': OK})

    def test_number_forms(self):
        s = slot('{{number: 2,5}}')
        for value in ('2,5', '2.50', '5/2', '10/4', r'\frac{5}{2}', r'\frac{10}{4}',
                      '$2.5$', '2 1/2'.replace(' 1/2', r'\frac{1}{2}')):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, '2,4'), WRONG)
        self.assertEqual(check_slot(s, 'два с половиной'), UNKNOWN)

    def test_number_irrational_and_tolerance(self):
        s = slot(r'{{number: \sqrt{2}}}')
        self.assertEqual(check_slot(s, r'\sqrt{2}'), OK)
        self.assertEqual(check_slot(s, '1,41'), WRONG)
        s = slot('{{number: 3,14 ~ 0,01}}')
        self.assertEqual(check_slot(s, '3,14159'), OK)
        self.assertEqual(check_slot(s, '3,1'), WRONG)

    def test_number_accepts_signed_denominators_exactly(self):
        # Положительное отношение может быть записано двумя отрицательными числами.
        positive = slot('{{number: 2/5}}')
        for value in ('-2/-5', '2/+5', r'\frac{-2}{-5}', r'\frac-2-5',
                      r'-\frac{2}{-5}', r'\frac{2}{+5}'):
            with self.subTest(value=value):
                self.assertEqual(parse_number(value), Fraction(2, 5))
                self.assertEqual(check_slot(positive, value), OK)
        negative = slot('{{number: -2/5}}')
        for value in ('2/-5', r'\frac{2}{-5}', r'-\frac{-2}{-5}'):
            with self.subTest(value=value):
                self.assertEqual(parse_number(value), Fraction(-2, 5))
                self.assertEqual(check_slot(negative, value), OK)
                self.assertEqual(check_slot(positive, value), WRONG)
        for value in ('2/-0', '2/+0', r'\frac{2}{-0}', r'\frac{2}{+0}'):
            with self.subTest(value=value):
                self.assertIsNone(parse_number(value))
                self.assertNotEqual(check_slot(positive, value), OK)
        large = '-20000000000000000000000000000000000000002/-5'
        self.assertEqual(parse_number(large), Fraction(20000000000000000000000000000000000000002, 5))
        self.assertEqual(sets.numeric_value(large), parse_number(large))

    def test_pair(self):
        s = slot('{{pair: (2,5; -3); (5; -6)}}')
        self.assertEqual(check_slot(s, '(5; -6); (5/2; -3)'), OK)
        self.assertEqual(check_slot(s, '(2.5;-3),(5;-6)'), OK)
        self.assertEqual(check_slot(s, '(-3; 2,5); (5; -6)'), WRONG)
        self.assertEqual(check_slot(s, '(2,5; -3)'), WRONG)
        self.assertEqual(check_slot(s, 'x=2'), UNKNOWN)
        single = slot('{{pair: (3; -4)}}')
        self.assertEqual(check_slot(single, '3; -4'), OK)
        self.assertEqual(check_slot(single, '(x=3; y=-4)'), OK)

    def test_pair_equivalent_notation(self):
        s = slot('{{pair: (-5;0);(0;-4)}}')
        for value in (r'\{(-5;0),(0;-4)\}', '(-5,0),(0,-4)',
                      r'\left\{\left(0,-4\right);(-5,0)\right\}',
                      '(-5;0);(0;-4);(-10/2;0)', '((0);(-8/2));((-5);0)'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('(-5;0)', '(-5;0);(0;-4);(0;0)', '(0;-5);(-4;0)',
                      '(y=-5;x=0);(y=0;x=-4)'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        self.assertEqual(check_slot(s, '(y=0;x=-5);(y=-4;x=0)'), OK)

    def test_pair_unordered_side_lengths(self):
        s = slot('{{pair: (8;12);(5;15) | unordered}}')
        for value in ('(12;8);(15;5)', '(5;15);(8;12)',
                      r'\{(15,5);(12,8)\}', '(16/2;12);(30/2;5)',
                      '(12;8);(8;12);(5;15)'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('(8;15);(5;12)', '(8;12)', '(8;12);(5;15);(0;0)',
                      '(8;8;12);(5;15;15)'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        self.assertEqual(s.reference, '(8;12);(5;15)')
        self.assertNotIn('unordered', reference_text(parse_mask(
            '{{pair: (8;12);(5;15) | unordered}}')))

    def test_pair_unordered_preserves_repeated_lengths(self):
        s = slot('{{pair: (5;5);(8;12) | unordered}}')
        self.assertEqual(check_slot(s, '(12;8);(5;5)'), OK)
        self.assertEqual(check_slot(s, '(12;8);(5;8)'), WRONG)
        self.assertEqual(check_slot(s, '(5);(8;12)'), UNKNOWN)
        ordered = slot('{{pair: (8;12);(5;15)}}')
        self.assertEqual(check_slot(ordered, '(12;8);(15;5)'), WRONG)

    def test_pair_unordered_requires_explicit_valid_option(self):
        for text in ('{{pair: (8;12) | random}}',
                     '{{pair: (8;12) | unordered | unordered}}',
                     '{{pair: | unordered}}',
                     '{{pair: (8;12)' + ' ' * 2000 + '| unordered}}'):
            self.assertFalse(parse_mask(text).is_valid, text[:80])

    def test_pair_unordered_close_irrationals_and_large_fractions(self):
        s = slot(r'{{pair: (\sqrt{2};\sqrt{2}+2/10^9) | unordered}}')
        for value in (r'(\sqrt{2}+1/10^9;\sqrt{2})',
                      r'(\sqrt{2};\sqrt{2}+1/10^9)'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        for value in (r'(\sqrt{2}+2/10^9;\sqrt{2})',
                      r'(\sqrt{2};\sqrt{2}+2/10^9)'):
            self.assertEqual(check_slot(s, value), OK, value)
        large = slot(r'{{pair: (10^{200};1) | unordered}}')
        self.assertEqual(check_slot(large, r'(1;10^{200})'), OK)
        self.assertEqual(check_slot(large, r'(1;10^{200}+1)'), WRONG)

    def test_pair_decimal_comma_and_fraction(self):
        s = slot('{{pair: (2,5;-3)}}')
        for value in ('(2,5;-3)', '(2.5,-3)', '(2{,}5,-3)',
                      r'(\frac{5}{2},-3)', '((5/2);-3)', '2,5;-3', '(5/2);(-3)'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('(2,5,-3)', '2.5,-3', '(0,9,0)'):
            self.assertEqual(check_slot(s, value), UNKNOWN, value)
        self.assertEqual(check_slot(slot('{{pair: (2;5)}}'), '(2,5)'), OK)
        self.assertEqual(check_slot(slot('{{pair: (0;0,5)}}'), '(0;0,5)'), OK)
        exact = slot('{{pair: (1;2)}}')
        self.assertEqual(check_slot(exact, '(1.0000000000000000001;2)'), WRONG)

    def test_pair_cartesian_product(self):
        s = slot('{{pair: (1;-1);(1;2);(5;-1);(5;2)}}')
        for value in (r'\{1;5\}\times\{-1;2\}', '{5,1}×{2,-1}',
                      r'\{1;1;5\}\times\{2;-1\}'):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, '{1;5}×{-1}'), WRONG)
        self.assertEqual(check_slot(s, '{-1;2}×{1;5}'), WRONG)
        self.assertEqual(check_slot(s, '{1;5}*{-1;2}'), UNKNOWN)
        single = slot('{{pair: (1;2)}}')
        for value in (r'\{\frac{\{1\}}{1}\}\times\{2\}',
                      r'\{\{1\}\}\times\{2\}'):
            self.assertEqual(check_slot(single, value), UNKNOWN, value)
        axes = slot('{{pair: (-5;0);(0;-4)}}')
        self.assertEqual(check_slot(axes, '{-5;0}×{0;-4}'), WRONG)

    def test_pair_structure_and_named_coordinates(self):
        for value in ('(1;2)+(3;4)', '2*(3;4)', r'\frac{(1;2)}{3}',
                      '(1;2)text', '(1;2]', '(1;2);', '[(1;2)]', '{1;2}',
                      r'\left\{1;2\right\}', r'(\{1\};2)',
                      r'(\frac{\{1\}}{1};2)', '{(1);2}',
                      '(x=1;y=2;y=3)', '(a=1;b=2)', '(x=1;2)', '(x=1;y=2=3)'):
            self.assertIsNone(sets.parse_pairs(value), value)
        self.assertEqual(sets.parse_pairs('(1;2;3)'), [(1, 2, 3)])
        self.assertEqual(sets.parse_pairs('(z=3;x=1;y=2)'), [(1, 2, 3)])
        self.assertIsNone(sets.parse_pairs('(1,2)', coordinate_comma=False))

    def test_pair_limits_before_numeric_evaluation(self):
        for value in ('(' + '1' * 5000 + ';2)', '(1;2)\x00',
                      ';'.join(['(1;2)'] * 65),
                      '(' + ';'.join(['1'] * 65) + ')',
                      '(' * 17 + '1;2' + ')' * 17,
                      '(' + '1' * 301 + ';2)',
                      '{' + ';'.join(map(str, range(9))) + '}×{' +
                      ';'.join(map(str, range(8))) + '}'):
            self.assertIsNone(sets.parse_pairs(value), value[:80])
        self.assertEqual(len(sets.parse_pairs(';'.join(['(1;2)'] * 64))), 64)

    def test_decimal_comma_inside_braces_with_semicolons(self):
        # «;» уже разделяет элементы — запятая в \{-2,5; 1\} десятичная
        s = slot(r'{{set: \{-2,5; 1\}}}')
        for value in ('-2,5; 1', r'\{-2,5; 1\}', '{1; -2.5}'):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, '-2; 5; 1'), WRONG)
        # Без «;» запятая по-прежнему разделяет элементы явного множества
        self.assertEqual(check_slot(slot('{{set: 0; 1}}'), '{0,1}'), OK)

    def test_interval_bound_allows_space_after_sign(self):
        s = slot(r'{{range: (-\infty; 3]}}')
        for value in (r'(- \infty; 3]', '(- ∞; 3]', r'(-\infty;3]'):
            self.assertEqual(check_slot(s, value), OK, value)

    def test_set(self):
        s = slot('{{set: -3; 3}}')
        for value in ('3; -3', r'\{-3;3\}', r'x=\pm3', r'\pm 3', '-3, 3'):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, '3'), WRONG)
        self.assertEqual(check_slot(s, '∅'), WRONG)
        zero = slot('{{set: 0}}')
        self.assertEqual(check_slot(zero, r'\pm0'), OK)
        self.assertEqual(check_slot(zero, '0; 0'), OK)
        self.assertEqual(check_slot(zero, r'\pm 1'), WRONG)
        empty = slot('{{set: }}')
        self.assertEqual(empty.reference, '∅')
        for value in ('∅', 'нет корней', 'нет решений'):
            self.assertEqual(check_slot(empty, value), OK, value)
        self.assertEqual(check_slot(empty, '0'), WRONG)

    def test_range(self):
        s = slot(r'{{range: (-\infty;-5)\cup(5;+\infty)}}')
        for value in ('x>5, x<-5', 'x<-5 или x>5', r'(-\infty;-5)∪(5;\infty)',
                      r'x \in (-\infty; -5) \cup (5; +\infty)', 'x<-5; x>5'):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, 'x>5'), WRONG)
        self.assertEqual(check_slot(s, r'x\ge5, x<-5'), WRONG)
        self.assertEqual(check_slot(s, 'много'), UNKNOWN)
        s = slot('{{range: [1; 4)}}')
        self.assertEqual(check_slot(s, r'1\le x<4'), OK)
        self.assertEqual(
            check_slot(slot(r'{{range: [1.5; 4]}}'), r'[1{,}5; 4]'), OK,
            'виджет прямой пишет десятичную запятую как 1{,}5')
        self.assertEqual(check_slot(s, '1<x<4'), WRONG)
        self.assertEqual(check_slot(s, r'x\ge1, x<4'), WRONG,
                         'два неравенства через запятую — объединение (вся прямая)')
        self.assertEqual(check_slot(s, 'x>=1 и x<4'), OK)
        self.assertEqual(check_slot(slot('{{range: R}}'), 'x>1 и x<4'), WRONG)
        self.assertIsNone(sets.parse_pairs('2*(3;4)'))
        self.assertEqual(sets.parse_pairs('(3;4)'), [(3, 4)])
        s = slot('{{range: x>5}}')
        self.assertEqual(check_slot(s, r'(5; +\infty)'), OK)
        self.assertEqual(check_slot(s, '5<x'), OK)
        self.assertEqual(sets.parse_range('x<0 или x>=0'),
                         sets.parse_range('R'))
        self.assertEqual(sets.parse_range('нет решений'), frozenset())
        self.assertEqual(sets.parse_range('x>1 и x<0'), frozenset())
        self.assertEqual(check_slot(slot('{{range: нет решений}}'), 'x>1 и x<0'), OK)
        self.assertEqual(check_slot(slot('{{range: нет решений}}'), 'много'), UNKNOWN)
        self.assertEqual(sets.parse_range('вся числовая прямая'),
                         sets.parse_range('R'))
        s = slot(r'{{range: [\sqrt{2}; +\infty)}}')
        self.assertEqual(check_slot(s, r'[\sqrt{2}; +\infty)'), OK)
        self.assertEqual(check_slot(s, r'x \ge \sqrt{2}'), OK)
        s = slot(r'{{range: [\sqrt{2}; 3]}}')
        self.assertEqual(check_slot(s, r'[\sqrt{2}; 3]'), OK)
        self.assertEqual(check_slot(s, r'[\sqrt8/2; 3]'), OK)
        # Границы сравниваются точно, как в set и pair: приближение не равно корню.
        self.assertEqual(check_slot(s, '[1.4142135623730951; 3]'), WRONG)
        self.assertEqual(check_slot(s, '[1.41; 3]'), WRONG)
        self.assertEqual(check_slot(s, r'(\sqrt{2}; 3]'), WRONG)
        s = slot(r'{{range: [\frac{7}{3}; 5]}}')
        self.assertEqual(check_slot(s, r'[7/3; 5]'), OK)
        spec = parse_mask(r'{{number: 1 ~ \infty}}')
        self.assertFalse(spec.is_valid)

    def test_order(self):
        s = slot(r'{{order: \sqrt[6]{5}|\sqrt[5]{4}|2}}')
        self.assertEqual(check_slot(s, '0|1|2'), OK)
        self.assertEqual(check_slot(s, '1|0|2'), WRONG)
        self.assertEqual(check_slot(s, '0|1'), UNKNOWN)
        self.assertEqual(check_slot(s, 'abc'), UNKNOWN)

    def test_equation(self):
        s = slot('{{equation: y=x+5}}')
        # По умолчанию — любая равносильная запись той же прямой.
        for value in ('y=x+5', 'y-x=5', 'x+5=y', 'y-x-5=0', 'y-2=x+3', '2y=2x+10', 'x=y-5'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('y=x+6', 'y=2x', 'y=-x-5'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        self.assertEqual(check_slot(s, 'x+5'), UNKNOWN)
        s = slot('{{equation: x=2}}')
        self.assertEqual(check_slot(s, '2=x'), OK)
        self.assertEqual(check_slot(s, '2x=4'), OK)
        self.assertEqual(check_slot(s, 'x=3'), WRONG)
        # | strict — только приведённый вид.
        s = slot('{{equation: y=x+5 | strict}}')
        self.assertTrue(s.strict_equation)
        self.assertEqual(s.reference, 'y=x+5')
        for value in ('y=x+5', 'y-x=5', 'x+5=y', 'y-x-5=0'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('y-2=x+3', '2y=2x+10', 'y=x+6', 'y=2x'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        s = slot('{{equation: x=2 | strict}}')
        self.assertEqual(check_slot(s, '2x=4'), WRONG)

    def test_simplify(self):
        s = slot(r'{{simplify: \frac{2}{a+3}}}')
        for value in (r'\frac{2}{a+3}', r'\frac{2}{3+a}', '2*(1/(a+3))',
                      r'2\cdot\frac{1}{a+3}'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('4/(2a+6)', r'\frac{4}{2a+6}', r'\frac{1}{a+3}',
                      r'\frac{2a}{a^2+3a}'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        s = slot('{{simplify: -2.5x+1}}')
        for value in ('-2.5x+1', '1-2,50x', '1-5x/2', '(2-5x)/2', r'\frac{2-5x}{2}',
                      r'1-\frac{5}{2}x', r'-\frac{5x}{2}+1'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('2(2-5x)/4', r'\frac{(x-2)(-10x+4)}{4(x-2)}',
                      r'1-\frac{10}{4}x', r'\frac{2(2-5x)}{4}', 'x'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        self.assertEqual(check_slot(s, 'непонятно'), UNKNOWN)

    def test_simplify_numeric_leftovers(self):
        s = slot('{{simplify: 3x}}')
        self.assertEqual(check_slot(s, '3x'), OK)
        self.assertEqual(check_slot(s, 'x+2x'), WRONG)
        self.assertEqual(check_slot(s, r'\frac{6x}{2}'), WRONG)
        self.assertEqual(check_slot(s, r'\sqrt{9}x'), WRONG)
        self.assertEqual(check_slot(s, '(1+2)x'), WRONG)

    def test_factor(self):
        s = slot('{{factor: 2(x-1)(x+1)}}')
        for value in ('2(x-1)(x+1)', '-(x+1)*2*(1-x)', '(-1+x)(x+1)2',
                      r'2\cdot(x-1)\cdot(x+1)', '2(1-x)(-1-x)', '(x+1)(x-1)2'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in ('(2x-2)(x+1)', '2x^2-2', '(x^2-1)*2', '(x-1)(x+1)',
                      '2(x-1)(x+2)'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        s = slot('{{factor: (x-1)^2(x+1)}}')
        for value in ('(x-1)^2(x+1)', '(x+1)(x-1)^{2}', '(x-1)(x-1)(x+1)'):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, '(x^2-2x+1)(x+1)'), WRONG)
        s = slot('{{factor: x(x+2)}}')
        self.assertEqual(check_slot(s, '(x+2)x'), OK)
        self.assertEqual(check_slot(s, 'x^2+2x'), WRONG)
        s = slot('{{factor: x^2+1}}')
        self.assertEqual(check_slot(s, 'x^2+1'), OK,
                         'неприводимый эталон принимается как есть')
        s = slot('{{factor: x^2}}')
        self.assertEqual(check_slot(s, 'x^2'), OK,
                         'степень одиночной переменной — уже разложение')
        self.assertEqual(check_slot(s, 'x^{2}'), OK)


    def test_expressions_expand_single_plus_minus(self):
        # Ответ книги «4±i» для корней z²−8z+17=0 — обе ветви сразу.
        s = slot('{{expressions: 4+i; 4-i}}')
        for value in (r'4\pm i', '4±i', '4-i; 4+i'):
            self.assertEqual(check_slot(s, value), OK, value)
        for value in (r'4\pm 2i', r'-4\pm i', '4+i'):
            self.assertEqual(check_slot(s, value), WRONG, value)
        s = slot('{{expressions: 1; -1; 2}}')
        for value in (r'\pm1; 2', r'\pm1, 2', '2; ±1'):
            self.assertEqual(check_slot(s, value), OK, value)
        self.assertEqual(check_slot(s, r'\pm1; 3'), WRONG)
        # В поле одного выражения ± не раскрывается.
        self.assertNotEqual(check_slot(slot('{{expression: 4+i}}'), r'4\pm i'), OK)


class ExpressionHelpersTests(SimpleTestCase):
    def test_prepare_inserts_multiplication(self):
        self.assertEqual(expressions.prepare('(x-1)(x+1)'), r'(x-1)\cdot (x+1)')
        self.assertEqual(expressions.prepare('x^2(x+1)'), r'x^2\cdot (x+1)')
        self.assertEqual(expressions.prepare('2x(x+1)'), r'2x\cdot (x+1)')
        self.assertEqual(expressions.prepare(r'\sin(x)'), r'\sin(x)')
        self.assertEqual(expressions.prepare(r'2\sqrt{2}x'), r'2\cdot \sqrt{2}\cdot x')
        self.assertEqual(expressions.prepare(r'\log_{2}x'), r'\log_{2}x')
        self.assertEqual(expressions.prepare(r'\sin^{2}x'), r'\sin^{2}x')
        self.assertEqual(expressions.prepare(r'\log_{2}(x)'), r'\log_{2}(x)')
        self.assertEqual(check_answer(r'2\sqrt{2}x', r'\sqrt{8}x'), OK)
        self.assertEqual(check_answer(r'\log_{2}x', r'\frac{\ln x}{\ln 2}'), OK)
        self.assertEqual(check_answer(r'\sin^{2}x', r'1-\cos^{2}x'), OK)

    def test_ambiguous_latex_is_still_an_expression(self):
        self.assertEqual(check_answer('2x/4', 'x/2'), OK)
        self.assertEqual(check_answer('2x(x+1)', '2x^2+2x'), OK)

    def test_numeric_value(self):
        self.assertEqual(sets.numeric_value('2,50'), 2.5)
        self.assertEqual(sets.numeric_value('10/4'), 2.5)
        self.assertEqual(sets.numeric_value(r'\frac{5}{2}'), 2.5)
        self.assertEqual(sets.numeric_value('x=3'), 3)
        self.assertIsNone(sets.numeric_value('x'))
        self.assertIsNone(sets.numeric_value('139°'))
        self.assertAlmostEqual(sets.numeric_value(r'\sqrt{2}'), 2 ** 0.5)
        self.assertIsNone(sets.numeric_value(r'\infty'))
        self.assertIsNone(sets.numeric_value('+\\infty'))
        huge = Fraction(10 ** 999, 1)
        self.assertTrue(sets.numbers_equal(huge, huge))
        self.assertFalse(sets.numbers_equal(huge, huge + 1))
        self.assertTrue(sets.numbers_equal(huge, huge, tolerance=1))
        self.assertFalse(sets.numbers_equal(huge, huge + 2, tolerance=1))
        self.assertEqual(check_slot(slot(r'{{number: 10^{999}}}'), r'10^{999}'), OK)
        self.assertEqual(check_slot(slot(r'{{number: 10^{999}}}'), r'10^{998}'), WRONG)


class MaskModelTests(TestCase):
    """answer_json/check_json у ответа: сверка по маске и показ учителю."""

    def setUp(self):
        from problems.models import Task, TaskSubitem
        from .tests import make_assignment, make_student, make_teacher
        self.teacher = make_teacher()
        self.student = make_student(self.teacher)
        self.assignment = make_assignment(self.teacher, self.student)
        self.task = self.assignment.worksheet.ordered_items()[0].task
        self.task.answer_mask = ('Меньшая сторона {{number: 10}} см, '
                                 'больше {{choice: мальчиков|*девочек}}')
        self.task.save()
        self.sub = TaskSubitem.objects.create(
            task=self.task, order=10, text_latex='а',
            answer_mask='{{set: -2; 1}}')
        self.Task = Task

    def test_run_check_by_mask_and_display(self):
        from .models import Submission
        s = Submission(assignment=self.assignment, task=self.task,
                       answer_json={'s1': '20/2', 's2': 'мальчиков'})
        changed = s.run_check(spec=self.task.mask_spec)
        self.assertTrue(changed)
        self.assertEqual(s.auto_check, WRONG)
        self.assertEqual(s.check_json, {'s1': OK, 's2': WRONG})
        self.assertEqual(s.slot_check('s2'), WRONG)
        self.assertEqual(s.slot_value('s1'), '20/2')
        self.assertEqual(s.display_answer,
                         'Меньшая сторона [20/2] см, больше [мальчиков]')
        # Повтор без изменений — не «changed»
        self.assertFalse(s.run_check(spec=self.task.mask_spec))

    def test_run_check_without_spec_preserves_historical_result(self):
        from .models import Submission
        s = Submission(assignment=self.assignment, task=self.task,
                       answer_text='0; 2')
        s.auto_check = OK
        s.run_check(reference=self.task.answer_latex)
        self.assertEqual(s.auto_check, OK)
        self.assertEqual(s.check_json, {})
        self.assertEqual(s.display_answer, '0; 2')

    def test_part_uses_subitem_mask(self):
        from .models import Submission, SubmissionPart
        s = Submission.objects.create(assignment=self.assignment, task=self.task)
        part = SubmissionPart(submission=s, subitem=self.sub,
                              answer_json={'s1': '1; -2'})
        self.assertIs(part.mask_owner, self.sub)
        part.run_check(spec=part.mask_spec)
        self.assertEqual(part.auto_check, OK)
        self.assertEqual(part.display_answer, '[1; -2]')
        # Пустой JSON — старое представление
        part.answer_json = {}
        self.assertEqual(part.display_answer, '')


class WordSlotTests(SimpleTestCase):
    """Поле {{word: …}}: буква или слово."""

    def verdict(self, mask, value):
        return check_mask(parse_mask(mask), {'s1': value})[0]

    def test_spelling_that_does_not_matter(self):
        for value in ('Пифагор', 'пифагор', ' ПИФАГОР ', 'теорема  Пифагора.'):
            with self.subTest(value):
                self.assertEqual(self.verdict('{{word: Пифагор|теорема Пифагора}}', value), 'ok')
        self.assertEqual(self.verdict('{{word: ёлка}}', 'Елка'), 'ok')
        self.assertEqual(self.verdict('{{word: А}}', 'a'), 'ok')
        self.assertEqual(self.verdict('{{word: кое–что}}', 'кое-что'), 'ok')

    def test_wrong(self):
        for value in ('Пифагора', 'Евклид', 'sin x', '12'):
            with self.subTest(value):
                self.assertEqual(self.verdict('{{word: Пифагор}}', value), 'wrong')

    def test_author_error(self):
        for mask in ('{{word: }}', '{{word: |}}', '{{word: .}}'):
            with self.subTest(mask):
                self.assertFalse(parse_mask(mask).is_valid)
