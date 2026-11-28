import re
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, Count, DateTimeField, IntegerField, OuterRef, Prefetch, Q, Subquery, When, Min, Max
from django.db.models.functions import Coalesce
from django.forms.utils import ErrorDict
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import student_required, teacher_required
from accounts.models import Profile, StudentGroup
from problems.models import Task
from worksheets.models import Collection, Worksheet, WorksheetItem

from .checks import reference_text, slot_display
from .forms import AssignmentCreateForm
from .models import (Assignment, Review, Submission, SubmissionCheckAttempt,
                     SubmissionPart, SubmissionPhoto, locked_check_visibility)


# --- Назначение листка ученикам (действие учителя со страницы листка) ---

def _check_visibility_or_default(post):
    value = post.get('check_visibility', Assignment.CHECK_LIVE)
    if value not in dict(Assignment.CHECK_CHOICES):
        return Assignment.CHECK_LIVE
    return value


@transaction.atomic
def _create_assignments(*, worksheet, teacher, students, check_visibility,
                        allow_photos, due_at, groups=(), individual_ids=(),
                        restrict_clipboard=False, swap_numbers=False):
    """Создать назначения без дублей; используется обеими точками выдачи."""
    created = 0
    memberships = {}
    # Задачи, скрытые «для группы целиком» (у всех прежних назначений этой
    # группы по листку), наследует и тот, кого выдали через группу позже.
    group_hidden = {}
    for group in groups:
        for student_id in group.students.values_list('pk', flat=True):
            memberships.setdefault(student_id, []).append(group.pk)
        hidden_sets = [
            set(a.hidden_items.values_list('pk', flat=True))
            for a in Assignment.objects.filter(worksheet=worksheet, source_groups=group)]
        if hidden_sets:
            group_hidden[group.pk] = set.intersection(*hidden_sets)
    individual_ids = {int(pk) for pk in individual_ids}
    for student in students:
        assignment, was_created = Assignment.objects.get_or_create(
            worksheet=worksheet, student=student,
            defaults={
                'assigned_by': teacher,
                'recipient_origin_known': True,
                'check_visibility': check_visibility,
                'allow_photos': allow_photos,
                'restrict_clipboard': restrict_clipboard,
                'swap_numbers': swap_numbers,
                'due_at': due_at,
            })
        if was_created and student.pk not in individual_ids:
            group_ids = memberships.get(student.pk, [])
            assignment.source_groups.set(group_ids)
            inherited = set().union(*(group_hidden.get(g, set()) for g in group_ids))
            if inherited:
                assignment.hidden_items.add(*inherited)
        created += was_created
    return created


COLLECTION_NOT_ASSIGNABLE = (
    'Это подборка-образец, её нельзя задать ученикам. '
    'Возьмите её как листок и выдайте копию.')


def _refuse_collection(request, worksheet_id):
    """Редирект на страницу подборки, если листок — подборка, иначе None.

    Общая проверка всех путей новой выдачи: подборку не задают даже
    автору, только её копию («Взять как листок»).
    """
    collection = Collection.objects.filter(worksheet_id=worksheet_id).first()
    if collection is None:
        return None
    messages.error(request, COLLECTION_NOT_ASSIGNABLE)
    return redirect('collection_detail', pk=collection.pk)


@teacher_required
@require_POST
def assign_worksheet(request, worksheet_id):
    worksheet = get_object_or_404(
        Worksheet.visible_to(request.user), pk=worksheet_id)
    refused = _refuse_collection(request, worksheet.pk)
    if refused:
        return refused
    student_ids = set(request.POST.getlist('students'))
    # Выбранные группы: назначение всем участникам
    group_ids = request.POST.getlist('groups')
    selected_groups = StudentGroup.visible_to(request.user).filter(pk__in=group_ids)
    if group_ids:
        group_student_ids = (StudentGroup.visible_to(request.user)
                             .filter(pk__in=group_ids)
                             .values_list('students__id', flat=True))
        student_ids |= {str(pk) for pk in group_student_ids if pk}
    check_visibility = (locked_check_visibility(worksheet)
                        or _check_visibility_or_default(request.POST))
    allow_photos = 'allow_photos' in request.POST
    due_at = request.POST.get('due_at') or None

    my_students = Profile.students_for(request.user).filter(
        user_id__in=student_ids)
    created = _create_assignments(
        worksheet=worksheet,
        teacher=request.user,
        students=(profile.user for profile in my_students),
        check_visibility=check_visibility,
        allow_photos=allow_photos,
        restrict_clipboard='restrict_clipboard' in request.POST,
        swap_numbers='swap_numbers' in request.POST,
        due_at=due_at,
        groups=selected_groups,
        individual_ids=[pk for pk in request.POST.getlist('students') if pk.isdigit()],
    )
    if created:
        messages.success(request, f'Назначено ученикам: {created}.')
    else:
        messages.info(request, 'Новых назначений нет (уже были назначены).')
    return redirect('worksheet_detail', pk=worksheet.pk)


# --- Все назначения учителя ---

def _recipient_sections(user, rows, by_worksheet):
    """Выданные работы страницы — секциями по получателям (ревизия 03.11, Z2):
    группа, которой выдано, или ученик, получивший работу не через группу.
    Работа, выданная двум группам, стоит в обеих секциях. Секции и строки
    внутри — от свежих выдач к старым."""
    from worksheets.recipients import assignment_sections
    groups = list(StudentGroup.visible_to(user).prefetch_related('students'))
    members = {g.pk: {s.pk for s in g.students.all()} for g in groups}
    sections = {}

    def put(key, label, row):
        section = sections.setdefault(key, {'key': key, 'label': label, 'rows': [], 'is_group': key[0] == 'g'})
        section['rows'].append(row)

    for row in rows:
        if row['kind'] == 'ordinary':
            assignments = list(by_worksheet.get(row['worksheet_id'], {}).values())
            by_group, individual = assignment_sections(assignments, groups)
            for section in by_group:
                put(('g', section['group'].pk), section['group'].name, row)
            students = [a.student for a in individual]
        else:
            attempts = row.get('attempts') or list(row['run'].attempts.all())
            given = {a.student_id for a in attempts}
            covered = set()
            for group in groups:
                if members[group.pk] and members[group.pk] <= given:
                    put(('g', group.pk), group.name, row)
                    covered |= members[group.pk]
            students = [a.student for a in attempts if a.student_id not in covered]
        for student in students:
            put(('s', student.pk), student.get_full_name() or student.username, row)
    for section in sections.values():
        section['rows'].sort(key=lambda r: (-r['last_assigned'].timestamp(), r['key']))
        section['latest'] = section['rows'][0]['last_assigned']
    return sorted(sections.values(), key=lambda s: (-s['latest'].timestamp(), not s['is_group'], s['label']))


def worksheet_filter_options(user, kind, selected='', owner_id=''):
    """Варианты фильтра «Листок» в списке заданий.

    Не все листки учителя (у редактора — тысячи, с книжными подборками), а
    только те, по которым есть выданные работы: для заданий — листки
    ``Assignment.visible_to``, для самостоятельных — исходные листки
    выданных проведений. Листок из ``?worksheet=`` показывается как текущий,
    даже если выдач по нему нет (сброшенные или снятые), — но только из
    доступных учителю. Один запрос, ``[{'pk', 'title'}, …]``.
    """
    if kind == 'independent':
        from independentworks.models import Run, Work
        if not settings.INDEPENDENT_WORKS_ENABLED:
            return []
        issued = Run.objects.filter(work__in=Work.visible_to(user), issued_at__isnull=False,
                                    work__source_worksheet__isnull=False)
        if owner_id.isdigit() and user.is_superuser:
            issued = issued.filter(owner_id=owner_id)
        with_work = issued.values('work__source_worksheet_id')
    else:
        with_assignments = Assignment.visible_to(user)
        if owner_id.isdigit() and user.is_superuser:
            with_assignments = with_assignments.filter(worksheet__owner_id=owner_id)
        with_work = with_assignments.values('worksheet_id')
    condition = Q(pk__in=with_work)
    if selected.isdigit():
        condition |= Q(pk__in=Worksheet.visible_to(user).filter(pk=selected).values('pk'))
    return list(Worksheet.objects.filter(condition).order_by('-updated_at', '-pk')
                .values('pk', 'title'))


