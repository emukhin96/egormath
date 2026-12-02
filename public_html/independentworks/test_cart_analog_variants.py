"""Корзина → готовая самостоятельная: аналог имеющегося задания — вариант
его номера, а не новый номер (пункт 5 docs/TECH_DEBT.md)."""
from django.test import TestCase, override_settings
from django.urls import reverse

from problems.models import Source, Task, TaskBlock, TaskSource
from problems.tests import make_invited_teacher, make_teacher
from worksheets.cart import SESSION_KEY

from .analogs import task_family_keys
from .models import Candidate, Family, FamilyExclusion, FamilyMember, Position, Work


@override_settings(INDEPENDENT_WORKS_ENABLED=True)
class CartToExistingWorkAnalogsTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.client.login(username='teacher1', password='pass12345')
        self.ziv = Source.objects.create(title='Зив 8')
        # Пара вариантов Зива: v1 и v2 одного номера — одна семья по локатору
        self.viet_a = self._task('Сумма корней $x^2-7x+10=0$', 'sr/3/v1/2')
        self.viet_b = self._task('Сумма корней $x^2+3x-18=0$', 'sr/3/v2/2')
        self.plain = self._task('Периметр 30, площадь 56')
        self.other = self._task('Найдите $3+4$')
        # Вручную созданная семья
        self.manual_a = self._task('Неполное $3x^2-12=0$')
        self.manual_b = self._task('Неполное $5x^2-45=0$')
        self.manual = Family.objects.create(key='manual:1', title='Неполные')
        for task in (self.manual_a, self.manual_b):
            FamilyMember.objects.create(family=self.manual, task=task)
        self.work = Work.objects.create(owner=self.teacher, title='Готовая')
        self.url = reverse('cart_to_independent')

    def _task(self, text, locator=None):
        task = Task.objects.create(text_latex=text, created_by=self.teacher)
        if locator:
            TaskSource.objects.create(task=task, source=self.ziv, number=locator.rsplit('/', 1)[-1],
                                      locator=locator)
        return task

    def _number(self, *tasks):
        position = Position.objects.create(work=self.work, order=self.work.positions.count() + 1)
        for task in tasks:
            Candidate.objects.create(position=position, task=task)
        return position

    def _numbers(self):
        return [list(p.candidates.order_by('pk').values_list('task_id', flat=True))
                for p in self.work.positions.all()]

    def _post(self, *tasks, group_similar='1'):
        session = self.client.session
        session[SESSION_KEY] = [t.pk for t in tasks]
        session.save()
        return self.client.post(self.url, {'target': 'existing', 'work': self.work.pk,
                                           'group_similar': group_similar})

    def test_analog_goes_into_existing_number(self):
        self._number(self.plain)
        self._number(self.viet_a)
        self._number(self.manual_a)
        response = self._post(self.viet_b, self.manual_b)
        self.assertEqual(self._numbers(), [
            [self.plain.pk], [self.viet_a.pk, self.viet_b.pk], [self.manual_a.pk, self.manual_b.pk]])
        page = self.client.get(response.url)
        self.assertContains(page, 'Добавлено из корзины вариантами в имеющиеся номера: 2.')
        # Пополненные номера подсвечены, как новые
        self.assertContains(page, 'iw-new', count=2)

    def test_without_family_in_work_new_number(self):
        self._number(self.plain)
        response = self._post(self.viet_a, self.other)
        self.assertEqual(self._numbers(), [[self.plain.pk], [self.viet_a.pk], [self.other.pk]])
        self.assertContains(self.client.get(response.url), 'Добавлено 2 номера из корзины.')

    def test_mixed_new_numbers_and_variants(self):
        self._number(self.viet_a)
        response = self._post(self.other, self.viet_b, self.manual_a, self.manual_b)
        self.assertEqual(self._numbers(), [
            [self.viet_a.pk, self.viet_b.pk], [self.other.pk], [self.manual_a.pk, self.manual_b.pk]])
        self.assertContains(self.client.get(response.url),
                            'Добавлено 2 номера из корзины; вариантами в имеющиеся номера: 1.')

    def test_first_number_of_family_wins(self):
        self._number(self.manual_a)
        self._number(self.plain)
        self._number(self.manual_b)
        extra = self._task('Неполное $2x^2-8=0$')
        FamilyMember.objects.create(family=self.manual, task=extra)
        self._post(extra)
        self.assertEqual(self._numbers(), [
            [self.manual_a.pk, extra.pk], [self.plain.pk], [self.manual_b.pk]])

    def test_local_copy_in_work_counts_as_its_origin(self):
        copy = Task.objects.create(text_latex='Копия', created_by=self.teacher, variant_of=self.manual_a)
        self._number(copy)
        self._post(self.manual_b)
        self.assertEqual(self._numbers(), [[copy.pk, self.manual_b.pk]])

    def test_without_grouping_analog_is_new_number(self):
        self._number(self.viet_a)
        self._post(self.viet_b, group_similar='')
        self.assertEqual(self._numbers(), [[self.viet_a.pk], [self.viet_b.pk]])

    def test_block_number_is_not_extended(self):
        block = TaskBlock.objects.create(source=Source.objects.create(title='ОГЭ'), key='b',
                                         title='Участок', size=1)
        member = Task.objects.create(text_latex='Вопрос', block=block, block_position=1)
        FamilyMember.objects.create(family=self.manual, task=member)
        self._number(member)
        self._post(self.manual_a)
        self.assertEqual(self._numbers(), [[member.pk], [self.manual_a.pk]])

    def test_excluded_from_family_by_locator_is_new_number(self):
        # Редактор отвязал v2 от семьи пары — по локатору связь не возвращается
        family = Family.objects.create(key='ziv:placeholder', title='Пара')
        family.key = next(iter(task_family_keys([self.viet_b.pk])[self.viet_b.pk]))
        family.save()
        FamilyExclusion.objects.create(family=family, task=self.viet_b)
        self._number(self.viet_a)
        self._post(self.viet_b)
        self.assertEqual(self._numbers(), [[self.viet_a.pk], [self.viet_b.pk]])

    def test_invisible_task_in_cart_is_ignored(self):
        # Приглашённый учитель: чужая личная задача из семьи в номер не попадает
        guest = make_invited_teacher()
        self.client.login(username='guest1', password='pass12345')
        self.work = Work.objects.create(owner=guest, title='Гостя')
        foreign = Task.objects.create(text_latex='Чужая личная', created_by=self.teacher, is_shared=False)
        FamilyMember.objects.create(family=self.manual, task=foreign)
        Task.objects.filter(pk=self.manual_a.pk).update(is_shared=True)
        Task.objects.filter(pk=self.other.pk).update(is_shared=True)
        self._number(self.manual_a)
        self._post(foreign, self.other)
        self.assertEqual(self._numbers(), [[self.manual_a.pk], [self.other.pk]])
