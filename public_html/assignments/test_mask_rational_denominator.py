"""simplify | rational: корень в знаменателе — это условие, а не ответ.

Зив 27107 («освободитесь от иррациональности в знаменателе 5/(4√5)»),
26401 («1/(∛2+1)»): simplify считает 1/√2 простейшим видом (так и задумано,
см. test_simplify_rules), поэтому принимал само условие. Опция ``rational``
требует знаменатель без корней; черновик маски ставит её сам по словам
«иррациональности в знаменателе».
"""
from django.test import SimpleTestCase

from .checks import expressions, formulas
from .checks.mask import check_slot, draft_mask, parse_mask


class RationalDenominatorTests(SimpleTestCase):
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

    def test_condition_is_rejected(self):
        slot = self.assertVerdicts(
            r'{{simplify: \frac{\sqrt{5}}{4} | rational}}',
            ok=[r'\frac{\sqrt{5}}{4}', r'\frac{\sqrt5}{4}', r'0.25\sqrt5'],
            wrong=[r'\frac{5}{4\sqrt{5}}', r'5/(4sqrt5)', r'\frac{5}{4}\cdot 5^{-1/2}',
                   r'\frac{\sqrt{20}}{8}', r'\frac{\sqrt5}{5}'])
        self.assertEqual(slot.reference, r'\frac{\sqrt{5}}{4}')
        self.assertVerdicts(
            r'{{simplify: \frac{\sqrt[3]{4}-\sqrt[3]{2}+1}{3} | rational}}',
            ok=[r'\frac{\sqrt[3]{4}-\sqrt[3]{2}+1}{3}'],
            wrong=[r'\frac{1}{\sqrt[3]{2}+1}', r'1/(\sqrt[3]{2}+1)', r'(\sqrt[3]{2}+1)^{-1}'])

    def test_without_option_root_in_denominator_stays_simplest(self):
        self.assertVerdicts(r'{{simplify: \frac{\sqrt{5}}{4}}}', ok=[r'\frac{5}{4\sqrt{5}}'])

    def test_root_in_denominator_detection(self):
        for text, expected in ((r'\frac{1}{\sqrt2}', True), (r'2^{-1/2}', True),
                               (r'\frac{x}{\sqrt{x}+1}', True), (r'\frac{\sqrt2}{2}', False),
                               (r'2^{1/2}', False), (r'\frac{1}{x^{2}}', False),
                               (r'x^{-2}', False), (r'\sqrt{\frac{1}{2}}', False)):
            with self.subTest(text=text):
                self.assertIs(expressions.root_in_denominator(text), expected)

    def test_draft_adds_option_by_condition(self):
        self.assertEqual(
            draft_mask(r'$\frac{\sqrt{5}}{4}$',
                       r'Освободитесь от иррациональности в знаменателе: \(\frac{5}{4\sqrt5}\)'),
            r'{{simplify: \frac{\sqrt{5}}{4} | rational}}')
        self.assertEqual(draft_mask(r'$2\sqrt{2}$', r'Вынесите множитель из-под знака корня: \(\sqrt8\)'),
                         r'{{simplify: 2\sqrt{2}}}')