@teacher_required
def assignment_list(request):
    """Единая очередь выданных работ с рабочими фильтрами."""
    now = timezone.now()
    assignments = (Assignment.visible_to(request.user)
                   .select_related('worksheet', 'worksheet__owner', 'student'))

    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '').strip()
    student_id = request.GET.get('student', '').strip()
    worksheet_id = request.GET.get('worksheet', '').strip()
    due = request.GET.get('due', '').strip()
    # Владелец — только у суперпользователя: по умолчанию свои работы, как
    # у учителя; «Все владельцы» (owner=all) — общий список со столбцом
    # «Владелец», конкретный учитель — его работы.
    owner_param = request.GET.get('owner', '').strip()
    show_owner = False
    if not request.user.is_superuser:
        owner_param = owner_id = ''
    elif owner_param == 'all':
        owner_id, show_owner = '', True
    elif owner_param.isdigit():
        owner_id = owner_param
    else:
        owner_param, owner_id = '', str(request.user.pk)

    if q:
        assignments = assignments.filter(
            Q(worksheet__title__icontains=q)
            | Q(student__first_name__icontains=q)
            | Q(student__last_name__icontains=q)
            | Q(student__username__icontains=q))
    if status in dict(Assignment.STATUS_CHOICES):
        assignments = assignments.filter(status=status)
    # «Кому» — группа и ученик быстрым фильтром (assignments/recipient_filters.py);
    # варианты — по виду работы: выдачи листков или самостоятельные
    from .recipient_filters import apply_to_assignments, recipient_filter
    independent_kind = (request.GET.get('kind') == 'independent'
                        and settings.INDEPENDENT_WORKS_ENABLED)
    if independent_kind:
        from independentworks.integration import attempt_student_ids
        recipients = recipient_filter(request.user, request.GET, attempt_student_ids(request.user))
    else:
        recipients = recipient_filter(request.user, request.GET)
    student_id = recipients['student_value']
    assignments = apply_to_assignments(assignments, recipients)
    if worksheet_id.isdigit():
        assignments = assignments.filter(worksheet_id=worksheet_id)
    if due == 'overdue':
        assignments = assignments.filter(
            status__in=(Assignment.STATUS_ASSIGNED,
                        Assignment.STATUS_RETURNED),
            due_at__lt=now)
    elif due == 'today':
        assignments = assignments.filter(due_at__date=timezone.localdate())
    elif due == 'week':
        assignments = assignments.filter(
            due_at__gte=now, due_at__lte=now + timedelta(days=7))
    elif due == 'none':
        assignments = assignments.filter(due_at__isnull=True)
    if request.user.is_superuser and owner_id.isdigit():
        assignments = assignments.filter(worksheet__owner_id=owner_id)

    # Сначала ручная очередь учителя, затем работы, требующие действий ученика.
    assignments = assignments.annotate(
        queue_order=Case(
            When(status=Assignment.STATUS_SUBMITTED, then=0),
            When(status=Assignment.STATUS_RETURNED, then=1),
            When(status=Assignment.STATUS_ASSIGNED, then=2),
            default=3, output_field=IntegerField()),
        due_order=Case(
            When(due_at__isnull=True, then=1),
            default=0, output_field=IntegerField()),
        # У отправленных работ порядок совпадает с экраном проверки: раньше
        # прислано — раньше в очереди. Для остальных решает ближайший срок.
        submitted_order=Case(
            When(status=Assignment.STATUS_SUBMITTED, then='submitted_at'),
            default=None, output_field=DateTimeField()),
    ).order_by(
        'queue_order', 'submitted_order', 'due_order', 'due_at', '-assigned_at')

    all_assignments = Assignment.visible_to(request.user)
    if request.user.is_superuser and owner_id.isdigit():
        all_assignments = all_assignments.filter(worksheet__owner_id=owner_id)
    stats = all_assignments.aggregate(
        total=Count('pk'),
        submitted=Count('pk', filter=Q(status=Assignment.STATUS_SUBMITTED)),
        returned=Count('pk', filter=Q(status=Assignment.STATUS_RETURNED)),
        assigned=Count('pk', filter=Q(status=Assignment.STATUS_ASSIGNED)),
        reviewed=Count('pk', filter=Q(status=Assignment.STATUS_REVIEWED)),
        overdue=Count('pk', filter=Q(
            status__in=(Assignment.STATUS_ASSIGNED,
                        Assignment.STATUS_RETURNED), due_at__lt=now)),
    )
    grouped = assignments.order_by().values('worksheet_id', 'worksheet__title',
        'worksheet__owner__first_name', 'worksheet__owner__last_name', 'worksheet__owner__username').annotate(
        students_total=Count('student', distinct=True), last_assigned=Max('assigned_at'), nearest_due=Min('due_at'),
        submitted_total=Count('pk', filter=Q(status=Assignment.STATUS_SUBMITTED)),
        reviewed_total=Count('pk', filter=Q(status=Assignment.STATUS_REVIEWED)),
        queue_priority=Min('queue_order')).order_by('-last_assigned', 'worksheet_id')
    from independentworks.integration import assignment_groups, assignment_runs
    # Вид работы — переключатель из двух положений (ревизия 03.11, Z2):
    # «Задания» по умолчанию, «Самостоятельные» — kind=independent
    kind = 'independent' if (request.GET.get('kind') == 'independent'
                             and settings.INDEPENDENT_WORKS_ENABLED) else 'ordinary'
    params = request.GET.copy()
    params['kind'] = kind
    params['owner'] = owner_id
    grouped = list(grouped) if kind != 'independent' else []
    for group in grouped:
        group['kind'] = 'ordinary'
        group['key'] = f"ordinary-{group['worksheet_id']}"
    independent_runs = assignment_runs(request.user, params)
    independent_groups = assignment_groups(
        request.user, params, runs=independent_runs, recipients=recipients)
    grouped += independent_groups
    # Свежие выдачи сверху независимо от статуса: очередь проверки доступна
    # плиткой «На проверке» и фильтром по статусу.
    grouped.sort(key=lambda g: (-g['last_assigned'].timestamp(), g['key']))
    if kind == 'independent':
        stats = dict.fromkeys(stats, 0)
    for group in assignment_groups(request.user, {'kind': kind, 'owner': owner_id}, runs=independent_runs):
        stats['total'] += group['students_total']
        stats['submitted'] += group['submitted_total']
        stats['reviewed'] += group['reviewed_total']
        stats['assigned'] += group['students_total'] - group['submitted_total'] - group['reviewed_total']
    page = Paginator(grouped, 30).get_page(request.GET.get('page'))
    groups_on_page = list(page.object_list)
    page.object_list = groups_on_page
    students = list(Profile.students_for(request.user)
                    .select_related('user')
                    .order_by('user__last_name', 'user__first_name'))
    worksheet_ids = [g['worksheet_id'] for g in groups_on_page if g['kind'] == 'ordinary']
    page_assignments = list(
        Assignment.visible_to(request.user)
        .filter(worksheet_id__in=worksheet_ids)
        .select_related('student').prefetch_related('source_groups')
        .order_by('student__last_name',
                                             'student__first_name'))
    known_profiles = {profile.user_id: profile for profile in students}
    missing_ids = {a.student_id for a in page_assignments} - set(known_profiles)
    for profile in Profile.objects.filter(user_id__in=missing_ids).select_related('user'):
        known_profiles[profile.user_id] = profile
    all_profiles = sorted(known_profiles.values(), key=lambda profile: (
        profile.user.last_name, profile.user.first_name,
        profile.user.username))
    by_worksheet = {}
    for assignment in page_assignments:
        by_worksheet.setdefault(assignment.worksheet_id, {})[
            assignment.student_id] = assignment
    collection_ids = set(Collection.objects.filter(
        worksheet_id__in=worksheet_ids).values_list('worksheet_id', flat=True))
    for group in groups_on_page:
        existing = by_worksheet.get(group['worksheet_id'], {})
        # Старую выдачу подборки можно вести дальше, но не расширять
        group['is_collection'] = group['worksheet_id'] in collection_ids
        group['recipient_rows'] = [
            {
                'profile': profile,
                'assignment': existing.get(profile.user_id),
                'can_mark_reviewed': bool(
                    existing.get(profile.user_id)
                    and existing[profile.user_id].status in (
                        Assignment.STATUS_SUBMITTED,
                        Assignment.STATUS_REVIEWED)),
            }
            for profile in all_profiles
            if not group['is_collection'] or profile.user_id in existing]
    runs_by_key = {f'independent-{r.pk}': r for r in independent_runs}
    # Ученики владельца — один запрос на владельца, а не на каждое проведение
    students_by_owner = {}
    for group in groups_on_page:
        if group['kind'] != 'independent':
            continue
        run = runs_by_key[group['key']]
        existing = {a.student_id: a for a in run.attempts.all()}
        if run.owner_id not in students_by_owner:
            students_by_owner[run.owner_id] = list(
                Profile.student_users_for(run.owner).order_by('last_name', 'first_name', 'username'))
        allowed = students_by_owner[run.owner_id]
        users = {u.pk: u for u in allowed}
        users.update({a.student_id: a.student for a in existing.values()})
        group['run'] = run
        group['variants'] = list(run.variants.all())
        group['recipient_rows'] = [
            {'student': u, 'assignment': existing.get(u.pk),
             'locked': bool(existing.get(u.pk) and (existing[u.pk].started_at or run.kind != 'initial'))}
            for u in users.values() if run.kind == 'initial' or u.pk in existing]
    # Секции — по выдачам, прошедшим фильтры (поиск, ученик, статус, срок),
    # а не по всем выдачам листка (ревью #326)
    filtered_by_worksheet = {}
    for assignment in assignments.filter(worksheet_id__in=worksheet_ids).prefetch_related('source_groups'):
        filtered_by_worksheet.setdefault(assignment.worksheet_id, {})[assignment.student_id] = assignment
    recipient_sections = _recipient_sections(request.user, groups_on_page, filtered_by_worksheet)
    worksheets = worksheet_filter_options(request.user, kind, worksheet_id, owner_id)
    return render(request, 'assignments/assignment_list.html', {
        'page': page,
        'recipient_sections': recipient_sections,
        'assignments': assignments.filter(worksheet_id__in=worksheet_ids),
        'worksheet_groups': groups_on_page,
        'recipient_dialogs': recipient_dialogs_data(
            groups_on_page, request.GET.urlencode()),
        'stats': stats,
        'students': students,
        'worksheets': worksheets,
        'owners': (get_user_model().objects.filter(
            worksheets__assignments__isnull=False).distinct()
            .order_by('last_name', 'first_name', 'username')
            if request.user.is_superuser else []),
        'status_choices': Assignment.STATUS_CHOICES,
        # Короткие подписи для сегментов строки фильтров (как в .stat-strip)
        'status_short_choices': [
            (Assignment.STATUS_ASSIGNED, 'Выдано'),
            (Assignment.STATUS_SUBMITTED, 'На проверке'),
            (Assignment.STATUS_RETURNED, 'На доработке'),
            (Assignment.STATUS_REVIEWED, 'Проверено'),
        ],
        'kind_choices': [('ordinary', 'Задания'), ('independent', 'Самостоятельные')],
        'due_choices': [
            ('overdue', 'Просроченные'),
            ('today', 'Срок сегодня'),
            ('week', 'Срок в ближайшие 7 дней'),
            ('none', 'Без срока'),
        ],
        'recipient_filter': recipients,
        'filters': {
            'q': q, 'status': status, 'student': student_id, 'group': recipients['group_value'],
            'worksheet': worksheet_id, 'due': due, 'owner': owner_param, 'kind': kind,
        },
        'show_owner': show_owner,
        'return_query': request.GET.urlencode(),
    })


