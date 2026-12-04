"""Ввод промежутков с экранной клавиатуры: вкладка «(;]» у слота range
(mask.js) и скобки словами, которые вставляет MathLive (\\lbrack, \\rbrace)."""
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from .checks import sets
from .checks.mask import check_slot, parse_mask, render_fragments


def render(mask):
    spec = parse_mask(mask)
    return render_to_string('assignments/_mask.html', {
        'fragments': render_fragments(spec, 'task1'), 'editable': True})


class IntervalKeyboardMarkupTests(SimpleTestCase):
    def test_range_field_asks_for_interval_keyboard(self):
        html = render(r'$x\in${{range: (-\infty;-5)\cup(5;+\infty)}}')
        self.assertIn('data-keyboard="intervals"', html)

    def test_other_formula_fields_keep_default_keyboard(self):
        for mask in ('{{simplify: 3x}}', '{{number: 4}}', '{{equation: x=2}}',
                     '{{decimal: 2,5}}'):
            self.assertNotIn('data-keyboard', render(mask), mask)

    def test_layout_has_interval_keys_on_one_tab(self):
        """Скобки обоих видов, «;», ∪, ±∞ и ∅ — в одной вкладке, а скобки
        и «;» нажимаются как клавиши, чтобы smart-fence не писал \\rbrack."""
        js = (Path(settings.BASE_DIR) / 'static/js/mask.js').read_text(encoding='utf-8')
        start = js.index('var INTERVAL_LAYOUT')
        layout = js[start:js.index('var keyboardMode', start)]
        for key in ("key: '('", "key: ')'", "key: '['", "key: ']'", "key: ';'",
                    r"'\\cup'", r"'-\\infty'", r"'+\\infty'", r"'\\varnothing'"):
            self.assertIn(key, layout)
        self.assertNotIn('rbrack', layout)
        self.assertIn("field.dataset.keyboard === 'intervals'", js)


class BracketWordsTests(SimpleTestCase):
    def test_lbrack_rbrack_are_brackets(self):
        cases = {
            r'\left(1;3\right\rbrack': [(1, 3, '(', ']')],
            r'\lbrack 1;3\rbrack': [(1, 3, '[', ']')],
            r'\left\lbrack1;3\right)': [(1, 3, '[', ')')],
            r'(-\infty;-5)\cup\lbrack1;4)': [(-sets.INF, -5, '(', ')'), (1, 4, '[', ')')],
        }
        for text, expected in cases.items():
            self.assertEqual(sets.parse_range(text), frozenset(expected), text)

    def test_lbrace_rbrace_are_set_braces(self):
        self.assertEqual(sets.parse_range(r'(-\infty;-1]\cup\lbrace2\rbrace'),
                         frozenset({(-sets.INF, -1, '(', ']'), (2, 2, '[', ']')}))
        self.assertEqual(sets.parse_set(r'\lbrace 1;2\rbrace'), [1, 2])

    def test_command_prefix_is_not_a_bracket(self):
        self.assertIsNone(sets.parse_range(r'(1;3\rbracket'))

    def test_keyboard_answers_are_checked(self):
        """Что даёт клавиатура: ∅, ℝ, десятичная {,}, точка \\{…\\}."""
        slot = parse_mask(r'{{range: (-3;1]}}').slots[0]
        self.assertEqual(check_slot(slot, r'(-3;1\rbrack'), 'ok')
        self.assertEqual(check_slot(slot, r'\left(-3;1\right\rbrack'), 'ok')
        self.assertEqual(check_slot(slot, r'(-3;1)'), 'wrong')
        cases = [
            (r'{{range: [2;7)\cup(7;+\infty)}}', r'\lbrack2;7)\cup(7;+\infty)'),
            (r'{{range: (1,5;+\infty)}}', r'(1{,}5;+\infty)'),
            (r'{{range: (-\infty;-1]\cup\{2\}}}', r'(-\infty;-1]\cup\{2\}'),
            (r'{{range: ∅}}', r'\varnothing'),
            (r'{{range: (-\infty;+\infty)}}', r'\mathbb{R}'),
        ]
        for mask, value in cases:
            slot = parse_mask(mask).slots[0]
            self.assertEqual(check_slot(slot, value), 'ok', (mask, value))
