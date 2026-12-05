from django.test import SimpleTestCase, TestCase

from assignments.check_answer import OK, check_answer

from .displaystyle import same_tex, style_key
from .models import Task
from .relations import slant_relations


class SlantRelationsTests(SimpleTestCase):
    def test_short_and_q_forms(self):
        self.assertEqual(slant_relations(r'$0\le a\leq 1$, $x\ge 2$, $y\geq-3$'),
                         r'$0\leqslant a\leqslant 1$, $x\geqslant 2$, '
                         r'$y\geqslant-3$')

    def test_idempotent(self):
        text = r'$a\leqslant b\geqslant c$'
        self.assertEqual(slant_relations(text), text)
        once = slant_relations(r'$a\le b$')
        self.assertEqual(slant_relations(once), once)

    def test_other_commands_untouched(self):
        text = (r'$\left(x\right)\leftarrow \leqq \geqq \lessgtr \gets'
                r' \nleq \ldots$')
        self.assertEqual(slant_relations(text), text)

    def test_line_break_then_text(self):
        self.assertEqual(slant_relations(r'a\\le b, $x\\\le 1$'),
                         r'a\\le b, $x\\\leqslant 1$')

    def test_digits_after_command(self):
        self.assertEqual(slant_relations(r'$x\le3$'), r'$x\leqslant3$')


class SaveHookTests(TestCase):
    def test_all_tex_fields(self):
        task = Task.objects.create(
            text_latex=r'Решите $x\le 2$.', answer_latex=r'$x\geq 1$',
            solution_latex=r'$x \ge 0$')
        task = Task.objects.get(pk=task.pk)
        self.assertEqual(task.text_latex, r'Решите $x\leqslant 2$.')
        self.assertEqual(task.answer_latex, r'$x\geqslant 1$')
        self.assertEqual(task.solution_latex, r'$x \geqslant 0$')


class CompareTests(SimpleTestCase):
    def test_same_tex_and_style_key(self):
        self.assertTrue(same_tex(r'$x\le 1$', r'$x\leqslant 1$'))
        self.assertEqual(style_key(r'$x\geq 1$'), style_key(r'$x\geqslant 1$'))
        self.assertFalse(same_tex(r'$x\le 1$', r'$x\ge 1$'))

    def test_checker_reads_both(self):
        self.assertEqual(check_answer(r'x\le 3', r'x\leqslant 3'), OK)
        self.assertEqual(check_answer(r'x\leqslant 3', r'x\leq 3'), OK)


class LegacyHashTests(TestCase):
    def test_raw_hash_before_slant_known(self):
        from . import content_tags as ct
        for source in (r'Найдите $x\le 1$ и $y\le 2$.',
                       r'Найдите $x\leq 1$ и $\frac{a+b}{c}\geq 0$.'):
            legacy = ct.text_hash(source, raw=True)
            task = Task.objects.create(text_latex=source)
            task = Task.objects.get(pk=task.pk)
            self.assertNotEqual(task.text_latex, source)
            self.assertEqual(ct.stale_tasks({str(task.pk): []},
                                            {str(task.pk): legacy}), set())