def recipient_dialogs_data(groups, return_query=''):
    """Данные диалогов «Изменить получателей» для JS (assignment_recipients.js).

    Диалог на каждую работу не рендерится: в HTML один <template>, а здесь —
    имена учеников один раз на страницу и по группе только id ученика,
    статус или вариант и флаги. Строка обычной группы —
    [id, статус | null, можно ли «Проверено»], самостоятельной —
    [id, вариант | null, закреплён ли ученик, подпись состояния].
    """
    query = f'?{return_query}' if return_query else ''
    students = {}
    result = {}
    for group in groups:
        rows = []
        if group['kind'] == 'independent':
            action = reverse('independentworks:recipients',
                             args=[group['run'].pk]) + query
            for row in group['recipient_rows']:
                user = row['student']
                students[user.pk] = user.get_full_name() or user.username
                attempt = row['assignment']
                rows.append([user.pk, attempt.variant_id if attempt else None,
                             row['locked'],
                             attempt.state if row['locked'] else ''])
            data = {'kind': 'independent',
                    'variants': [[v.pk, v.number] for v in group['variants']]}
        else:
            action = reverse('assignment_group_update',
                             args=[group['worksheet_id']]) + query
            for row in group['recipient_rows']:
                user = row['profile'].user
                students[user.pk] = user.get_full_name() or user.username
                assignment = row['assignment']
                rows.append([user.pk,
                             assignment.status if assignment else None,
                             row['can_mark_reviewed']])
            data = {'kind': 'collection' if group['is_collection']
                    else 'ordinary'}
        data.update(title=group['worksheet__title'], action=action, rows=rows)
        result[group['key']] = data
    return {'students': students,
            'statuses': [list(pair) for pair in Assignment.STATUS_CHOICES],
            'groups': result}


@teacher_required
@require_POST
def assignment_group_update(request, worksheet_id):
    """Меняет адресатов листка и статус каждого назначения из каталога."""
    worksheet = get_object_or_404(
        Worksheet.visible_to(request.user), pk=worksheet_id)
    existing = {
        assignment.student_id: assignment
        for assignment in worksheet.assignments.select_related('student')
    }
    allowed_ids = set(Profile.students_for(request.user)
                      .values_list('user_id', flat=True)) | set(existing)
    selected_ids = {
        int(value) for value in request.POST.getlist('students')
        if value.isdigit() and int(value) in allowed_ids
    }
    # Подборку новым ученикам не выдаём; статусы и снятие уже выданных —
    # как у обычного листка.
    refused_new = 0
    if worksheet.is_collection:
        refused_new = len(selected_ids - set(existing))
        selected_ids &= set(existing)
    status_values = dict(Assignment.STATUS_CHOICES)
    first = next(iter(existing.values()), None)
    check_visibility = (first.check_visibility if first
                        else Assignment.CHECK_LIVE)
    allow_photos = first.allow_photos if first else True
    due_at = first.due_at if first else None
    now = timezone.now()
    blocked_review = 0
    with transaction.atomic():
        for student_id in selected_ids:
            assignment, _ = Assignment.objects.get_or_create(
                worksheet=worksheet, student_id=student_id,
                defaults={
                    'assigned_by': request.user,
                    'recipient_origin_known': True,
                    'check_visibility': check_visibility,
                    'allow_photos': allow_photos,
                    'restrict_clipboard': first.restrict_clipboard if first else False,
                    'swap_numbers': first.swap_numbers if first else False,
                    'due_at': due_at,
                })
            status = request.POST.get(f'status_{student_id}', '')
            if status not in status_values:
                status = assignment.status
            if not _set_assignment_status(assignment, status, now):
                blocked_review += 1
        worksheet.assignments.filter(
            student_id__in=set(existing) - selected_ids).delete()
    if refused_new:
        messages.error(
            request, f'{COLLECTION_NOT_ASSIGNABLE} Новые ученики не добавлены: '
                     f'{refused_new}.')
    if blocked_review:
        messages.warning(
            request,
            'Ученики сохранены. Проверенной можно отметить только '
            'отправленную работу.')
    elif not refused_new:
        # При отказе добавить новых учеников запрос выполнен лишь частично
        messages.success(request, 'Ученики и статусы задания сохранены.')
    target = reverse('assignment_list')
    if request.GET:
        target += f'?{request.GET.urlencode()}'
    return redirect(target)


def _set_assignment_status(assignment, status, now=None):
    """Меняет статус назначения и согласованные с ним даты."""
    if (status == Assignment.STATUS_REVIEWED
            and assignment.status not in (
                Assignment.STATUS_SUBMITTED, Assignment.STATUS_REVIEWED)):
        return False
    if assignment.status == status:
        return True
    now = now or timezone.now()
    assignment.status = status
    if status == Assignment.STATUS_ASSIGNED:
        assignment.submitted_at = None
        assignment.reviewed_at = None
    elif status == Assignment.STATUS_SUBMITTED:
        assignment.submitted_at = assignment.submitted_at or now
        assignment.reviewed_at = None
    elif status == Assignment.STATUS_RETURNED:
        assignment.reviewed_at = None
    elif status == Assignment.STATUS_REVIEWED:
        assignment.reviewed_at = assignment.reviewed_at or now
    assignment.save()
    return True


@teacher_required
@require_POST
def assignment_status_update(request, pk):
    """Меняет статус одной работы из таблицы прогресса листка."""
    assignment = get_object_or_404(Assignment.visible_to(request.user), pk=pk)
    status = request.POST.get('status', '')
    error = ''
    if status not in dict(Assignment.STATUS_CHOICES):
        error = 'Неизвестный статус работы.'
    elif not _set_assignment_status(assignment, status):
        error = 'Проверенной можно отметить только отправленную работу.'
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'ok': not error, 'message': error or 'Статус работы сохранён.'},
                            status=400 if error else 200)
    if error:
        messages.error(request, error)
    else:
        messages.success(request, 'Статус работы сохранён.')
    return redirect('worksheet_detail', pk=assignment.worksheet_id)


