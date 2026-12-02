"""Колонки подпунктов — у элемента листка, а не у задачи (02.12.2026).

У общей задачи колонки всегда 0: импорт .tex и корпуса авторских листков
кладёт число колонок в WorksheetItem.columns_override, форма задачи поля
не показывает и не меняет.
"""
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from problems.models import Task
from problems.rubricator import seed_rubricator
from problems.tests import make_teacher

from .corpus import commit_draft
from .import_tex import create_worksheet, parse_tex
from .latex import task_to_tex
from .test_corpus import _sample_draft
from .tests import SAMPLE_TEX


class ImportColumnsTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()

    def test_tex_import_puts_columns_into_worksheet_item(self):
        worksheet, _ = create_worksheet(parse_tex(SAMPLE_TEX), owner=self.teacher)
        tasks = [i for i in worksheet.ordered_items() if i.task_id]
        self.assertEqual([i.columns_override for i in tasks], [None, 2])
        self.assertEqual({i.task.columns for i in tasks}, {0})
        self.assertIn('\\task{2}{2}{', task_to_tex(tasks[1]))

    def test_reused_task_keeps_zero_and_gets_sheet_columns(self):
        create_worksheet(parse_tex(SAMPLE_TEX), owner=self.teacher)
        again, _ = create_worksheet(
            parse_tex(SAMPLE_TEX.replace('\\task{2}{2}', '\\task{2}{3}')),
            owner=self.teacher)
        item = [i for i in again.ordered_items() if i.task_id][1]
        self.assertEqual(Task.objects.count(), 2)
        self.assertEqual((item.task.columns, item.columns_override), (0, 3))

    def test_old_task_columns_do_not_leak_into_new_sheet(self):
        # Задача из базы до разового обнуления: columns=3. В новом листке
        # колонок нет — элемент получает явный 0, PDF одной колонкой.
        create_worksheet(parse_tex(SAMPLE_TEX), owner=self.teacher)
        Task.objects.filter(subitems__isnull=False).update(columns=3)
        again, _ = create_worksheet(
            parse_tex(SAMPLE_TEX.replace('\\task{2}{2}', '\\task{2}{0}')),
            owner=self.teacher)
        item = [i for i in again.ordered_items() if i.task_id][1]
        self.assertEqual((item.task.columns, item.columns_override), (3, 0))
        self.assertIn('\\task{2}{1}{', task_to_tex(item))


class CorpusColumnsTests(TestCase):
    def setUp(self):
        seed_rubricator()
        self.teacher = make_teacher()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch('worksheet_corpus.paths.OUTPUT_DIR', Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_corpus_commit_puts_columns_into_worksheet_item(self):
        from worksheet_corpus.store import save_draft
        draft = _sample_draft()
        save_draft(draft)
        worksheet, _ = commit_draft(draft, self.teacher)
        items = list(worksheet.items.filter(task__isnull=False).order_by('order'))
        self.assertEqual([i.columns_override for i in items], [None, 2])
        self.assertEqual({i.task.columns for i in items}, {0})


class TaskFormColumnsTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.client.force_login(self.teacher)

    def test_task_form_has_no_columns_field(self):
        response = self.client.get(reverse('task_create'))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('name="columns"', response.content.decode())

    def test_posted_columns_are_ignored(self):
        task = Task.new_for(self.teacher, text_latex='Вычислите:')
        task.subitems.create(order=10, text_latex='$1+1$')
        url = reverse('task_manage', args=[task.pk])
        self.client.post(url, {'block': 'metadata', 'stars': '1', 'columns': '3',
                               'grades_submitted': '1'})
        task.refresh_from_db()
        self.assertEqual((task.stars, task.columns), (1, 0))
