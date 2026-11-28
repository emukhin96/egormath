"""Где и кому уже задавалась задача: обычные задания и самостоятельные.

История собирается из двух источников:

- ``Assignment`` → элементы листка (без ``hidden_items``, без мягко
  удалённых) — задача считается выданной каждому ученику назначения;
- ``independentworks.Point`` → попытки варианта — ключ ``source_key``
  имеет вид ``t<task_pk>`` или ``t<task_pk>:s<owner_pk>``.

Локальная копия задачи (``Task.variant_of``) засчитывается оригиналу.
В списке выдачи сворачиваются по группам (``usage_events``): листок,
выданный группе, — одна строка с названием группы, а не по строке на
каждого ученика.
«Аудитория» — ученик или группа, для которых нужна история; она
берётся из GET-параметров ``student``/``group`` и запоминается в
сессии, чтобы каталог, подбор кандидатов и подборки показывали одно
и то же, пока учитель не сменит выбор.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime
from datetime import timedelta
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, StudentGroup
from worksheets.models import WorksheetItem

from .models import Assignment

SESSION_KEY = 'task_usage_audience'
_POINT_TASK = re.compile(r'^t(\d+)(?::|$)')


@dataclass
class UsageRow:
    student: object
    date: datetime
    kind: str          # 'assignment' | 'independent'
    title: str
    url: str
    source_id: int = None    # листок или запуск самостоятельной
    groups: tuple = ()       # группы, через которые выдано (если известно)

    @property
    def student_name(self):
        return _student_name(self.student)


def _student_name(student):
    return student.get_full_name() or student.username


def _short_name(student):
    """«Фамилия И.» — для подписи бейджа, где важна ширина."""
    if student.last_name and student.first_name:
        return f'{student.last_name} {student.first_name[0]}.'
    return _student_name(student)


# Подпись бейджа: кому выдавали — сначала группы, потом ученики вне групп
# (каждые — от последней выдачи), дальше — «+N»; выдача свежее FRESH_DAYS
# дней — акцентный цвет.
BADGE_RECIPIENTS = 2
FRESH_DAYS = 30


def badge_label(events):
    """Получатели: (подписи, сколько скрыто). Группы — первыми: задача,
    выданная группе, подписывается её названием, даже если позже её давали
    паре учеников по одному; дальше ученики вне групп, по убыванию даты."""
    seen, names = set(), []
    keyed = ([(('g', g.pk), g.name) for event in events for g in event.groups]
             + [(('s', s.pk), _short_name(s)) for event in events for s in event.students])
    for key, name in keyed:
        if key not in seen:
            seen.add(key)
            names.append(name)
    return names[:BADGE_RECIPIENTS], max(len(names) - BADGE_RECIPIENTS, 0)


@dataclass
class UsageEvent:
    """Одна выдача в списке: листок/самостоятельная в один день.

    ``groups`` — группы, получившие выдачу целиком, ``students`` — ученики
    вне этих групп (по именам).
    """
    date: datetime     # последняя выдача за этот день
    kind: str
    title: str
    url: str
    groups: list = field(default_factory=list)
    students: list = field(default_factory=list)

    SHOWN_STUDENTS = 5  # дальше — «и ещё N», полный список в подсказке

    @property
    def shown_students(self):
        return [_student_name(s) for s in self.students[:self.SHOWN_STUDENTS]]

    @property
    def more_students(self):
        return max(len(self.students) - self.SHOWN_STUDENTS, 0)

    @property
    def all_students(self):
        return ', '.join(_student_name(s) for s in self.students)


@dataclass
class Audience:
    """Кому именно смотрим историю: ученик, группа или все ученики учителя."""
    student: object = None
    group: object = None

    @property
    def label(self):
        if self.student:
            return self.student.get_full_name() or self.student.username
        if self.group:
            return self.group.name
        return ''

    _ids = None

    @property
    def student_ids(self):
        if self.student:
            return {self.student.pk}
        if self.group:
            if self._ids is None:
                self._ids = set(self.group.students.values_list('pk', flat=True))
            return self._ids
        return None


def audience_choices(user):
    """Ученики и группы для селекта аудитории."""
    students = (Profile.students_for(user).select_related('user')
                .order_by('user__last_name', 'user__first_name', 'user__username'))
    groups = StudentGroup.visible_to(user).order_by('name')
    return [p.user for p in students], list(groups)


def resolve_audience(request):
    """Аудитория из GET ``who=student:<id>`` / ``who=group:<id>`` с памятью в сессии.

    Пустое ``who`` сбрасывает выбор. Без параметра берётся запомненное.
    """
    if 'who' in request.GET:
        kind, _, value = request.GET.get('who', '').strip().partition(':')
        chosen = {kind: int(value)} if kind in ('student', 'group') and value.isdigit() else {}
        if chosen:
            request.session[SESSION_KEY] = chosen
        else:
            request.session.pop(SESSION_KEY, None)
    stored = request.session.get(SESSION_KEY) or {}
    audience = Audience()
    if stored.get('student'):
        audience.student = (Profile.student_users_for(request.user)
                            .filter(pk=stored['student']).first())
    elif stored.get('group'):
        audience.group = StudentGroup.visible_to(request.user).filter(
            pk=stored['group']).first()
    if stored and not (audience.student or audience.group):
        request.session.pop(SESSION_KEY, None)
    return audience


def audience_context(request, audience=None):
    """Контекст селекта аудитории для фильтров каталога и подборок."""
    if audience is None:
        audience = resolve_audience(request)
    students, groups = audience_choices(request.user)
    for student in students:
        student.who_value = f'student:{student.pk}'
    for group in groups:
        group.who_value = f'group:{group.pk}'
    return {
        'audience': audience,
        'audience_value': (f'student:{audience.student.pk}' if audience.student
                           else f'group:{audience.group.pk}' if audience.group else ''),
        'audience_students': students,
        'audience_groups': groups,
    }


def _root_ids(tasks):
    """id оригиналов: локальная копия считается за исходную задачу."""
    return {task.variant_of_id or task.pk for task in tasks}


def task_usage(teacher, tasks, *, student_ids=None, exclude_worksheet_id=None):
    """История выдачи по задачам: {id оригинала: [UsageRow, …]}.

    ``student_ids`` — ограничение аудитории (None — все ученики учителя).
    ``exclude_worksheet_id`` — листок, выдачи которого не считаются: в его
    же конструкторе каждая задача листка иначе помечалась бы «исп.» из-за
    самого листка. Строки отсортированы по убыванию даты.
    """
    root_ids = _root_ids(tasks)
    usage = {pk: [] for pk in root_ids}
    if not root_ids:
        return usage
    if student_ids is not None and not student_ids:
        return usage

    # Локальные копии относятся к оригиналу: {id копии или оригинала: id
    # оригинала}. Копий ищем по индексу variant_of_id, а элементы листков
    # — по индексу task_id; условие «task_id ИЛИ variant_of через JOIN»
    # индексы не использовало и на книжном листке читало всю таблицу.
    from problems.models import Task
    to_root = {pk: pk for pk in root_ids}
    # order_by() снимает сортировку Meta по created_at: с ней MySQL шёл
    # полным сканом problems_task (20–65 мс на книжном листке) вместо индекса
    to_root.update(dict(Task.objects.filter(variant_of_id__in=root_ids)
                        .order_by().values_list('pk', 'variant_of_id')))

    # Обычные задания: листок → задачи → назначения.
    items = WorksheetItem.objects.filter(
        deleted_at__isnull=True, task_id__in=list(to_root))
    if exclude_worksheet_id is not None:
        items = items.exclude(worksheet_id=exclude_worksheet_id)
    items = list(items.values_list('pk', 'worksheet_id', 'task_id'))
    tasks_by_worksheet = {}
    for item_pk, worksheet_id, task_id in items:
        tasks_by_worksheet.setdefault(worksheet_id, []).append(
            (item_pk, to_root[task_id]))
    if tasks_by_worksheet:
        assignments = (Assignment.visible_to(teacher)
                       .filter(worksheet_id__in=tasks_by_worksheet)
                       .select_related('student', 'worksheet')
                       .prefetch_related('hidden_items', 'source_groups'))
        # Группа, у части учеников которой задача скрыта, получила её
        # не целиком: (задача, листок, день, группа) — такую группу у строк
        # убираем, и ученики показываются по именам. Скрытие ищем у всех
        # учеников группы, поэтому аудиторию фильтруем только при сборе строк.
        partial = set()
        for assignment in assignments:
            hidden = {item.pk for item in assignment.hidden_items.all()}
            groups = tuple(assignment.source_groups.all())
            in_audience = student_ids is None or assignment.student_id in student_ids
            seen = set()
            for item_pk, root in tasks_by_worksheet[assignment.worksheet_id]:
                if item_pk in hidden or root in seen:
                    continue
                seen.add(root)
                if not in_audience:
                    continue
                usage[root].append(UsageRow(
                    student=assignment.student, date=assignment.assigned_at,
                    kind='assignment', title=assignment.worksheet.title,
                    url=reverse('worksheet_progress',
                                args=[assignment.worksheet_id]),
                    source_id=assignment.worksheet_id, groups=groups))
            if groups:
                day = timezone.localdate(assignment.assigned_at)
                for _, root in tasks_by_worksheet[assignment.worksheet_id]:
                    if root not in seen:
                        partial.update((root, assignment.worksheet_id, day, group.pk)
                                       for group in groups)
        if partial:
            for root, rows in usage.items():
                for row in rows:
                    day = timezone.localdate(row.date)
                    row.groups = tuple(
                        group for group in row.groups
                        if (root, row.source_id, day, group.pk) not in partial)

    # Самостоятельные: пункты варианта → попытки учеников. В source_key
    # может стоять id локальной копии (аналог, созданный из подбора) —
    # такие id ищем тоже и относим к оригиналу. Пункты выданных работ
    # учителя читаем разом и отбираем нужные по ключу в Python: условие
    # из пары «равно / начинается с» на каждую задачу листка давало SQL
    # на сотни OR, который база только разбирала дольше, чем выполняла.
    from independentworks.models import Attempt, Point, Work
    points = Point.objects.filter(
        variant__run__work__in=Work.visible_to(teacher),
        variant__run__issued_at__isnull=False,
        source_key__startswith='t',
    ).values_list('variant_id', 'source_key').distinct()
    variant_tasks = {}
    for variant_id, source_key in points:
        match = _POINT_TASK.match(source_key)
        root = to_root.get(int(match.group(1))) if match else None
        if root is not None:
            variant_tasks.setdefault(variant_id, set()).add(root)
    if variant_tasks:
        attempts = (Attempt.objects.filter(variant_id__in=variant_tasks)
                    .select_related('student', 'run'))
        if student_ids is not None:
            attempts = attempts.filter(student_id__in=student_ids)
        for attempt in attempts:
            for root in variant_tasks[attempt.variant_id]:
                usage[root].append(UsageRow(
                    student=attempt.student,
                    date=attempt.run.issued_at or attempt.run.created_at,
                    kind='independent', title=attempt.run.title,
                    url=reverse('independentworks:progress',
                                args=[attempt.run_id]),
                    source_id=attempt.run_id))

    for rows in usage.values():
        rows.sort(key=lambda row: row.date, reverse=True)
    return usage


def _group_members(teacher):
    """Группы учителя с составом: [(группа, {id учеников}), …], крупные первыми."""
    groups = [(group, frozenset(s.pk for s in group.students.all()))
              for group in StudentGroup.visible_to(teacher)
              .prefetch_related('students')]
    groups = [(group, members) for group, members in groups if members]
    groups.sort(key=lambda pair: (-len(pair[1]), pair[0].name))
    return groups


def usage_events(rows, group_members):
    """Сворачивает строки истории в выдачи: один листок или запуск за день.

    Группа ставится вместо учеников, если выдача шла через неё (``groups``
    у задания; ``task_usage`` убирает группу, если у кого-то из неё задача
    скрыта) и через неё прошло больше половины нынешнего состава группы,
    или если её получил весь текущий состав — так видны и самостоятельные,
    где группа при выдаче не хранится, и старые задания. Довыдача новичку
    группы и аудитория «один ученик» остаются по именам, как и все
    остальные ученики. Порядок — по убыванию даты.
    """
    sizes = {group.pk: len(members) for group, members in group_members}
    by_key = {}
    for row in rows:
        key = (row.kind, row.source_id, timezone.localdate(row.date))
        entry = by_key.get(key)
        if entry is None:
            entry = by_key[key] = {
                'event': UsageEvent(date=row.date, kind=row.kind,
                                    title=row.title, url=row.url),
                'students': {}, 'via': {}}
        entry['students'].setdefault(row.student.pk, row.student)
        for group in row.groups:
            entry['via'].setdefault(group.pk, (group, set()))[1].add(row.student.pk)
    events = []
    for entry in by_key.values():
        event, students = entry['event'], entry['students']
        explicit = [(group, via) for group, via in entry['via'].values()
                    if 2 * len(via) > sizes.get(group.pk, 0)]
        event.groups = sorted((group for group, _ in explicit), key=lambda g: g.name)
        covered = set().union(*(via for _, via in explicit))
        # Без явной группы — ищем группы, целиком получившие выдачу; вложенная
        # в уже показанную группа не повторяется.
        rest = set(students) - covered
        for group, members in group_members:
            if group not in event.groups and members <= rest and not members <= covered:
                event.groups.append(group)
                covered |= members
        event.students = sorted(
            (student for pk, student in students.items() if pk not in covered),
            key=_student_name)
        events.append(event)
    events.sort(key=lambda event: event.date, reverse=True)
    return events


def attach_usage(request, tasks, *, audience=None, exclude_worksheet_id=None):
    """Навешивает ``task.usage`` на каждую задачу списка одним проходом.

    ``task.usage`` — словарь для ``includes/task_usage_badge.html``:
    строки истории, выдачи (свёрнутые по группам), аудитория и число
    разных учеников. ``exclude_worksheet_id`` — как у ``task_usage``.
    """
    tasks = [task for task in tasks if task is not None]
    if not tasks:
        return audience
    if audience is None:
        audience = resolve_audience(request)
    usage = task_usage(request.user, tasks, student_ids=audience.student_ids,
                       exclude_worksheet_id=exclude_worksheet_id)
    group_members = (_group_members(request.user)
                     if any(usage.values()) else [])
    fresh_since = timezone.now() - timedelta(days=FRESH_DAYS)
    for task in tasks:
        rows = usage.get(task.variant_of_id or task.pk, [])
        events = usage_events(rows, group_members)
        names, more = badge_label(events)
        task.usage = {
            'rows': rows,
            'events': events,
            'names': names,
            'more_names': more,
            'fresh': bool(rows) and rows[0].date >= fresh_since,
            'audience': audience,
            'students_total': len({row.student.pk for row in rows}),
            'audience_total': (len(audience.student_ids)
                               if audience.student_ids is not None else None),
        }
    return audience