@teacher_required
def assignment_create(request):
    """Выдать один листок нескольким адресатам из отдельного мастера."""
    if request.GET.get('mode') == 'independent' or request.POST.get('mode') == 'independent':
        from django.conf import settings
        if not settings.INDEPENDENT_WORKS_ENABLED:
            raise Http404
        from independentworks.models import Work
        from independentworks.views import prepare_run
        work_id = request.POST.get('work') or request.GET.get('work')
        if work_id:
            return prepare_run(request, work_id)
        return render(request, 'assignments/assignment_create.html', {
            'independent': True, 'choose_work': True, 'sheets_shown': ISSUE_SHEETS_SHOWN,
            'work_options': work_options(request.user, request.GET.get('q', '')),
            'works_limit': ISSUE_WORKS_LIMIT})
    initial = {'allow_photos': True}
    worksheet_id = request.GET.get('worksheet', '')
    # Подборку из списка формы уже убрал queryset; прямой id объясняем
    # и ведём на страницу подборки, где есть «Взять как листок».
    for requested in (worksheet_id, request.POST.get('worksheet', '')):
        if (requested.isdigit() and Worksheet.visible_to(request.user)
                .filter(pk=requested).exists()):
            refused = _refuse_collection(request, int(requested))
            if refused:
                return refused
    if worksheet_id.isdigit():
        initial['worksheet'] = Worksheet.assignable_to(request.user).filter(
            pk=worksheet_id).first()
    form = AssignmentCreateForm(
        request.POST or None, teacher=request.user, initial=initial)
    if request.POST.get('refresh'):
        # Смена листка в мастере: введённое сохраняется, а кто уже получил
        # листок и режим автосверки пересчитываются под новый листок — без
        # проверки формы и без выдачи.
        form._errors = ErrorDict()
    elif request.method == 'POST' and form.is_valid():
        created = _create_assignments(
            worksheet=form.cleaned_data['worksheet'],
            teacher=request.user,
            students=form.cleaned_data['recipients'],
            check_visibility=form.cleaned_data['check_visibility'],
            allow_photos=form.cleaned_data['allow_photos'],
            restrict_clipboard=form.cleaned_data['restrict_clipboard'],
            swap_numbers=form.cleaned_data['swap_numbers'],
            due_at=form.cleaned_data['due_at'],
            groups=form.cleaned_data['groups'],
            individual_ids=form.cleaned_data['students'].values_list('pk', flat=True),
        )
        selected = form.cleaned_data['recipients'].count()
        skipped = selected - created
        if created:
            messages.success(request, f'Создано назначений: {created}.')
        if skipped:
            messages.info(
                request, f'Уже были выданы и пропущены: {skipped}.')
        return redirect('assignment_list')
    return render(request, 'assignments/assignment_create.html', {
        'form': form, **_issue_context(form, request.user),
    })


ISSUE_SHEETS_SHOWN = 6
CHECK_NOTES = {
    Assignment.CHECK_LIVE: 'Кнопка «Проверить» у каждой задачи; вы видите, сколько раз ученик проверял',
    Assignment.CHECK_AFTER_SUBMIT: 'Ученик узнает, что верно, только после сдачи работы',
    Assignment.CHECK_TEACHER: 'Ученик не видит автосверку; результат только у вас',
}


def _issue_context(form, teacher):
    """Мастер выдачи листка по макету E_Issue (22.10.2026): листки
    карточками с историей выдач, участники групп и уже получившие листок —
    для итога «Выдать N ученикам» и предупреждения о пропуске повторов."""
    # Задачи и выдачи — отдельными подзапросами: два Count по разным связям
    # в одном JOIN дали бы произведение «задачи × выдачи» на каждый листок
    tasks = (WorksheetItem.objects.filter(worksheet=OuterRef('pk'), task__isnull=False, deleted_at__isnull=True)
             .order_by().values('worksheet').annotate(n=Count('pk')).values('n'))
    issued = (Assignment.objects.filter(worksheet=OuterRef('pk'))
              .order_by().values('worksheet').annotate(n=Count('pk')).values('n'))
    last = Assignment.objects.filter(worksheet=OuterRef('pk')).order_by('-assigned_at').values('assigned_at')[:1]
    sheets = form.fields['worksheet'].queryset.annotate(
        tasks_total=Coalesce(Subquery(tasks, output_field=IntegerField()), 0),
        issued=Coalesce(Subquery(issued, output_field=IntegerField()), 0),
        last_issued=Subquery(last, output_field=DateTimeField()))
    selected = form.selected_worksheet
    options = list(sheets)
    if selected and selected not in options[:ISSUE_SHEETS_SHOWN]:
        options.sort(key=lambda w: w.pk != selected.pk)
    check = form['check_visibility']
    return {
        'sheet_options': options, 'sheets_shown': ISSUE_SHEETS_SHOWN,
        'check_options': [(value, label, CHECK_NOTES[value]) for value, label in
                          sorted(Assignment.CHECK_CHOICES, key=lambda c: c[0] != Assignment.CHECK_LIVE)],
        'check_value': str(check.value() or Assignment.CHECK_LIVE), 'check_locked': check.field.disabled,
        'issue_data': recipients_data(form, assigned=form.fields['students'].widget.assigned_ids),
        # Кнопки «Завтра» / «Через неделю» считают дату в поясе сайта
        'timezone': timezone.get_current_timezone_name(),
    }


def recipients_data(form, assigned=()):
    """Участники групп и имена для итога «Выдать N ученикам» в мастере
    выдачи — листка и самостоятельной (поля groups и students формы)."""
    # Участники групп — из того же набора, что и выдача (ученики этого
    # учителя): перешедший к другому учителю в итог не попадёт
    students = form.fields['students'].queryset
    groups = list(form.fields['groups'].queryset.prefetch_related(Prefetch('students', queryset=students)))
    names = {u.pk: u.get_full_name() or u.username for u in students}
    return {'members': {str(g.pk): [u.pk for u in g.students.all()] for g in groups},
            'names': {str(k): v for k, v in names.items()},
            'assigned': sorted(int(pk) for pk in assigned)}


ISSUE_WORKS_LIMIT = 100


def _work_cards(works):
    """Номера и выдачи шаблона — отдельными подзапросами: позиции и запуски
    в одном JOIN перемножились бы."""
    from independentworks.models import Position, Run
    numbers = (Position.objects.filter(Q(text='') | Q(candidates__isnull=False), work=OuterRef('pk'))
               .order_by().values('work').annotate(n=Count('pk', distinct=True)).values('n'))
    # Выдачи шаблона — только первичные запуски: работа над ошибками и
    # пересдача (parent задан) — повторные попытки одного ученика
    issued = Run.objects.filter(work=OuterRef('pk'), issued_at__isnull=False, parent__isnull=True)
    return works.select_related('source_worksheet').annotate(
        number_count=Coalesce(Subquery(numbers, output_field=IntegerField()), 0),
        issued=Coalesce(Subquery(issued.order_by().values('work').annotate(n=Count('pk')).values('n'), output_field=IntegerField()), 0),
        last_issued=Subquery(issued.order_by('-issued_at').values('issued_at')[:1], output_field=DateTimeField()))


def work_options(user, query='', current=None):
    """Шаблоны самостоятельных карточками (макет E_IssueIW): число номеров,
    исходный листок и история выдач. Не больше ISSUE_WORKS_LIMIT последних
    (у суперпользователя visible_to — все шаблоны); выбранный шаблон в
    списке всегда."""
    from independentworks.models import Work
    visible = Work.visible_to(user)
    works = list(_work_cards(visible.filter(title__icontains=query.strip())).order_by('-updated_at', '-pk')[:ISSUE_WORKS_LIMIT])
    if current is not None and current.pk not in {w.pk for w in works}:
        works = list(_work_cards(visible.filter(pk=current.pk))) + works
    return works


# --- Кабинет ученика ---

def _student_assignment(request, pk):
    return get_object_or_404(
        Assignment.objects.select_related('worksheet', 'worksheet__owner'),
        pk=pk, student=request.user)


