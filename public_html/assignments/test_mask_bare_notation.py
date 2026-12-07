"""Однозначные записи без скобок и обратной косой: x≠±2, sqrt17, √17, lg7.

Ревизия Зива 06.12.2026: такие ответы уходили в «не распознано» или,
хуже, в «неверно» (lg 7 читалось как l·g·7, sqrt17 — как произведение букв).
"""
from django.test import SimpleTestCase

from .checks import formulas
from .checks.mask import check_slot, parse_mask
from .checks.sets import parse_range


class BareNotationTests(SimpleTestCase):
    def setUp(self):
        formulas._checked.cache_clear()
        with formulas._failed_lock:
            formulas._failed_inputs.clear()

    def assertVerdicts(self, mask, ok=(), wrong=(), unknown=()):
        spec = parse_mask(mask, validate_references=True)
        self.assertTrue(spec.is_valid, spec.errors)
        for verdict, values in (('ok', ok), ('wrong', wrong), ('unknown', unknown)):
            for value in values:
                with self.subTest(mask=mask, value=value):
                    self.assertEqual(check_slot(spec.slots[0], value), verdict)

    def test_not_plus_minus_punctures_both_points(self):
        mask = r'$x \in$ {{range: (-\infty;-2)\cup(-2;2)\cup(2;+\infty)}}'
        self.assertVerdicts(mask, ok=['x≠±2', r'x\neq\pm2', r'x \ne \pm 2', 'x!=±2',
                                      r'x\ne 2, x\ne -2'],
                            wrong=['x≠±3', r'x\ne 2', 'x=±2'])
        self.assertEqual(parse_range('x≠±0'), parse_range(r'x\ne 0'))
        # Выколотые точки из промежутка, как у x≠2 через запятую.
        self.assertEqual(parse_range(r'-3<x<3, x\ne\pm2'),
                         parse_range('(-3;-2)∪(-2;2)∪(2;3)'))
        self.assertVerdicts(r'{{range: x\ne -\sqrt{2}; x\ne \sqrt{2}}}',
                            ok=[r'x\ne\pm\sqrt{2}', r'x≠±sqrt(2)'])

    def test_text_root_takes_the_whole_number(self):
        self.assertVerdicts(r'{{number: \sqrt{17}}}',
                            ok=['sqrt17', 'sqrt 17', 'sqrt(17)', '√17', '√(17)', r'√{17}'],
                            wrong=['sqrt16', '√16'])
        self.assertVerdicts(r'{{number: 2\sqrt{17}+1}}', ok=['2sqrt17+1', '2√17+1', '1+2√17'])
        self.assertVerdicts(r'{{number: 1.5}}', ok=['sqrt2.25', '√2,25'])
        self.assertVerdicts(r'{{number: \frac{\sqrt{17}}{2}}}', ok=['sqrt17/2', '√17/2'])
        # Многозначное число с буквой или степенью за ним: √16·x или √(16x)?
        # Решает учитель, а не чтение LaTeX \sqrt 16x = 6x.
        self.assertVerdicts('{{expression: 6x}}', unknown=['√16x', 'sqrt16x'])
        self.assertVerdicts('{{expression: 2a}}', unknown=['√12a'])
        self.assertVerdicts('{{number: 17}}', unknown=['√17^2', 'sqrt17^2'])
        self.assertVerdicts(r'{{expression: \sqrt{2.5}x}}',
                            unknown=['√2.5x', '√2,5x', 'sqrt2.5x'], ok=['√2.5 x'])
        self.assertVerdicts('{{number: 1.5}}', unknown=['√1.5^2'])
        self.assertVerdicts('{{expression: 4x}}', ok=['√16 x', '√{16}x', 'sqrt(16)x'])
        # Однозначная цифра и LaTeX-команда — по-прежнему по правилам LaTeX.
        self.assertVerdicts(r'{{expression: \sqrt{2}x}}', ok=['sqrt2x', '√2x'])
        self.assertVerdicts('{{number: 6}}', ok=[r'\sqrt16'])

    def test_logarithms_without_backslash(self):
        self.assertVerdicts(r'{{number: \lg 7}}',
                            ok=['lg7', 'lg 7', r'\lg7', 'lg(7)', r'\operatorname{lg}7'],
                            wrong=['lg8', 'ln7'])
        self.assertVerdicts(r'{{number: 2\ln 3}}', ok=['2ln3', 'ln9', 'ln 9'], wrong=['ln3'])
        self.assertVerdicts(r'{{number: \log_2 8}}', ok=['log_2 8', 'log_{2}8', '3'],
                            wrong=['log_2 4'])
        # «log2 8», «log 2 8»: основание это или аргумент — не угадываем.
        self.assertVerdicts(r'{{number: 3}}', unknown=['log2 8', 'log 2 8', 'log  2 8'])
        self.assertVerdicts(r'{{number: \log_2 8}}', unknown=['log 2 8'])
        # «lnx» склеено, как «sinx»: не произведение букв, а решение учителя.
        self.assertVerdicts(r'{{expression: \ln x + 1 | positive: x}}',
                            ok=['ln x+1', '1+ln(x)'], unknown=['lnx+1'])
