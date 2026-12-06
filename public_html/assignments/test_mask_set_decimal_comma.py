"""Десятичная запятая в фигурных скобках: {-8,5}.

Зив 26181: ответ {−8,5} ∪ (−3; 1]. Без «;» запятая внутри {…} разделяет
элементы ({0,1} — два числа), поэтому {-8,5} читалось как {−8; 5}. Различить
чтения по записи нельзя, поэтому проверяются оба: если неверно первое, а
второе (десятичная дробь) совпадает с ответом — засчитывается: неверный
ответ, при другом чтении совпавший цифрами с верным, почти невероятен.
"""
from django.test import SimpleTestCase

from .checks import formulas
from .checks.mask import check_slot, parse_mask


class SetDecimalCommaTests(SimpleTestCase):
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

    def test_range_with_isolated_decimal_point(self):
        self.assertVerdicts(
            r'$x \in${{range: \{-8{,}5\} \cup(-3 ; 1]}}',
            ok=['{-8,5}∪(-3;1]', r'\{-8,5\}\cup(-3;1]', '{-8.5}∪(-3;1]',
                r'\{-8{,}5\}\cup(-3;1]'],
            wrong=['{-8;5}∪(-3;1]', '(-3;1]', '{-8,4}∪(-3;1]'])

    def test_single_decimal_in_set(self):
        self.assertVerdicts('{{set: -8,5}}', ok=['{-8,5}', '-8,5', r'\{-8,5\}'],
                            wrong=['{-8;5}', '{-8,4}'])
        self.assertVerdicts('{{set: 2,5; 1}}', ok=['{2,5, 1}', '{1; 2,5}'],
                            wrong=['{2,5}'])

    def test_comma_still_separates_elements(self):
        self.assertVerdicts('{{set: -8; 5}}', ok=['{-8,5}', '{5,-8}', '-8; 5'],
                            wrong=['{-8,4}'])
        self.assertVerdicts('{{set: 0; 1}}', ok=['{0,1}'], wrong=['{0,2}'])