def _assignment_rows(assignment, with_review=False, item_ids=None):
    """Строки листка для ученика/учителя: задачи с подпунктами и ответами,
    текстовые элементы — только для отображения."""
    qs = assignment.submissions.prefetch_related('photos', 'parts')
    if item_ids is not None:
        qs = qs.filter(task_id__in=assignment.worksheet.items.filter(pk__in=item_ids).values('task_id'))
    if with_review:
        qs = qs.prefetch_related('check_history')
    qs = qs.select_related('review') if with_review \
        else qs.prefetch_related('review')
    submissions = {s.task_id: s for s in qs}
    hidden = set(assignment.hidden_items.values_list('pk', flat=True))
    rows = []
    number = 0
    items = assignment.worksheet.ordered_items()
    numbers = {}
    if item_ids is not None:
        visible_ids = [pk for pk, task_id in items.values_list('pk', 'task_id') if task_id and pk not in hidden]
        numbers = {pk: n + 1 for n, pk in enumerate(visible_ids)}
        items = items.filter(pk__in=item_ids)
    for item in items:
        if item.pk in hidden:
            continue
        if item.task_id is None:
            rows.append({'item': item, 'task': None, 'number': None})
            continue
        number = numbers[item.pk] if item_ids is not None else number + 1
        if item_ids is not None and item.pk not in item_ids:
            continue
        submission = submissions.get(item.task_id)
        parts = {}
        if submission:
            parts = {p.subitem_id: p for p in submission.parts.all()}
        subitems = item.selected_subitems()
        task = item.task
        # Краткий ответ — по рабочей маске; полное решение сдаётся фото,
        # на доске или текстом, когда оба этих способа выключены.
        short_answer = task.short_answer_available(subitems)
        subrows = []
        for s in subitems:
            prefix = f'task{item.task_id}_sub{s.pk}'
            part = parts.get(s.pk)
            spec = s.mask_spec if short_answer and s.has_mask else None
            subrows.append({
                'subitem': s, 'part': part, 'prefix': prefix, 'spec': spec,
                'fragments': _mask_fragments(spec, part, prefix, with_review),
                'mask_reference': reference_text(spec) if spec else '',
            })
        prefix = f'task{item.task_id}'
        spec = task.mask_spec if short_answer and not subitems else None
        # «Отвечено» — есть текст на задаче/любом подпункте или фото;
        # только по prefetch-данным, без дополнительных запросов
        answered = bool(submission) and bool(
            submission.display_answer
            or any(sr['part'] and sr['part'].display_answer for sr in subrows)
            or submission.photos.all())
        review = getattr(submission, 'review', None) if submission else None
        attempt_history = []
        legacy_attempts = 0
        if with_review and submission:
            attempt_history = list(submission.check_history.all())[::-1]
            submission.check_attempts = max(submission.check_attempts,
                                            max((a.number for a in attempt_history), default=0))
            # Старые снимки не содержат фрагментов: заменяем только целые
            # токены за один проход, не обрабатывая результат замены повторно.
            for attempt in attempt_history:
                for target in attempt.snapshot.get('targets', []):
                    if target.get('fragments'):
                        continue
                    tokens = {}
                    for slot in target.get('slots', []):
                        value = slot.get('value', '')
                        if value:
                            shown = value if '$' in value or not (value[0].isdigit() or value.startswith(('\\', '-'))) else f'${value}$'
                            tokens['[' + value + ']'] = shown
                    if tokens:
                        target['readable_answer'] = re.sub('|'.join(re.escape(t) for t in tokens),
                            lambda match: tokens[match.group()], target.get('answer', ''))
            legacy_attempts = max(
                submission.check_attempts - len(attempt_history), 0)
        # Все выбранные подпункты (или задача целиком) сошлись с эталоном —
        # учителю подсказка «выполнено» по умолчанию. Частичный ответ
        # (верно только один из нескольких подпунктов) флажок не ставит.
        if subrows:
            auto_ok = all(
                sr['spec'] is not None
                and sr['part'] is not None
                and sr['part'].display_answer
                and sr['part'].auto_check == Submission.CHECK_OK
                for sr in subrows)
        else:
            auto_ok = bool(
                spec is not None and submission and submission.display_answer
                and submission.auto_check == Submission.CHECK_OK)
        rows.append({
            'item': item,
            'task': task,
            'number': number,
            'prefix': prefix,
            'submission': submission,
            'review': review,
            'answered': answered,
            'auto_ok': auto_ok,
            'short_answer': short_answer,
            'spec': spec,
            'fragments': _mask_fragments(spec, submission, prefix, with_review),
            'mask_reference': reference_text(spec) if spec else '',
            'has_solution': bool(task.effective_solution_latex) or any(
                sr['subitem'].effective_solution_latex for sr in subrows),
            'has_comment': bool(review and review.comment),
            'subrows': subrows,
            'attempt_history': attempt_history,
            'legacy_attempts': legacy_attempts,
        })
    # Холст: число страниц и версия слоя ученика — одним запросом, чтобы
    # шаблоны знали, есть ли что показывать, не загружая сам JSON
    from canvas.services import assignment_page_stats
    stats = assignment_page_stats(assignment)
    for row in rows:
        if row['task'] is not None:
            count, updated, answered = stats.get(row['task'].pk, (0, None, 0))
            row['canvas_pages'] = count
            row['canvas_answered'] = bool(answered)
            row['answered'] = row['answered'] or bool(answered)
            row['canvas_version'] = updated.isoformat() if updated else ''
    if with_review:
        _refresh_stale_checks(rows, for_teacher=True)
    from worksheets.block_presentation import decorate_block_rows
    return decorate_block_rows(rows)


def _mask_fragments(spec, obj, prefix, for_teacher):
    """Слоты маски для шаблона: с ответом ученика, если он есть, иначе пустые."""
    if spec is None:
        return None
    if obj is not None:
        return obj.mask_fragments(prefix, for_teacher=for_teacher)
    from .checks import render_fragments
    return render_fragments(spec, prefix, seed=prefix)


def _progress(rows):
    """Счётчики для сайдбара и подтверждения отправки."""
    task_rows = [r for r in rows if r['task'] is not None]
    done = sum(r['review'].credit for r in task_rows if r['review'])
    total = len(task_rows)
    return {
        'task_rows': task_rows,
        'task_count': total,
        'answered_count': sum(1 for r in task_rows if r['answered']),
        'unanswered_numbers': [
            r['number'] for r in task_rows if not r['answered']],
        'result': {'done': done, 'total': total,
                   'percent': round(100 * done / total) if total else 0},
    }


@student_required
def assignment_detail(request, pk):
    assignment = _student_assignment(request, pk)
    rows = _assignment_rows(assignment)
    show_checks = assignment.student_sees_checks
    _refresh_stale_checks(rows)
    editable = assignment.is_editable_by_student
    context = {
        'assignment': assignment,
        'rows': rows,
        'editable': editable,
        'show_checks': show_checks,
        # Кнопка «Проверить» — только когда ученик и так вправе видеть
        # результат до сдачи; в остальных режимах её нет вовсе
        'can_check': show_checks and editable,
        'can_upload': editable and assignment.allow_photos,
    }
    context.update(_progress(rows))
    return render(request, 'assignments/assignment_detail.html', context)


def _visible_task_item(assignment, task):
    """Элемент листка с этой задачей, видимый ученику, или 404.

    Скрытые через assignment.hidden_items задачи нельзя ни сохранять,
    ни снабжать фото — иначе обходится фильтр страницы задания.
    """
    hidden = assignment.hidden_items.values('pk')
    item = (assignment.worksheet.items
            .filter(task=task, deleted_at__isnull=True)
            .exclude(pk__in=hidden)
            .first())
    if item is None:
        raise Http404
    return item


def _get_or_create_submission(assignment, task_id):
    task = get_object_or_404(Task, pk=task_id)
    _visible_task_item(assignment, task)
    submission, _ = Submission.objects.get_or_create(
        assignment=assignment, task=task)
    return submission


def _answer_payload(owner, post, prefix, full_answer_only=False):
    """Что сохранить для задачи/подпункта ``owner``: слоты маски
    (``answer_json``) при рабочей маске или текст полного решения учителю.
    Пустой словарь означает, что сохранять нечего."""
    spec = None if full_answer_only else owner.mask_spec
    if spec is not None and spec.is_valid:
        from .checks import collect_values
        values = collect_values(post, prefix, spec)
        return ({'answer_json': values}, spec) if values else ({}, spec)
    field = f'{prefix}_solution'
    if field in post:
        # Отдельное имя не возвращает старый свободный ввод коротких ответов.
        # При переходе к полному решению прежние поля остаются в истории.
        return ({'answer_text': post[field].strip(), 'answer_json': {},
                 'answer_number': '', 'interval_low': '', 'interval_high': ''}, None)
    return {}, None


