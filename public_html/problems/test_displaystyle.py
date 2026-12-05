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


class AnswersAfterSaveTests(TestCase):
    """Ответы после сохранения: сверка, черновик маски (ревью PR #393)."""

    def test_answer_without_textstyle_and_checks(self):
        from assignments.check_answer import check_answer
        task = Task.objects.create(
            text_latex='Вычислите.', answer_latex=r'$2^{\frac{x-1}{2}}$')
        task.refresh_from_db()
        self.assertNotIn(r'\textstyle', task.answer_latex)
        self.assertIn(r'\displaystyle', task.answer_latex)
        self.assertTrue(check_answer('2^((x-1)/2)', task.answer_latex))

    def test_check_answer_ignores_textstyle(self):
        from assignments.check_answer import check_answer
        self.assertTrue(check_answer(
            '2^(1/2)', r'$\displaystyle 2^{\textstyle \frac{1}{2}}$'))

    def test_draft_mask_ignores_formula_style(self):
        from assignments.checks.mask import draft_mask
        codes = ['OGE_2026_05']
        self.assertEqual(draft_mask(r'$\displaystyle 0{,}5$', exam_codes=codes),
                         draft_mask(r'$0{,}5$', exam_codes=codes))
        self.assertTrue(draft_mask(r'$\displaystyle 0{,}5$', exam_codes=codes))


