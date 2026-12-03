"""Статус ответа у учителя после пересверки того же ответа.

Листок 4411 (03.12.2026): после исправления сверки сохранённый вердикт
ответа стал «верно», а таблица прогресса и окна учителя показывали «не
удалось проверить» — статус брался из снимка последнего нажатия «Проверить».
То же после правки маски: вердикт ответа пересверяется, снимок — нет.
"""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from problems.models import Task
from problems.tests import make_student
from problems.tests import make_teacher
from worksheets.models import Worksheet
from worksheets.models import WorksheetItem

from .models import Assignment
from .models import Submission
from .models import SubmissionPart
from .point_progress import point_progress


class ProgressRecheckTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.student = make_student(self.teacher)
        self.task = Task.objects.create(text_latex='Сколько будет дважды два?',
                                        answer_mask='{{number: 5}}', created_by=self.teacher)
        self.ws = Worksheet.objects.create(owner=self.teacher, title='Пересверка')
        self.item = WorksheetItem.objects.create(worksheet=self.ws, task=self.task)
        self.assignment = Assignment.objects.create(worksheet=self.ws, student=self.student,
                                                    assigned_by=self.teacher)
        self.client.force_login(self.student)

    def answer(self, value, check=True, task=None):
        task = task or self.task
        url = (reverse('check_task', args=[self.assignment.pk, task.pk]) if check
               else reverse('save_answers', args=[self.assignment.pk]))
        return self.client.post(url, {f'task{task.pk}_s1': value})

    def fix_mask(self, owner=None, mask='{{number: 4}}'):
        owner = owner or self.task
        owner.answer_mask = mask
        owner.save()
        # Сверка устаревает по времени правки задачи (check_is_stale).
        self.task.save()

    def progress(self):
        return point_progress(self.assignment.submissions.get(task=self.task), self.task,
                              task=self.task)

    def test_status_follows_recheck_of_the_same_answer(self):
        self.answer('4')
        point = self.progress()
        self.assertEqual((point['status'], point['rechecked']), ('wrong', False))
        self.fix_mask()
        # Маску поправили, ответ ещё не пересверен: статус прежний.
        self.assertEqual(self.progress()['status'], 'wrong')
        # Автосохранение ученика пересверяет прежний ответ с новой маской.
        self.answer('4', check=False)
        point = self.progress()
        self.assertEqual((point['status'], point['label'], point['rechecked']),
                         ('ok', 'Верно', True))
        # История нажатий «Проверить» не переписывается.
        self.assertEqual(point['attempt_count'], 1)
        self.assertEqual([attempt.result for attempt in point['history']], ['wrong'])
        self.assertFalse(point['current_changed'])

    def test_recheck_can_turn_ok_into_wrong(self):
        self.answer('5')
        self.assertEqual(self.progress()['status'], 'ok')
        self.fix_mask()
        self.answer('5', check=False)
        self.assertEqual(self.progress()['status'], 'wrong')

    def test_stale_recheck_is_not_a_status(self):
        # Маску правили дважды, после второй правки ответ не пересверен:
        # вердикт первой пересверки уже не годится — статус по попытке.
        self.answer('4')
        self.fix_mask()
        self.answer('4', check=False)
        self.assertEqual(self.progress()['status'], 'ok')
        self.fix_mask(mask='{{number: 6}}')
        point = self.progress()
        self.assertEqual((point['status'], point['rechecked']), ('wrong', False))
        self.client.force_login(self.teacher)
        table = self.client.get(reverse('worksheet_progress', args=[self.ws.pk]))
        self.assertEqual(table.context['people'][0]['cells'][0]['status'], 'wrong')

    def test_changed_answer_keeps_the_checked_verdict(self):
        # Вердикт нового, ещё не проверенного ввода учителю статусом не
        # показываем: статус — по последней проверке, ввод помечен изменённым.
        self.answer('5')
        self.answer('7', check=False)
        self.assertEqual(self.assignment.submissions.get().auto_check, 'wrong')
        point = self.progress()
        self.assertEqual((point['status'], point['rechecked'], point['current_changed']),
                         ('ok', False, True))

    def test_subitem_status_follows_recheck(self):
        task = Task.objects.create(text_latex='Общее условие', created_by=self.teacher)
        part = task.subitems.create(order=1, text_latex='Первый пункт', answer_mask='{{number: 5}}')
        WorksheetItem.objects.create(worksheet=self.ws, task=task)
        field = {f'task{task.pk}_sub{part.pk}_s1': '4'}
        self.client.post(reverse('check_task', args=[self.assignment.pk, task.pk]), field)
        submission = self.assignment.submissions.get(task=task)
        self.assertEqual(point_progress(submission, part, is_part=True)['status'], 'wrong')
        part.answer_mask = '{{number: 4}}'
        part.save()
        task.save()
        self.client.post(reverse('save_answers', args=[self.assignment.pk]), field)
        submission = self.assignment.submissions.get(task=task)
        point = point_progress(submission, part, is_part=True)
        self.assertEqual((point['status'], point['rechecked'], point['attempt_count']),
                         ('ok', True, 1))

    def test_teacher_table_and_window_show_rechecked_verdict(self):
        self.answer('4')
        self.fix_mask()
        self.answer('4', check=False)
        self.client.force_login(self.teacher)
        table = self.client.get(reverse('worksheet_progress', args=[self.ws.pk]))
        self.assertEqual(table.context['people'][0]['result'], {'done': 1, 'total': 1})
        window = self.client.get(reverse('task_attempts', args=[self.assignment.pk, self.task.pk]),
                                 {'item': self.item.pk})
        self.assertEqual(window.context['point']['status'], 'ok')
        self.assertContains(window, 'Пересверен ')
        # Строка истории — с прежним результатом попытки.
        self.assertContains(window, 'Неверно')
        group = self.client.get(reverse('assignment_item_class', args=[self.ws.pk, self.item.pk]))
        self.assertContains(group, 'Верно')

    def test_stale_check_in_teacher_window_keeps_attempt_verdict(self):
        # Маску поправили, пересверки ещё не было: устаревший вердикт ответа
        # статусом не становится.
        self.answer('4')
        self.fix_mask()
        self.client.force_login(self.teacher)
        window = self.client.get(reverse('task_attempts', args=[self.assignment.pk, self.task.pk]),
                                 {'item': self.item.pk})
        self.assertEqual(window.context['point']['status'], 'wrong')
        self.assertNotContains(window, 'Пересверен ')

    def test_progress_fragment_etag_changes_after_recheck(self):
        # Пересверка пишет вердикт без updated_at ответа (views._refresh_stale_checks):
        # таблица должна перерисоваться и без других изменений.
        self.answer('4')
        self.client.force_login(self.teacher)
        url = reverse('worksheet_progress', args=[self.ws.pk])
        original = self.client.get(url, {'fragment': 1})
        self.assertEqual(self.client.get(url, {'fragment': 1},
                                         HTTP_IF_NONE_MATCH=original['ETag']).status_code, 304)
        Submission.objects.filter(assignment=self.assignment).update(
            auto_check='ok', check_json={'s1': 'ok'}, checked_at=timezone.now())
        changed = self.client.get(url, {'fragment': 1}, HTTP_IF_NONE_MATCH=original['ETag'])
        self.assertEqual(changed.status_code, 200)
        self.assertContains(changed, '✓')

    def test_progress_fragment_etag_changes_after_subitem_recheck(self):
        task = Task.objects.create(text_latex='Общее условие', created_by=self.teacher)
        part = task.subitems.create(order=1, text_latex='Первый пункт', answer_mask='{{number: 5}}')
        WorksheetItem.objects.create(worksheet=self.ws, task=task)
        self.client.post(reverse('check_task', args=[self.assignment.pk, task.pk]),
                         {f'task{task.pk}_sub{part.pk}_s1': '4'})
        self.client.force_login(self.teacher)
        url = reverse('worksheet_progress', args=[self.ws.pk])
        original = self.client.get(url, {'fragment': 1})
        SubmissionPart.objects.filter(subitem=part).update(
            auto_check='ok', check_json={'s1': 'ok'}, checked_at=timezone.now())
        self.assertEqual(self.client.get(url, {'fragment': 1},
                                         HTTP_IF_NONE_MATCH=original['ETag']).status_code, 200)
