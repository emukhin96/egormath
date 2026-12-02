"""Пустые ячейки шаблона MathLive в ответе ученика.

Листок 4411 (02.12.2026): ученик вставил из клавиатуры шаблон производной
и не заполнил его; в «задаче у класса» ответ выводился красным кодом
``\\placeholder`` — KaTeX такой команды не знает.
"""

from django.test import SimpleTestCase

from problems.templatetags.task_extras import web_answer


class WebAnswerPlaceholderTests(SimpleTestCase):
    def test_unfilled_template_shows_empty_squares(self):
        html = str(web_answer(
            r'$\dfrac{\mathrm{d}^{\placeholder{}}}{\mathrm{d}x^{\placeholder{}}}'
            r'\placeholder{}\bigm|_{x=\placeholder{}}$'))
        self.assertNotIn('placeholder', html)
        self.assertEqual(html.count(r'\square{}'), 4)

    def test_placeholder_with_id_and_content(self):
        html = str(web_answer(r'$\frac{\placeholder[numerator]{}}{\placeholder{x}}$'))
        self.assertNotIn('placeholder', html)
        self.assertEqual(html.count(r'\square{}'), 2)

    def test_plain_answer_is_untouched(self):
        self.assertIn(r'\frac{\sqrt6}{3}', str(web_answer(r'$\frac{\sqrt6}{3}$')))
