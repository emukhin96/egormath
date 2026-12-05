"""Крупные дроби в формулах задач (problems/displaystyle.py, техдолг № 2)."""
from django.test import SimpleTestCase, TestCase

from .displaystyle import enlarge_fractions
from .models import Task, TaskSubitem


class EnlargeFractionsTests(SimpleTestCase):
    def check(self, src, expected):
        self.assertEqual(enlarge_fractions(src), expected)

    def test_compound_fraction_gets_displaystyle(self):
        self.check(r'если $\frac{3 a-6 b+4}{6 a-3 b+4}=7$.',
                   r'если $\displaystyle \frac{3 a-6 b+4}{6 a-3 b+4}=7$.')

    def test_factorials(self):
        self.check(r'$\frac{121 !-120 !}{120 !}$',
                   r'$\displaystyle \frac{121 !-120 !}{120 !}$')

    def test_simple_fractions_stay_inline(self):
        for src in (r'$\frac{1}{2}$', r'$x \leq \frac{9}{x}$',
                    r'$\frac{3\pi}{4}$', r'$\frac{0{,}5}{x_1}$'):
            self.check(src, src)

    def test_system_cells_get_dfrac(self):
        self.check(
            r'\(\left\{\begin{array}{l}\frac{4}{3 x-y}=-0{,}5, \\ '
            r'0{,}2 x-y=-2{,}4\end{array}\right.\)',
            r'\(\left\{\begin{array}{l}\dfrac{4}{3 x-y}=-0{,}5, \\ '
            r'0{,}2 x-y=-2{,}4\end{array}\right.\)')

    def test_system_in_display_math(self):
        self.check(r'$$\begin{cases} \frac{y-4}{x+y-10}=3 \end{cases}$$',
                   r'$$\begin{cases} \dfrac{y-4}{x+y-10}=3 \end{cases}$$')

    def test_nested_and_script_fractions_in_system_untouched(self):
        self.check(r'$\begin{cases} y=\frac{\frac{1}{2}}{3}, '
                   r'x=2^{\frac{a}{b}}\end{cases}$',
                   r'$\begin{cases} y=\dfrac{\frac{1}{2}}{3}, '
                   r'x=2^{\frac{a}{b}}\end{cases}$')

    def test_fraction_in_exponent_textstyle(self):
        self.check(r'$2^{\frac{x-1}{2}}$',
                   r'$\displaystyle 2^{\textstyle \frac{x-1}{2}}$')

    def test_already_displaystyle_untouched(self):
        src = r'$y=\displaystyle\frac{2|x|+2}{|x|-1}$'
        self.check(src, src)

    def test_display_math_without_system_untouched(self):
        src = r'$$\frac{a+b}{c}$$ и \[\frac{x-1}{2}\]'
        self.check(src, src)

    def test_idempotent(self):
        src = (r'$\frac{a+1}{b}$, $\begin{cases}\frac{1}{x}=1\end{cases}$, '
               r'$2^{\frac{1}{2}}$')
        once = enlarge_fractions(src)
        self.assertEqual(enlarge_fractions(once), once)

    def test_text_without_math(self):
        self.check('Цена 5$ и 7$', 'Цена 5$ и 7$')
        self.check('', '')


class SaveHookTests(TestCase):
    def test_task_and_subitem_saved_with_large_fractions(self):
        task = Task.objects.create(
            text_latex=r'Решите $\frac{x+1}{x-1}=2$.',
            solution_latex=r'$x=\frac{3+1}{1}$')
        task.refresh_from_db()
        self.assertTrue(task.text_latex.startswith(r'Решите $\displaystyle'))
        self.assertIn(r'$\displaystyle x=', task.solution_latex)
        sub = TaskSubitem.objects.create(
            task=task, text_latex=r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$')
        sub.refresh_from_db()
        self.assertIn(r'\dfrac{1}{x+y}', sub.text_latex)

    def test_update_fields_only_touches_listed(self):
        task = Task.objects.create(text_latex='Задача')
        Task.objects.filter(pk=task.pk).update(
            answer_latex=r'$\frac{a+1}{2}$')
        task.refresh_from_db()
        task.text_latex = r'$\frac{a-1}{2}$'
        task.save(update_fields=['text_latex'])
        task.refresh_from_db()
        self.assertIn(r'\displaystyle', task.text_latex)
        self.assertEqual(task.answer_latex, r'$\frac{a+1}{2}$')
