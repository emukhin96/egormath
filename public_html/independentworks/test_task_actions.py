"""Панель действий задачи (includes/task_actions.html) на экранах
самостоятельной: окно задания, работа ученика, «Перед выдачей» и «Варианты»
выданной работы — открыть задачу, в корзину, картинкой."""
import io
import tempfile
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from problems.models import Task, TaskImage
from problems.tests import make_invited_teacher, make_student, make_teacher
from .models import Work, Position, Candidate, Point
from .views import point_task_id
from . import services as svc


@override_settings(INDEPENDENT_WORKS_ENABLED=True)
class IndependentTaskActionsTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher('iw_actions_teacher')
        self.students = [make_student(self.teacher, username=f'iw_actions_student{n}') for n in (1, 2)]
        self.work = Work.objects.create(owner=self.teacher, title='Самостоятельная: вероятность')
        self.tasks = []
        for n in (1, 2):
            task = Task.objects.create(text_latex=f'Сколько будет {n}+{n}?', answer_mask=f'{{{{number: {2 * n}}}}}',
                                       answer_latex=str(2 * n), solution_latex=f'Решение {n}', is_shared=True)
            Candidate.objects.create(position=Position.objects.create(work=self.work, order=n), task=task)
            self.tasks.append(task)
        self.run = svc.prepare(self.work, self.teacher, [s.pk for s in self.students])
        self.client.force_login(self.teacher)

    def issue(self):
        svc.issue(self.run.pk, True)
        self.attempt = svc.start(self.run.attempts.get(student=self.students[0]).pk)
        self.point = self.attempt.variant.points.order_by('position').first()

    def open_link(self, task):
        return f'href="{reverse("task_detail", args=[task.pk])}"'

    def test_point_task_id_from_keys(self):
        self.assertEqual(point_task_id({'candidate_key': 't12:5,6', 'source_key': 't12:s5'}), 12)
        self.assertEqual(point_task_id(Point(candidate_key='t7:', source_key='t7')), 7)
        self.assertEqual(point_task_id(Point(candidate_key='c', source_key='t9')), 9)
        self.assertIsNone(point_task_id(Point(candidate_key='c', source_key='x')))

    def test_point_window_has_actions(self):
        self.issue()
        response = self.client.get(reverse('independentworks:point_detail', args=[self.attempt.pk, self.point.pk]))
        self.assertContains(response, 'class="tw" data-task-png-root')
        self.assertContains(response, 'data-task-png-content')
        self.assertContains(response, 'data-task-actions')
        self.assertContains(response, 'data-task-png')
        self.assertContains(response, self.open_link(self.tasks[0]))

    def test_timeline_rows_have_actions_and_variant_link(self):
        self.issue()
        response = self.client.get(reverse('independentworks:attempt', args=[self.attempt.pk]))
        self.assertContains(response, 'data-task-actions', count=2)
        for task in self.tasks:
            self.assertContains(response, self.open_link(task))
        self.assertContains(response, reverse('independentworks:variants', args=[self.run.pk]) + f'#variant-{self.attempt.variant.number}')

    def test_preview_has_actions(self):
        response = self.client.get(reverse('independentworks:preview', args=[self.run.pk]))
        self.assertContains(response, self.open_link(self.tasks[0]))
        self.assertContains(response, 'Пробный ввод не сохраняется')

    def test_variants_page_after_issue(self):
        self.assertRedirects(self.client.get(reverse('independentworks:variants', args=[self.run.pk])),
                             reverse('independentworks:preview', args=[self.run.pk]), fetch_redirect_response=False)
        self.issue()
        progress = self.client.get(reverse('independentworks:progress', args=[self.run.pk]))
        self.assertContains(progress, reverse('independentworks:variants', args=[self.run.pk]))
        response = self.client.get(reverse('independentworks:variants', args=[self.run.pk]))
        variants = self.run.variants.count()
        for number in range(1, variants + 1):
            self.assertContains(response, f'id="variant-{number}"')
        self.assertContains(response, 'Сколько будет 1+1?')
        self.assertContains(response, 'Решение 1')
        self.assertContains(response, self.open_link(self.tasks[1]))
        self.assertContains(response, 'data-task-actions', count=2 * variants)
        self.assertNotContains(response, 'Пробный ввод')
        self.assertNotContains(response, '·')

    def test_variants_page_uses_issued_assets(self):
        """Картинка выданного пункта — копия из Asset: удаление рисунка в
        каталоге после выдачи страницу «Варианты» не ломает."""
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            stream = io.BytesIO()
            Image.new('RGB', (10, 10)).save(stream, 'PNG')
            image = TaskImage.objects.create(task=self.tasks[0], image=ContentFile(stream.getvalue(), name='pic.png'))
            self.tasks[0].text_latex += r' \taskpic{1}'
            self.tasks[0].save()
            self.run = svc.prepare(self.work, self.teacher, [s.pk for s in self.students])
            self.issue()
            image.image.storage.delete(image.image.name)
            image.delete()
            response = self.client.get(reverse('independentworks:variants', args=[self.run.pk]))
            asset = self.run.variants.first().points.get(position=1).assets.get()
            url = reverse('independentworks:run_asset', args=[self.run.pk, asset.pk])
            self.assertContains(response, url)
            self.assertNotContains(response, '/preview/')
            file = self.client.get(url)
            self.assertEqual(file.status_code, 200)
            b''.join(file.streaming_content)
            file.close()

    def test_variants_page_hidden_from_other_teacher(self):
        self.issue()
        self.client.force_login(make_invited_teacher('iw_actions_guest'))
        response = self.client.get(reverse('independentworks:variants', args=[self.run.pk]))
        self.assertEqual(response.status_code, 404)

    def test_deleted_task_keeps_png_only(self):
        self.issue()
        # Задача удалена из каталога: снимок пункта остаётся, картинкой — да, открыть — нет
        self.point.candidate_key = self.point.source_key = 't999999'
        self.point.save()
        response = self.client.get(reverse('independentworks:point_detail', args=[self.attempt.pk, self.point.pk]))
        self.assertContains(response, 'data-task-png')
        self.assertNotContains(response, 'data-task-actions')