@transaction.atomic
def _persist_answers(assignment, post):
    """Записывает присланные поля ответов по всем видимым задачам.

    Единая точка для сохранения черновика, отправки на проверку и действий
    с фото: любой POST со страницы задания сначала сохраняет введённое,
    иначе ответы теряются при уходе со страницы. У задач с подпунктами —
    отдельный ответ на каждый подпункт (SubmissionPart), у остальных —
    ответ на задачу целиком. Сразу же сверяет записанное с эталоном
    (auto_check — учителю), а раскрытый ученику результат (check_revealed)
    сбрасывает при смене ответа: новый ответ — новая кнопка «Проверить».
    """
    from workaudit.services import lock_work
    assignment = lock_work(Assignment, assignment.pk)
    if not assignment.is_editable_by_student:
        raise PermissionDenied('Работа уже отправлена на проверку.')
    hidden = set(assignment.hidden_items.values_list('pk', flat=True))
    existing = {s.task_id: s for s in assignment.submissions.all()}

    def _apply(obj, task, fields, reference, spec):
        from workaudit.services import answer_snapshot, record_revision
        snapshot_before = answer_snapshot(obj)
        before = obj.display_answer
        previous = dict(obj.answer_json or {})
        if spec is None and fields['answer_text'] == obj.legacy_answer:
            # Общая форма присылает также неизменённый старый ответ.
            # Сохраняем его структуру, вердикт и историю до реальной правки.
            return
        if (spec is None and not fields['answer_text']
                and obj.has_mask_values and not obj.legacy_answer):
            # Пустое новое поле полного решения в общей форме не должно
            # стирать исторический короткий ответ до ввода доказательства.
            return
        for name, value in fields.items():
            if name == 'answer_json' and spec is not None:
                merged = dict(obj.answer_json or {})
                merged.update(value)
                value = merged
            setattr(obj, name, value)
        current = obj.answer_json or {}
        changed = obj.display_answer != before
        if spec is None:
            # Текст доказательства не сравнивается с эталоном и не получает
            # машинный вердикт. Флаг отличает новый ввод от старых ответов.
            obj.auto_check, obj.checked_at = '', None
            obj.check_json = {'_teacher_solution': True}
            obj.check_revealed = False
            obj.save(update_fields=[*fields, 'auto_check', 'check_json', 'checked_at',
                                    'check_revealed', 'updated_at'])
            record_revision(obj, snapshot_before)
            return
        # Автосохранение шлёт всю форму: слоты с прежним значением и свежей
        # сверкой не пересчитываем — формульный слот стоит дочернего процесса,
        # а всё это идёт под блокировкой задания.
        known = {}
        if obj.checked_at is not None and not obj.check_is_stale(task):
            known = {name: verdict for name, verdict in (obj.check_json or {}).items()
                     if not name.startswith('_')
                     and previous.get(name, '') == current.get(name, '')}
        if changed or (obj.checked_at is not None and obj.check_is_stale(task)):
            # Счётчик сбоев относился к прежнему ответу или эталону.
            from .checks.formulas import UNAVAILABLE_KEY, UNAVAILABLE_LIMIT
            if (obj.check_json or {}).get(UNAVAILABLE_KEY, 0) >= UNAVAILABLE_LIMIT:
                # unknown мог быть заглушкой для ещё не проверенной формулы.
                # После изменения ответа такие вердикты не переиспользуем.
                known = {}
            obj.check_json = {name: verdict for name, verdict in (obj.check_json or {}).items()
                              if not name.startswith('_')}
        obj.run_check(reference, spec=spec, known=known)
        if changed:
            obj.check_revealed = False
        if getattr(obj, 'check_unavailable', False) and (changed or obj.check_is_stale(task)):
            # Ответ изменился или эталон правили, а сверка временно не
            # состоялась: старый вердикт не относится к новому ответу или
            # эталону — «Проверить» не должно раскрыть его и списать попытку.
            # checked_at=None помечает сверку устаревшей, она повторится позже.
            obj.auto_check, obj.checked_at = '', None
            obj.check_json = {name: count for name, count in obj.check_json.items()
                              if name.startswith('_')}
        obj.save(update_fields=[*fields, 'auto_check', 'check_json', 'checked_at',
                                'check_revealed', 'updated_at'])
        record_revision(obj, snapshot_before)

    def _has_value(fields):
        return any(
            any(v.values()) if isinstance(v, dict) else v
            for v in fields.values())

    for item in assignment.worksheet.ordered_items():
        if item.task_id is None or item.pk in hidden:
            continue
        task = item.task
        prefix = f'task{task.pk}'
        subitems = item.selected_subitems()
        if subitems:
            part_fields = {
                s: _answer_payload(s, post, f'{prefix}_sub{s.pk}', task.full_answer_only)
                for s in subitems
            }
            part_fields = {s: fs for s, fs in part_fields.items() if fs[0]}
            if not part_fields:
                continue
            has_values = any(_has_value(f) for f, _ in part_fields.values())
            if not (has_values or task.pk in existing):
                continue
            submission = existing.get(task.pk)
            if submission is None:
                submission, _ = Submission.objects.get_or_create(
                    assignment=assignment, task=task)
                existing[task.pk] = submission
            for subitem, (fields, spec) in part_fields.items():
                part, _ = SubmissionPart.objects.get_or_create(
                    submission=submission, subitem=subitem)
                _apply(part, task, fields, subitem.effective_answer_latex, spec)
            continue
        fields, spec = _answer_payload(task, post, prefix, task.full_answer_only)
        if not fields:
            continue
        if _has_value(fields) or task.pk in existing:
            submission = existing.get(task.pk)
            if submission is None:
                submission, _ = Submission.objects.get_or_create(
                    assignment=assignment, task=task)
                existing[task.pk] = submission
            _apply(submission, task, fields, task.effective_answer_latex, spec)


def _refresh_stale_checks(rows, for_teacher=False):
    """Учителю показываем устаревшую сверку, ученику обновляем один ответ."""
    from .checks.formulas import without_worker_wait

    refreshed = False
    refreshed_obj = None
    for row in rows:
        task = row.get('task')
        submission = row.get('submission')
        if task is None or submission is None or task.full_answer_only:
            continue
        targets = [(sr, sr['part']) for sr in row['subrows']] \
            if row['subrows'] else [(row, submission)]
        for target, obj in targets:
            spec = target['spec']
            if (obj is None or spec is None or not spec.is_valid
                    or not obj.display_answer or not obj.check_is_stale(task)):
                continue
            # Исторический свободный ответ (текст без значений маски) по
            # маске не сверяется — run_check его пропускает, так что он не
            # устаревший и не должен занимать единственный слот бюджета.
            if not (obj.has_mask_values or not obj.legacy_answer):
                continue
            row['auto_ok'] = False
            if not for_teacher and not refreshed:
                previous = {key: getattr(obj, key) for key in (
                    'answer_json', 'updated_at', 'checked_at', 'check_json')}
                if obj.checked_at is not None:
                    obj.check_json = {}
                with without_worker_wait():
                    obj.run_check(spec=spec)
                if getattr(obj, 'check_unavailable', False):
                    obj.auto_check, obj.checked_at = '', None
                # За время вычисления ученик мог сохранить другой ответ.
                # В таком случае результат старого ввода не записываем.
                owner_filter = 'subitem__task__updated_at' if isinstance(obj, SubmissionPart) else 'task__updated_at'
                changed = type(obj).objects.filter(
                    pk=obj.pk, **previous, **{owner_filter: task.updated_at}).update(
                        auto_check=obj.auto_check, check_json=obj.check_json,
                        checked_at=obj.checked_at)
                if not changed:
                    obj.refresh_from_db()
                refreshed_obj = obj
                refreshed = True
            else:
                # Только представление: старые оценки и лимит сбоев в БД
                # не меняем при просмотре учителем или пропуске по бюджету.
                obj.auto_check, obj.check_json = '', {}
                obj.check_stale = True
            target['fragments'] = _mask_fragments(
                spec, obj, target['prefix'], for_teacher)
    return refreshed_obj