class ImportDedupTests(TestCase):
    """Повторный импорт находит задачу, сохранённую с крупными дробями."""

    def test_find_existing_task_after_enlarge(self):
        from worksheets.import_tex import find_existing_task
        from .tests import make_teacher
        teacher = make_teacher('dedup_ds')
        task = Task.objects.create(
            text_latex=r'Решите $\frac{x+1}{x-1}=2$.', created_by=teacher)
        task.subitems.create(
            order=1, text_latex=r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$')
        task.refresh_from_db()
        self.assertIn(r'\displaystyle', task.text_latex)
        self.assertEqual(
            find_existing_task(r'Решите $\frac{x+1}{x-1}=2$.',
                               [r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$'],
                               user=teacher),
            task.pk)


class TextbookRecommitTests(TestCase):
    """Повторный коммит партии задачника после того, как сохранение задачи
    добавило \\displaystyle и \\dfrac (ревью PR #393)."""

    def test_recommit_with_large_fractions(self):
        from .models import TextbookTaskDraft, Topic
        from .test_textbook_import import bundle
        from .tests import make_teacher
        from .textbook_import import commit_batch, create_batch_from_bundle
        teacher = make_teacher('recommit_ds')
        payload = bundle(
            text_latex=r'Решите $\frac{1}{x-5}=2$.',
            author_answer_latex=r'$x=\frac{11}{2}$',
            author_solution_latex=r'$x-5=\frac{1}{2}$, $x=\frac{x+1}{1}$.',
            subitems=[{'text_latex': r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$',
                       'author_answer_latex': r'$\frac{a+1}{2}$'}])
        batch = create_batch_from_bundle(
            payload, user=teacher, title='Партия', source_title='Задачник',
            source_author='Автор')
        batch.drafts.update(topic=Topic.objects.create(name='Дроби'),
                            status=TextbookTaskDraft.STATUS_APPROVED)
        commit_batch(batch, user=teacher)
        task = batch.drafts.get().imported_task
        self.assertIn(r'\displaystyle', task.text_latex)
        self.assertIn(r'\dfrac', task.subitems.get().text_latex)
        # Ключ остался, связь с черновиком сброшена — повторный коммит
        # находит задачу по ключу и сверяет условие с черновиком.
        batch.drafts.update(imported_task=None)
        result = commit_batch(batch, user=teacher)
        self.assertEqual((result['created'], result['reused']), (0, 1))
        self.assertEqual(batch.drafts.get().imported_task_id, task.pk)
        # Новая партия того же источника: предупреждение «уже загружено»
        # без «условие отличается».
        from .textbook_import import ALREADY_IMPORTED_WARNING
        again = create_batch_from_bundle(
            payload, user=teacher, title='Партия 2', source_title='Задачник',
            source_author='Автор')
        self.assertIn(ALREADY_IMPORTED_WARNING, again.drafts.get().warnings)


class ExternalAnswersCompareTests(TestCase):
    """Ответы из внешнего списка/.tex сравниваются без стиля дробей
    (ревью PR #393): иначе ложный «конфликт» и лишние локальные копии."""

    def test_bulk_answers_same_after_enlarge(self):
        from django.urls import reverse
        from .models import Source, TaskSource
        from .tests import make_teacher
        teacher = make_teacher('bulk_ds')
        self.client.force_login(teacher)
        source = Source.objects.create(title='Задачник ДС')
        task = Task.objects.create(text_latex='Задача', created_by=teacher)
        TaskSource.objects.create(task=task, source=source, number='1')
        text = r'1. $\frac{x+1}{2}$'
        url = reverse('bulk_answers')
        self.client.post(url, {'source': source.pk, 'answers': text,
                               'action': 'apply'})
        task.refresh_from_db()
        self.assertIn(r'\displaystyle', task.answer_latex)
        response = self.client.post(url, {'source': source.pk, 'answers': text,
                                          'action': 'preview'})
        self.assertEqual([r['status'] for r in response.context['rows']],
                         ['same'])

    def test_tex_import_same_answer_keeps_shared_task(self):
        from worksheets.import_tex import create_worksheet, parse_tex
        from .tests import make_invited_teacher, make_teacher
        editor = make_teacher('editor_ds')
        guest = make_invited_teacher('guest_ds')
        task = Task.objects.create(
            text_latex='Найдите корень.', answer_latex=r'$\frac{a+1}{2}$',
            created_by=editor, is_shared=True)
        tex = ('\\begin{document}\n\\task{0}{0}{Найдите корень.}\n'
               '\\end{document}')
        worksheet, _ = create_worksheet(
            parse_tex(tex), owner=guest,
            overrides={0: {'answer': r'$\frac{a+1}{2}$'}})
        item = worksheet.items.get(task__isnull=False)
        self.assertEqual(item.task_id, task.pk)
        self.assertFalse(Task.objects.filter(variant_of=task).exists())


class TextFingerprintTests(TestCase):
    """Сопоставление черновика корпуса и отпечаток разметки CONTENT
    не видят стиль дробей (ревью PR #393)."""

    def test_corpus_pairs_by_text_after_enlarge(self):
        from worksheets.corpus import _pair_draft_tasks
        from worksheets.models import Worksheet, WorksheetItem
        from .tests import make_teacher
        teacher = make_teacher('corpus_ds')
        sheet = Worksheet.objects.create(title='Листок', owner=teacher)
        heavy = Task.objects.create(text_latex=r'Решите $\frac{1}{x-5}=2$.')
        other = Task.objects.create(text_latex='Другая задача.')
        WorksheetItem.objects.create(worksheet=sheet, task=heavy, order=10)
        WorksheetItem.objects.create(worksheet=sheet, task=other, order=20)
        draft = {'elements': [
            {'kind': 'task', 'text': r'Решите $\frac{1}{x-5}=2$.'}]}
        pairs = _pair_draft_tasks(draft, sheet)
        self.assertEqual([item.task_id for _, item in pairs], [heavy.pk])

    def test_stale_tasks_ignore_style_and_accept_legacy_hash(self):
        from . import content_tags as ct
        source = r'Решите $\frac{1}{x-5}=2$.'
        before = ct.text_hash(source)
        legacy = ct.text_hash(source, raw=True)
        task = Task.objects.create(text_latex=source)
        task.refresh_from_db()
        self.assertNotEqual(task.text_latex, source)
        self.assertEqual(ct.stale_tasks({str(task.pk): []},
                                        {str(task.pk): before}), set())
        plain = Task.objects.create(text_latex='Текст без формул.')
        self.assertEqual(
            ct.stale_tasks({str(plain.pk): []},
                           {str(plain.pk): ct.task_text_hash(plain, raw=True)}),
            set())
        self.assertNotEqual(legacy, ct.text_hash('Другой текст', raw=True))
        self.assertEqual(ct.stale_tasks({str(task.pk): []},
                                        {str(task.pk): ct.text_hash('x')}),
                         {task.pk})


class SameTexTests(SimpleTestCase):
    """same_tex: стиль дробей и пробелы в строке — не правка, абзацы — правка."""

    def test_style_and_spaces_ignored(self):
        from .displaystyle import enlarge_fractions, same_tex
        src = r'Решите $ \frac{1}{x-5}=2$.  Ответ:  $x$.'
        self.assertTrue(same_tex(src, enlarge_fractions(src)))
        self.assertTrue(same_tex(r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$',
                                 r'$\begin{cases}\dfrac{1}{x+y}=1\end{cases}$'))

    def test_paragraph_break_is_a_change(self):
        from .displaystyle import same_tex, style_key
        one = 'Первый шаг. Второй шаг.'
        two = 'Первый шаг.\n\nВторой шаг.'
        self.assertFalse(same_tex(two, one))
        self.assertEqual(style_key(one), style_key(two))


class LegacyHashTests(TestCase):
    def test_legacy_raw_hash_of_text_before_enlarge(self):
        from . import content_tags as ct
        source = r'Решите $\frac{1}{x-5}=2$ и $2^{\frac{x-1}{2}}=4$.'
        legacy = ct.text_hash(source, raw=True)
        task = Task.objects.create(text_latex=source)
        task.subitems.create(
            order=1, text_latex=r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$')
        sub_src = r'$\begin{cases}\frac{1}{x+y}=1\end{cases}$'
        legacy_full = ct.text_hash(source, [sub_src], raw=True)
        task = Task.objects.get(pk=task.pk)
        self.assertNotEqual(ct.task_text_hash(task, raw=True), legacy_full)
        self.assertEqual(ct.stale_tasks({str(task.pk): []},
                                        {str(task.pk): legacy_full}), set())
        self.assertNotEqual(legacy, legacy_full)


class LeadingSpaceTests(TestCase):
    """Ведущий пробел формулы сохраняется: старый отпечаток разметки
    совпадает после пересохранения (ревью PR #393)."""

    def test_leading_space_kept(self):
        self.assertEqual(enlarge_fractions(r'\( \frac{a+b}{c} \)'),
                         r'\( \displaystyle \frac{a+b}{c} \)')

    def test_legacy_hash_with_leading_space(self):
        from . import content_tags as ct
        source = r'Найдите \( \frac{a+b}{c} \).'
        legacy = ct.text_hash(source, raw=True)
        task = Task.objects.create(text_latex=source)
        task = Task.objects.get(pk=task.pk)
        self.assertNotEqual(task.text_latex, source)
        self.assertEqual(ct.stale_tasks({str(task.pk): []},
                                        {str(task.pk): legacy}), set())


class EscapedDelimiterTests(TestCase):
    """Разделитель формулы — только после чётного числа обратных слешей
    (ревью PR #393): «\\\\$» и «\\\\(» — перенос строки и символ."""

    def test_line_break_before_dollar(self):
        self.assertEqual(
            enlarge_fractions(r'a\\$\frac{x+1}{2}$ b'),
            r'a\\$\displaystyle \frac{x+1}{2}$ b')

    def test_line_break_then_paren(self):
        text = r'x\\(1) текст \(\frac{a+b}{c}\)'
        self.assertEqual(enlarge_fractions(text),
                         r'x\\(1) текст \(\displaystyle \frac{a+b}{c}\)')

    def test_line_break_then_paren_delimiter(self):
        self.assertEqual(enlarge_fractions(r'x\\\(\frac{a+b}{c}\)'),
                         r'x\\\(\displaystyle \frac{a+b}{c}\)')

    def test_escaped_dollar_not_delimiter(self):
        text = r'цена \$5, \frac{a+b}{c} и \$7'
        self.assertEqual(enlarge_fractions(text), text)

    def test_escaped_dollar_inside_formula(self):
        self.assertEqual(enlarge_fractions(r'$\frac{a+b}{c}=\$1$'),
                         r'$\displaystyle \frac{a+b}{c}=\$1$')
