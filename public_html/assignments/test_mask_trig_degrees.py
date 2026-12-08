"""Градусы в аргументе функции в эталоне числа.

Ревизия Зива 06.12.2026 (26627, 26631, 26680): маска {{number: \\cot 40}}°
считала 40 радианами и отвергала верные «ctg 40°» и «tg 50°». Знак градуса
после поля с функцией числа относится к её аргументу: значение ctg 40° — не
угол. Эталон с «°» внутри ({{number: \\cot 40°}}) тоже разбирается.
"""
from django.test import SimpleTestCase

from .checks import formulas
from .checks.mask import check_slot, parse_mask


class TrigDegreeReferenceTests(SimpleTestCase):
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
        return spec.slots[0]

    def test_degree_unit_after_trig_number_field(self):
        slot = self.assertVerdicts(
            r'{{number: \cot 40}}°',
            ok=['ctg 40°', r'\cot 40°', r'\operatorname{ctg}40^{\circ}', 'tg 50°',
                'tg 50', 'ctg 40'],
            wrong=['ctg 50°', 'tg 40°'])
        # Показ эталона учителю не меняется.
        self.assertEqual(slot.reference, r'\cot 40')
        self.assertVerdicts(r'{{number: \cot 25}}$^{\circ}$',
                            ok=['ctg 25°', 'tg 65'], wrong=['tg 25°'])
        self.assertVerdicts(r'{{number: 2 \tan 20}}°',
                            ok=['2tg20°', r'2\operatorname{tg}20^\circ', '2ctg70°', '2 tg 20'],
                            wrong=['tg 20°', 'tg 40°'])
        self.assertVerdicts(r'{{number: \sin^2 30}}°', ok=['1/4', r'\sin^{2}30°'],
                            wrong=['1/2'])

    def test_degrees_inside_number_reference(self):
        for mask in (r'{{number: \cot 40°}}', r'{{number: \cot 40^\circ}}',
                     r'{{number: \cot 40^{\circ}}}'):
            self.assertVerdicts(mask, ok=['ctg 40°', 'tg 50°'], wrong=['ctg 40', 'ctg 50°'])

    def test_radian_references_keep_their_meaning(self):
        # Без «°» эталон — радианы; π-дроби не трогаются и при «°» после поля.
        self.assertVerdicts(r'{{number: \cot 40}}', ok=['ctg 40'], wrong=['ctg 40°'])
        self.assertVerdicts(r'{{number: \cot \frac{2\pi}{9}}}', ok=['ctg 40°', 'tg 50°'])
        slot = self.assertVerdicts(r'{{number: \cot \frac{2\pi}{9}}}°', ok=['ctg 40°'])
        self.assertFalse(slot.check_reference)
        # Поле угла без функции в эталоне: «sin 30» ученика по-прежнему радианы.
        self.assertVerdicts(r'{{number: 1/2}}°', ok=[r'\sin 30°', '1/2'], wrong=[r'\sin 30'])