def _is_xhr(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _editable_or_deny(request, assignment):
    """Проверка «работу ещё можно менять» с JSON-ответом для автосохранения."""
    if assignment.is_editable_by_student:
        return None
    if _is_xhr(request):
        return JsonResponse(
            {'ok': False,
             'message': 'Работа уже отправлена — изменения не сохранены'},
            status=403)
    raise PermissionDenied('Работа уже отправлена на проверку.')


def _attempt_target(obj, *, kind, object_id, label):
    """Сериализуем проверенный ответ без эталона и пересчёта в будущем."""
    spec = obj.mask_spec
    slots = []
    complete = bool(obj.display_answer)
    if spec is not None and spec.is_valid:
        slots = [{
            'name': slot.name,
            'label': slot.label,
            'value': slot_display(
                slot, (obj.answer_json or {}).get(slot.name, '')),
            'result': (obj.check_json or {}).get(slot.name, ''),
        } for slot in spec.slots]
        complete = bool(slots) and all(slot['value'] for slot in slots)
    return {
        'kind': kind,
        'id': object_id,
        'label': label,
        'answer': obj.display_answer,
        'result': obj.auto_check,
        'complete': complete,
        'slots': slots,
        'fragments': _snapshot_fragments(obj.mask_fragments('history', for_teacher=True) or []),
    }


def _snapshot_fragments(fragments):
    """Фрагменты маски для снимка попытки: только показываемое, таблицы —
    со строками и ячейками."""
    out = []
    for fragment in fragments:
        if fragment.get('table'):
            out.append({'table': True, 'rows': [
                {'header': row['header'],
                 'cells': [_snapshot_fragments(cell) for cell in row['cells']]}
                for row in fragment['rows']]})
        else:
            out.append({k: v for k, v in fragment.items() if k in ('text', 'display', 'kind')})
    return out


def _attempt_snapshot(submission, task, subitems, only_subitem=None):
    """Снимок задачи или отдельно проверяемого подпункта."""
    if subitems:
        parts = {part.subitem_id: part for part in submission.parts.all()}
        targets = []
        for index, subitem in enumerate(subitems, start=1):
            if only_subitem is not None and subitem.pk != only_subitem.pk:
                continue
            part = parts.get(subitem.pk)
            if part is None:
                part = SubmissionPart(
                    submission=submission, subitem=subitem)
            targets.append(_attempt_target(
                part, kind='subitem', object_id=subitem.pk,
                label=f'Подпункт {index}'))
    else:
        targets = [_attempt_target(
            submission, kind='task', object_id=task.pk, label='Ответ')]

    results = [target['result'] for target in targets]
    if Submission.CHECK_WRONG in results:
        result = SubmissionCheckAttempt.RESULT_WRONG
    elif not all(target['complete'] for target in targets):
        result = SubmissionCheckAttempt.RESULT_INCOMPLETE
    elif Submission.CHECK_UNKNOWN in results or not all(results):
        result = SubmissionCheckAttempt.RESULT_UNKNOWN
    else:
        result = SubmissionCheckAttempt.RESULT_OK
    return result, {'task_id': task.pk, 'targets': targets}


@student_required
@require_POST
def save_answers(request, pk):
    """Сохраняет все текстовые/числовые ответы одной формой.

    Для fetch-автосохранения (X-Requested-With) отвечает JSON, как
    конструктор листка; обычная отправка формы — redirect с сообщением.
    """
    assignment = _student_assignment(request, pk)
    denied = _editable_or_deny(request, assignment)
    if denied:
        return denied
    _persist_answers(assignment, request.POST)
    if _is_xhr(request):
        # Результат сверки в ответ автосохранения не попадает ни в одном
        # режиме: ученик узнаёт его только кнопкой «Проверить»
        return JsonResponse({'ok': True, 'message': 'Сохранено ✓'})
    messages.success(request, 'Ответы сохранены (черновик).')
    return redirect('assignment_detail', pk=pk)


@student_required
@require_POST
def check_task(request, pk, task_id):
    """Кнопка «Проверить» у задачи: раскрыть ученику результат сверки.

    Сначала сохраняет всю форму (кнопка шлёт её целиком), затем помечает
    ответ задачи либо выбранного подпункта как раскрытый и считает нажатие.
    Доступно только в режимах, где ученик вправе видеть результат до
    сдачи; для fetch — JSON «префикс → результат», иначе redirect к задаче.
    """
    assignment = _student_assignment(request, pk)
    denied = _editable_or_deny(request, assignment)
    if denied:
        return denied
    if not assignment.student_sees_checks:
        raise PermissionDenied('Результат сверки в этом задании не показывается.')
    _persist_answers(assignment, request.POST)
    task = get_object_or_404(Task, pk=task_id)
    item = _visible_task_item(assignment, task)
    subitems = item.selected_subitems()
    selected_subitem = None
    selected_subitem_id = request.POST.get('check_subitem')
    if selected_subitem_id:
        try:
            selected_subitem_id = int(selected_subitem_id)
        except (TypeError, ValueError):
            raise Http404
        selected_subitem = next(
            (subitem for subitem in subitems
             if subitem.pk == selected_subitem_id), None)
        if selected_subitem is None:
            raise Http404
    if not task.short_answer_available(subitems):
        # Кнопка на странице отключена; прямой запрос — без раскрытия и попытки
        message = ('Эта задача только с развёрнутым ответом — решение проверит учитель'
                   if task.full_answer_only else
                   'У этой задачи нет маски ответа — решение проверит учитель')
        if _is_xhr(request):
            return JsonResponse({'ok': False, 'message': message, 'checks': {}},
                                status=400)
        messages.info(request, message)
        return redirect(f"{reverse('assignment_detail', args=[pk])}"
                        f"#task-{_visible_task_number(assignment, item)}")
    submission, _ = Submission.objects.get_or_create(
        assignment=assignment, task=task)

    with transaction.atomic():
        submission = (Submission.objects.select_for_update()
                      .prefetch_related('parts').get(pk=submission.pk))

        unavailable = []
        teacher_solutions = []

        def _reveal(obj, prefix):
            """Раскрыть результат: итог по полю и по слотам маски."""
            if (obj.check_json or {}).get('_teacher_solution'):
                teacher_solutions.append(prefix)
                return
            if not obj.auto_check and '_unavailable' in (obj.check_json or {}):
                # Сверка не состоялась (вычислитель временно недоступен):
                # нечего раскрывать и не за что списывать попытку.
                unavailable.append(prefix)
                return
            obj.check_revealed = True
            obj.save(update_fields=['check_revealed'])
            checks[prefix] = obj.auto_check
            for slot, status in (obj.check_json or {}).items():
                if not slot.startswith('_'):
                    checks[f'{prefix}_{slot}'] = status

        checks = {}
        if subitems:
            parts = {p.subitem_id: p for p in submission.parts.all()}
            checked_subitems = [selected_subitem] if selected_subitem else subitems
            for subitem in checked_subitems:
                part = parts.get(subitem.pk)
                if part is None or not part.display_answer:
                    continue
                _reveal(part, f'task{task.pk}_sub{subitem.pk}')
        elif submission.display_answer:
            _reveal(submission, f'task{task.pk}')
        if checks:
            result, snapshot = _attempt_snapshot(
                submission, task, subitems, only_subitem=selected_subitem)
            latest_number = submission.check_history.order_by('-number').values_list('number', flat=True).first() or 0
            number = max(submission.check_attempts, latest_number) + 1
            SubmissionCheckAttempt.objects.create(
                submission=submission, number=number,
                result=result, snapshot=snapshot)
            submission.check_attempts = number
            submission.save(update_fields=['check_attempts'])
            message = 'Проверено'
        elif unavailable:
            message = 'Проверка временно недоступна — попробуйте ещё раз через минуту'
        elif teacher_solutions:
            message = 'Развёрнутое решение проверит учитель'
        else:
            message = 'Сначала введите ответ'

    if _is_xhr(request):
        return JsonResponse({'ok': not (unavailable and not checks),
                             'message': message, 'checks': checks})
    messages.info(request, message)
    number = _visible_task_number(assignment, item)
    return redirect(f"{reverse('assignment_detail', args=[pk])}#task-{number}")


def _visible_task_number(assignment, item):
    """Номер задачи на странице ученика (без скрытых элементов)."""
    hidden = set(assignment.hidden_items.values_list('pk', flat=True))
    number = 0
    for other in assignment.worksheet.ordered_items():
        if other.task_id is None or other.pk in hidden:
            continue
        number += 1
        if other.pk == item.pk:
            return number
    return number


@student_required
@require_POST
def upload_photo(request, pk, task_id):
    assignment = _student_assignment(request, pk)
    if not assignment.is_editable_by_student:
        raise PermissionDenied('Работа уже отправлена на проверку.')
    if not assignment.allow_photos:
        raise PermissionDenied('Учитель не принимает фото решений в этом задании.')
    # Несохранённый текст из формы ответов не должен пропасть из-за фото
    _persist_answers(assignment, request.POST)
    submission = _get_or_create_submission(assignment, task_id)

    from django.conf import settings
    files = request.FILES.getlist('photos')
    existing = submission.photos.count()
    max_count = settings.SUBMISSION_PHOTO_MAX_COUNT
    max_bytes = settings.SUBMISSION_PHOTO_MAX_SIZE_MB * 1024 * 1024
    added = 0
    for f in files:
        if existing + added >= max_count:
            messages.warning(
                request, f'Не больше {max_count} фото на задачу.')
            break
        if f.size > max_bytes:
            messages.warning(
                request,
                f'Файл {f.name} больше {settings.SUBMISSION_PHOTO_MAX_SIZE_MB} МБ — пропущен.')
            continue
        try:
            SubmissionPhoto.objects.create(submission=submission, image=f)
            added += 1
        except Exception:
            messages.warning(
                request,
                f'Файл {f.name} не похож на изображение (jpeg/png/webp) — пропущен.')
    if added:
        messages.success(request, f'Загружено фото: {added}.')
    return redirect('assignment_detail', pk=pk)


@student_required
@require_POST
def delete_photo(request, pk, photo_id):
    assignment = _student_assignment(request, pk)
    if not assignment.is_editable_by_student:
        raise PermissionDenied('Работа уже отправлена на проверку.')
    _persist_answers(assignment, request.POST)
    photo = get_object_or_404(
        SubmissionPhoto, pk=photo_id, submission__assignment=assignment)
    photo.image.delete(save=False)
    photo.delete()
    messages.success(request, 'Фото удалено.')
    return redirect('assignment_detail', pk=pk)


@student_required
@require_POST
def submit_assignment(request, pk):
    assignment = _student_assignment(request, pk)
    if not assignment.is_editable_by_student:
        raise PermissionDenied('Работа уже отправлена на проверку.')
    # Кнопка «Отправить» шлёт ту же форму, что и «Сохранить черновик»:
    # сначала записываем введённое, иначе учитель увидит пустую работу
    with transaction.atomic():
        assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
        if not assignment.is_editable_by_student:
            raise PermissionDenied('Работа уже отправлена на проверку.')
        _persist_answers(assignment, request.POST)
        # Строки-ответы для видимых задач: скрытые не создаём
        hidden = set(assignment.hidden_items.values_list('pk', flat=True))
        for item in assignment.worksheet.ordered_items():
            if item.task_id is None or item.pk in hidden:
                continue
            Submission.objects.get_or_create(
                assignment=assignment, task=item.task)
        assignment.status = Assignment.STATUS_SUBMITTED
        assignment.submitted_at = timezone.now()
        assignment.save()
        # Страницы холста ученик больше не правит — после возврата
        # продолжит на новой; учитель пишет пометки поверх этих
        from canvas.services import lock_assignment_pages
        lock_assignment_pages(assignment, assignment.submitted_at)
    messages.success(request, 'Работа отправлена на проверку.')
    return redirect('assignment_detail', pk=pk)


# --- Проверка (учитель) ---

def _teacher_assignment(request, pk):
    return get_object_or_404(
        Assignment.visible_to(request.user).select_related(
            'worksheet', 'worksheet__owner', 'student'), pk=pk)


def _pending_review_queue(teacher, owner_id=''):
    queue = (Assignment.visible_to(teacher)
            .filter(status=Assignment.STATUS_SUBMITTED)
            .select_related('worksheet', 'student')
            .order_by('submitted_at', 'pk'))
    if teacher.is_superuser and str(owner_id).isdigit():
        queue = queue.filter(worksheet__owner_id=owner_id)
    return queue


def _review_queue_state(teacher, assignment, owner_id=''):
    """Размер очереди, позиция текущей работы и следующая после неё."""
    pending = list(_pending_review_queue(teacher, owner_id))
    position = None
    next_pending = None
    for index, item in enumerate(pending):
        if item.pk == assignment.pk:
            position = index + 1
            if index + 1 < len(pending):
                next_pending = pending[index + 1]
            break
    if position is None and pending:
        next_pending = pending[0]
    return len(pending), position, next_pending


@teacher_required
def review_assignment(request, pk):
    assignment = _teacher_assignment(request, pk)
    rows = _assignment_rows(assignment, with_review=True)
    owner_id = request.GET.get('owner', '').strip()
    if not request.user.is_superuser or not owner_id.isdigit():
        owner_id = ''
    queue_total, queue_position, next_pending = _review_queue_state(
        request.user, assignment, owner_id)
    context = {
        'assignment': assignment,
        'rows': rows,
        'queue_total': queue_total,
        'queue_position': queue_position,
        'next_pending': next_pending,
        'owner_filter': owner_id,
        # Расшифровка шкалы — подсказкой на кнопках, как в «Проверке по задачам»
        'grade_choices': [(value, f'{label}, {round(100 * Review.CREDITS.get(value, 0))}%', symbol)
                          for value, label, symbol in Review.grade_options()],
        'has_stale_checks': any(
            getattr(obj, 'check_stale', False) for row in rows
            for obj in [row.get('submission'), *[sr['part'] for sr in row.get('subrows', [])]]),
    }
    context.update(_progress(rows))
    return render(request, 'assignments/review.html', context)


@teacher_required
@require_POST
def refresh_assignment_check(request, pk):
    """По явному действию учителя обновить один ответ, даже в скрытом режиме."""
    assignment = _teacher_assignment(request, pk)
    obj = _refresh_stale_checks(_assignment_rows(assignment))
    if obj is None:
        messages.info(request, 'Нет ответов, требующих обновления сверки.')
    elif obj.checked_at is None:
        messages.info(request, 'Сверка временно недоступна. Повторите позже.')
    else:
        messages.success(request, 'Сверка одного ответа обновлена.')
    return redirect('review_assignment', pk=pk)


@teacher_required
@require_POST
@transaction.atomic
def save_review(request, pk):
    assignment = _teacher_assignment(request, pk)
    assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
    action = request.POST.get('action', 'save')
    owner_id = request.POST.get('owner', '').strip()
    if not request.user.is_superuser or not owner_id.isdigit():
        owner_id = ''
    _, _, next_pending = _review_queue_state(
        request.user, assignment, owner_id)

    def review_url(target):
        url = reverse('review_assignment', args=[target.pk])
        return f'{url}?owner={owner_id}' if owner_id else url

    list_url = reverse('assignment_list')
    if owner_id:
        list_url = f'{list_url}?owner={owner_id}'

    hidden_item_ids = set(assignment.hidden_items.values_list('pk', flat=True))
    visible_task_ids = set(
        assignment.worksheet.items.filter(task__isnull=False, deleted_at__isnull=True)
        .exclude(pk__in=hidden_item_ids)
        .values_list('task_id', flat=True))
    if 'grade_interface' in request.POST:
        for task_id in visible_task_ids:
            key = f'task{task_id}_comment'
            if key in request.POST and request.POST[key].strip():
                Submission.objects.get_or_create(assignment=assignment, task_id=task_id)
    for submission in assignment.submissions.all():
        # Пропускаем только если у задачи нет ни одного видимого элемента
        if submission.task_id not in visible_task_ids:
            continue
        prefix = f'sub{submission.pk}'
        # Полей нет в POST — задачу скрыли или убрали из формы: отзыв не
        # трогаем. Чекбокс в POST не приходит, когда снят, поэтому признак
        # присутствия строки — поле комментария
        comment_key = f'task{submission.task_id}_comment' if f'task{submission.task_id}_comment' in request.POST else f'{prefix}_comment'
        if comment_key not in request.POST:
            continue
        existing = getattr(submission, 'review', None)
        done = existing.done if 'grade_interface' in request.POST and existing else f'{prefix}_done' in request.POST
        comment = request.POST.get(comment_key, '').strip()
        # Строка есть в форме — сохраняем явное done=False, даже без
        # комментария. Иначе снятие автофлажка удаляет Review, и при
        # следующем открытии auto_ok снова включит «Выполнено».
        Review.objects.update_or_create(
            submission=submission,
            defaults={
                'done': done,
                'grade': (existing.grade if existing else '') if 'grade_interface' in request.POST else ('+' if done else '-'),
                'comment': comment,
                'reviewer': request.user,
            })

    if action in ('complete', 'complete_next'):
        assignment.status = Assignment.STATUS_REVIEWED
        assignment.reviewed_at = timezone.now()
        assignment.save()
        messages.success(request, 'Проверка завершена, ученик увидит результаты.')
        if action == 'complete_next' and next_pending:
            return redirect(review_url(next_pending))
        return redirect(list_url)
    if action in ('return', 'return_next'):
        assignment.status = Assignment.STATUS_RETURNED
        assignment.save()
        messages.success(request, 'Работа возвращена ученику на доработку.')
        if action == 'return_next' and next_pending:
            return redirect(review_url(next_pending))
        return redirect(list_url)
    messages.success(request, 'Проверка сохранена (черновик).')
    return redirect(review_url(assignment))


# --- Раздача фото решений (приватные файлы) ---

def photo_file(request, photo_id):
    """Фото решения видят только сам ученик и его учитель (владелец листка)."""
    if not request.user.is_authenticated:
        raise PermissionDenied
    photo = get_object_or_404(
        SubmissionPhoto.objects.select_related(
            'submission__assignment__worksheet'),
        pk=photo_id)
    assignment = photo.submission.assignment
    allowed = (request.user.pk == assignment.student_id
               or request.user.pk == assignment.worksheet.owner_id
               or request.user.is_superuser)
    if not allowed:
        raise PermissionDenied
    return FileResponse(photo.image.open('rb'), content_type='image/jpeg')
