"""Интерфейсы самостоятельных с проверкой прав на каждом маршруте."""
import io
from datetime import datetime
import json
import re
import uuid
from functools import wraps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Max
from django.http import FileResponse, Http404, JsonResponse, HttpResponse, HttpResponseNotModified
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from assignments.checks import parse_mask, collect_values, render_fragments
from assignments.models import Review, SubmissionPhoto
from accounts.decorators import get_role, teacher_required
from accounts.models import Profile
from accounts.permissions import catalog_tasks, visible_tasks
from livefile import etags
from problems.models import Task, TaskSubitem
from worksheets.models import Worksheet, Collection
from workaudit.services import whole_copies
from .forms import WorkForm, RunForm
from .models import Work, Position, Candidate, Family, Run, Attempt, Answer, Photo, Asset, Point
from . import services as svc
from . import devices


def enabled(view):
    @wraps(view)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not settings.INDEPENDENT_WORKS_ENABLED:
            raise Http404
        try:
            response = view(request, *args, **kwargs)
        except svc.WorkError as error:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                response = JsonResponse({'ok': False, 'message': str(error)}, status=error.status)
            else:
                response = render(request, 'independentworks/error.html', {'error': str(error)}, status=error.status)
        response['Cache-Control'] = 'no-store, private'
        return response
    return wrapped


def preparation_query(request):
    params = request.GET.copy()
    for key in list(params):
        if key not in ('resume', 'parent', 'kind'):
            params.pop(key)
    return params.urlencode()


def teacher_run(request, pk):
    return get_object_or_404(Run.objects.select_related('work', 'parent'), pk=pk, work__in=Work.visible_to(request.user))


def own_attempt(request, pk, teacher=False):
    qs = Attempt.objects.select_related('run', 'variant', 'root', 'parent', 'device').prefetch_related(
        'variant__points__assets', 'answers__photos', 'answers__check_history')
    if teacher:
        qs = qs.filter(run__work__in=Work.visible_to(request.user))
    else:
        qs = qs.filter(student=request.user)
    return get_object_or_404(qs, pk=pk, run__issued_at__isnull=False)


@enabled
def catalog(request):
    if get_role(request.user) != 'teacher':
        return redirect(reverse('dashboard') + '?kind=independent')
    # Раздел — про шаблоны и черновики выдачи (ревизия 03.11, Z2); выданные
    # самостоятельные — в «Заданиях» с фильтром, ссылкой из шапки.
    from django.core.paginator import Paginator
    from assignments.views import _work_cards
    q = request.GET.get('q', '').strip()
    drafts = (Run.objects
              .filter(work__in=Work.visible_to(request.user),
                      issued_at__isnull=True, superseded_at__isnull=True)
              .select_related('owner', 'work', 'parent')
              .order_by('-created_at', '-pk'))
    works = _work_cards(Work.visible_to(request.user)).select_related('owner')
    if q:
        drafts = drafts.filter(title__icontains=q)
        works = works.filter(title__icontains=q)
    page = Paginator(works.order_by('-updated_at', '-pk'), 30).get_page(request.GET.get('page'))
    issued = Run.objects.filter(work__in=Work.visible_to(request.user), issued_at__isnull=False).exists()
    return render(request, 'independentworks/catalog.html', {
        'draft_runs': list(drafts), 'page': page, 'q': q, 'has_issued': issued})


@enabled
@teacher_required
def create(request):
    form = WorkForm(request.POST or None, initial={'title': request.GET.get('title', '')})
    sheets = Worksheet.visible_to(request.user).order_by('-updated_at')
    # Опубликованные подборки — всем учителям, неопубликованные — автору
    # (как на странице подборки: «Самостоятельная по образцу» ведёт сюда)
    collections = Collection.objects.select_related('worksheet').order_by('source_id', 'order')
    if not request.user.is_superuser:
        collections = collections.filter(Q(is_published=True) | Q(worksheet__owner=request.user))
    selected_sheet = request.GET.get('worksheet', '')
    if request.method == 'POST' and form.is_valid():
        from .preparation import is_ziv_collection, ziv_rows, selection_fingerprint, from_worksheet
        sheet_id = request.POST.get('worksheet')
        collection_id = request.POST.get('collection')
        source_mode = request.POST.get('source_mode')
        if source_mode == 'blank':
            sheet_id = collection_id = None
        elif source_mode == 'sheet':
            collection_id = None
            if not sheet_id:
                raise svc.WorkError('Выберите исходный листок.')
        elif source_mode == 'collection':
            sheet_id = None
            if not collection_id:
                raise svc.WorkError('Выберите подборку.')
        elif source_mode:
            raise svc.WorkError('Неизвестный источник шаблона.')
        sheet = get_object_or_404(sheets, pk=sheet_id) if sheet_id else None
        rows = None
        if collection_id:
            collection = get_object_or_404(collections, pk=collection_id)
            sheet = collection.worksheet
            if is_ziv_collection(collection):
                try:
                    pair = int(request.POST.get('pair', '1'))
                except ValueError:
                    raise svc.WorkError('Выберите пару вариантов.')
                rows = ziv_rows(collection, pair)
                fingerprint = selection_fingerprint(rows)
                if not rows:
                    raise svc.WorkError('В выбранной паре нет импортированных задач.')
                if request.POST.get('selection') != fingerprint:
                    return render(request, 'independentworks/source_preview.html', {
                        'form': form, 'collection': collection, 'pair': pair,
                        'source_rows': rows, 'selection': fingerprint})
        work = from_worksheet(sheet, request.user, form.cleaned_data['title'], rows)
        return redirect('independentworks:edit', pk=work.pk)
    return render(request, 'independentworks/create.html', {'form': form, 'worksheets': sheets[:150], 'collections': collections, 'selected_sheet': request.POST.get('worksheet', selected_sheet), 'selected_collection': request.POST.get('collection', request.GET.get('collection', '')), 'selected_pair': request.POST.get('pair', request.GET.get('pair', '1')), 'source_mode': request.POST.get('source_mode', request.GET.get('source_mode', 'sheet' if selected_sheet else 'blank'))})


@enabled
@teacher_required
@require_POST
def create_from_worksheet(request, pk):
    """Создаёт независимый шаблон прямо из открытого листка."""
    from .preparation import from_worksheet
    sheet = get_object_or_404(Worksheet.visible_to(request.user), pk=pk)
    work = from_worksheet(sheet, request.user, sheet.title)
    return redirect('independentworks:edit', pk=work.pk)


@enabled
@teacher_required
def edit(request, pk):
    work = get_object_or_404(Work.visible_to(request.user), pk=pk)
    if request.method == 'POST':
        # Правка заголовка на месте (builder.js) шлёт только title: поле
        # с именем action заслонило бы form.action у автосохранения
        action = request.POST.get('action') or ('title' if 'title' in request.POST else None)
        with transaction.atomic():
            work = Work.objects.select_for_update().get(pk=pk)
            if action == 'title':
                form = WorkForm(request.POST, instance=work)
                if not form.is_valid():
                    raise svc.WorkError('Введите название до 190 символов.')
                form.save()
            elif action == 'add':
                order = (work.positions.aggregate(n=Max('order'))['n'] or 0) + 1
                new_position = Position.objects.create(work=work, order=order, text=request.POST.get('text', ''))
            elif action == 'remove':
                get_object_or_404(work.positions, pk=request.POST.get('position')).delete()
            elif action == 'candidate_remove':
                candidate = get_object_or_404(Candidate, pk=request.POST.get('candidate'), position__work=work)
                position = candidate.position
                candidate.delete()
                position.mismatch_confirmed = False
                position.save()
            elif action == 'confirm':
                position = get_object_or_404(work.positions, pk=request.POST.get('position'))
                position.mismatch_confirmed = True
                position.confirmed_composition = svc.composition(position)
                position.save()
            elif action == 'text':
                position = get_object_or_404(work.positions, pk=request.POST.get('position'))
                position.text = request.POST.get('text', '')
                position.save(update_fields=['text'])
            elif action == 'move':
                positions = list(work.positions.all())
                position = get_object_or_404(work.positions, pk=request.POST.get('position'))
                index = next(i for i, p in enumerate(positions) if p.pk == position.pk)
                target = index + (-1 if request.POST.get('direction') == 'up' else 1)
                if 0 <= target < len(positions):
                    positions[index], positions[target] = positions[target], positions[index]
                    for i, p in enumerate(positions, 1):
                        p.order = i
                        p.save(update_fields=['order'])
            else:
                raise svc.WorkError('Неизвестное действие.')
            work.save(update_fields=['updated_at'])
        if action == 'title' and request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            # Заголовок правится на месте (builder.js), подтверждение — тостом
            return JsonResponse({'ok': True, 'message': 'Название сохранено'})
        messages.success(request, 'Сохранено')
        if action == 'add':
            params = request.GET.copy()
            params['position'] = new_position.pk
            return redirect(reverse('independentworks:edit', args=[work.pk]) + '?' + params.urlencode())
        return redirect(request.get_full_path())
    positions = list(work.positions.prefetch_related('candidates__task__subitems', 'candidates__task__images'))
    # Номера, только что добавленные из корзины (подсветка .iw-new): id
    # лежат в сессии до первого показа, URL без параметра — после POST и
    # перезагрузки подсветка не повторяется.
    new_ids = set(request.session.pop(f'iw_new_positions_{work.pk}', None) or [])
    number = 0
    for p in positions:
        p.is_new = p.pk in new_ids
        p.rows = list(p.candidates.all())
        if p.rows or not p.text:
            number += 1
        p.number = number
        p.mismatch = len({len(svc.selected(c)) or 1 for c in p.rows}) > 1
        p.mismatch_confirmed = p.mismatch_confirmed and p.confirmed_composition == svc.composition(p)
        for candidate in p.rows:
            candidate.selected = svc.selected(candidate)
            candidate.point_count = len(candidate.selected) or 1
            candidate.mask_count = 0 if candidate.task.full_answer_only else sum(o.has_mask for o in (candidate.selected or [candidate.task]))
        counts = sorted({c.point_count for c in p.rows})
        p.point_summary = ' / '.join(str(n) for n in counts) or '—'
        p.needs_manual = any(c.mask_count < c.point_count for c in p.rows)
    # Подпункт, занятый другим кандидатом той же задачи, отметить нельзя.
    rows = [c for p in positions for c in p.rows]
    for candidate in rows:
        candidate.taken_parts = {i for c in rows if c.task_id == candidate.task_id and c.pk != candidate.pk
                                 for i in c.subitem_ids}
    selected = next((p for p in positions if str(p.pk) == request.GET.get('position')), positions[0] if positions else None)
    from . import compact
    compact.decorate(positions)
    return render(request, 'independentworks/edit.html', {'work': work, 'positions': positions, 'selected_position': selected, 'preparation_query': preparation_query(request),
                                                          'source_url': _source_url(request, work),
                                                          'similar_hints': compact.similar_hints(positions), 'undo': compact.pending_undo(request, work)})


def _source_url(request, work):
    """Ссылка «На основе …»: подборка — на её страницу, свой листок — в
    конструктор; чужой листок без подборки — без ссылки (конструктор 404)."""
    if not work.source_worksheet_id:
        return ''
    from worksheets.models import Collection
    collection = Collection.objects.filter(worksheet_id=work.source_worksheet_id).first()
    if collection:
        return reverse('collection_detail', args=[collection.pk])
    if Worksheet.visible_to(request.user).filter(pk=work.source_worksheet_id).exists():
        return reverse('worksheet_detail', args=[work.source_worksheet_id])
    return ''


def _ids(value, message='Некорректный номер.'):
    try:
        return [int(v) for v in str(value or '').split(',') if v.strip()]
    except ValueError:
        raise svc.WorkError(message)


@enabled
@teacher_required
@require_POST
def move_candidate(request, pk):
    """Компактный вид: плашку отпустили на другой номер или между номерами."""
    from . import compact
    work = get_object_or_404(Work.visible_to(request.user), pk=pk)
    candidate = (_ids(request.POST.get('candidate')) or [None])[0]
    target = (_ids(request.POST.get('target')) or [None])[0]
    before = (_ids(request.POST.get('before')) or [None])[0]
    if candidate is None or (target is None and 'before' not in request.POST):
        raise svc.WorkError('Укажите задачу и место переноса.')
    result = compact.move_candidate(work, candidate, target_id=target, before_id=before)
    if result is None:
        return JsonResponse({'ok': True, 'changed': False})
    state, after, message = result
    compact.remember(request, work, state, after, message)
    return JsonResponse({'ok': True, 'changed': True, 'message': message})


@enabled
@teacher_required
@require_POST
def candidate_parts(request, pk):
    """Подробный вид: оставить отмеченные подпункты или разделить их на кандидатов."""
    from . import compact
    work = get_object_or_404(Work.visible_to(request.user), pk=pk)
    candidate = (_ids(request.POST.get('candidate')) or [None])[0]
    if candidate is None:
        raise svc.WorkError('Укажите задачу.')
    parts = _ids(','.join(request.POST.getlist('parts')), 'Неверный подпункт.')
    action = compact.split_candidate if request.POST.get('mode') == 'split' else compact.set_parts
    message = action(work, candidate, parts)
    messages.success(request, message)
    return JsonResponse({'ok': True, 'message': message})


@enabled
@teacher_required
@require_POST
def merge_positions(request, pk):
    """Выбранные номера — в один (номер первого по порядку сохраняется)."""
    from . import compact
    work = get_object_or_404(Work.visible_to(request.user), pk=pk)
    state, after, message = compact.merge_positions(work, _ids(request.POST.get('ids')))
    compact.remember(request, work, state, after, message)
    return JsonResponse({'ok': True, 'changed': True, 'message': message})


@enabled
@teacher_required
@require_POST
def undo_compact(request, pk):
    """Отмена последнего переноса или объединения из тоста."""
    from . import compact
    work = get_object_or_404(Work.visible_to(request.user), pk=pk)
    compact.undo(request, work, request.POST.get('token', ''))
    messages.success(request, 'Отменено')
    return JsonResponse({'ok': True, 'message': 'Отменено'})


@enabled
@teacher_required
@require_POST
def reorder(request, pk):
    """Тот же контракт порядка, что у конструктора листка; только свои номера."""
    get_object_or_404(Work.visible_to(request.user), pk=pk)
    try:
        order = [int(value) for value in request.POST.get('order', '').split(',') if value]
    except ValueError:
        raise svc.WorkError('Некорректный порядок номеров.')
    with transaction.atomic():
        work = Work.objects.select_for_update().get(pk=pk)
        positions = {p.pk: p for p in work.positions.all()}
        if len(order) != len(positions) or set(order) != set(positions):
            raise svc.WorkError('Состав изменился. Обновите страницу и повторите перетаскивание.')
        for number, position_id in enumerate(order, 1):
            positions[position_id].order = number
        Position.objects.bulk_update(list(positions.values()), ['order'])
        work.save(update_fields=['updated_at'])
    return JsonResponse({'ok': True})


@enabled
@teacher_required
@require_POST
def copy_work(request, pk):
    old = get_object_or_404(Work.visible_to(request.user), pk=pk)
    with transaction.atomic():
        work = Work.objects.create(owner=request.user, title=(old.title + ' (копия)')[:190], source_worksheet=old.source_worksheet)
        for p in old.positions.prefetch_related('candidates'):
            new = Position.objects.create(work=work, order=p.order, text=p.text)
            for c in p.candidates.all():
                Candidate.objects.create(position=new, task=c.task, subitem_ids=c.subitem_ids)
    return redirect('independentworks:edit', pk=work.pk)


@enabled
@teacher_required
def candidate_masks(request, pk):
    from types import SimpleNamespace
    from problems.editor import mask_data
    candidate = get_object_or_404(Candidate.objects.select_related('task'), pk=pk,
        position__work__in=Work.visible_to(request.user))
    selected = SimpleNamespace(pk=candidate.pk, selected_subitems=lambda: svc.selected(candidate))
    return JsonResponse({'answers': mask_data(candidate.task, selected, include_preview=True)})


@enabled
@teacher_required
def picker_masks(request, pk, task_id):
    """Общий редактор масок с областью выбранного кандидата."""
    from types import SimpleNamespace
    from problems.editor import manage
    position = get_object_or_404(Position, pk=pk, work__in=Work.visible_to(request.user))
    # Маски общей задачи приглашённый не меняет: manage ответит 403.
    task = get_object_or_404(visible_tasks(request.user), pk=task_id)
    if task.variant_of_id and not position.candidates.filter(task=task).exists():
        raise Http404
    candidate_id = request.GET.get('candidate')
    candidate = get_object_or_404(position.candidates, pk=candidate_id, task=task) if candidate_id else None
    area = request.GET.get('area', 'pool')
    if area not in ('pool', 'recommended', 'topic', 'catalog'):
        raise Http404
    selection = SimpleNamespace(pk=f'pick_{position.pk}_{area}',
        selected_subitems=lambda: svc.selected(candidate) if candidate else task.subitems.all())
    return manage(request, task_id, mask_selection=selection)


@enabled
@teacher_required
def pick(request, pk):
    position = get_object_or_404(Position, pk=pk, work__in=Work.visible_to(request.user))
    if request.method == 'POST' and request.POST.get('action') == 'candidate_remove':
        with transaction.atomic():
            work = Work.objects.select_for_update().get(pk=position.work_id)
            candidate = get_object_or_404(position.candidates, pk=request.POST.get('candidate'))
            candidate.delete()
            position.mismatch_confirmed = False
            position.save(update_fields=['mismatch_confirmed'])
            work.save(update_fields=['updated_at'])
        messages.success(request, 'Кандидат удалён')
        return redirect(request.get_full_path())
    base = position.candidates.select_related('task').first()
    from problems.views import filter_tasks
    from problems.rubricator import taxonomy_page_context, filter_state_from_params
    query = request.GET.get('q', '')
    tasks = filter_tasks(request.GET, request.user).prefetch_related('analog_families', 'familymember_set__family')
    recommended = tasks.none()
    same_topic = tasks.none()
    topic_names = []
    position.number = position.work.positions.filter(order__lte=position.order).filter(Q(text='') | Q(candidates__isnull=False)).distinct().count()
    if base:
        family_ids = set(base.task.analog_families.values_list('pk', flat=True))
        if base.task.variant_of_id:
            family_ids.update(base.task.variant_of.analog_families.values_list('pk', flat=True))
        # Чужая личная задача не попадает в рекомендации, даже из общей семьи аналогов.
        recommended = catalog_tasks(request.user).filter(analog_families__in=family_ids).exclude(pk=base.task_id).distinct().prefetch_related('subitems', 'images', 'familymember_set__family')
        topics = list(base.task.topics.all())
        topic_names = [topic.name for topic in topics]
        same_topic = catalog_tasks(request.user).filter(topics__in=topics).exclude(
            pk__in=position.candidates.values('task_id')).exclude(pk__in=recommended.values('pk')).distinct().order_by('-pk').prefetch_related('subitems', 'images', 'familymember_set__family')
    if request.method == 'POST':
        task = get_object_or_404(catalog_tasks(request.user), pk=request.POST.get('task'))
        try:
            ids = sorted(set(int(i) for i in request.POST.getlist('parts')))
        except ValueError:
            raise svc.WorkError('Неверный подпункт.')
        if task.subitems.filter(pk__in=ids).count() != len(ids):
            raise svc.WorkError('Подпункт не принадлежит задаче.')
        if request.POST.get('parts_mode') == 'all':
            ids = []
        elif request.POST.get('parts_mode') == 'selected' and not ids:
            raise svc.WorkError('Выберите хотя бы один подпункт или всю задачу.')
        from .pool import validate_selection
        if request.POST.get('candidate'):
            candidate = get_object_or_404(position.candidates, pk=request.POST['candidate'], task=task)
            with transaction.atomic():
                Work.objects.select_for_update().get(pk=position.work_id)
                validate_selection(position, task, ids, candidate)
                candidate.subitem_ids = ids
                candidate.save(update_fields=['subitem_ids'])
                position.mismatch_confirmed = False
                position.save(update_fields=['mismatch_confirmed'])
                position.work.save(update_fields=['updated_at'])
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'message': 'Подпункты сохранены'})
            messages.success(request, 'Подпункты сохранены')
        else:
            with transaction.atomic():
                Work.objects.select_for_update().get(pk=position.work_id)
                validate_selection(position, task, ids)
                svc.add_candidate(position, task, ids)
            messages.success(request, 'Кандидат добавлен')
        return redirect(request.get_full_path())
    from django.core.paginator import Paginator
    page = Paginator(tasks.order_by('-pk'), 15).get_page(request.GET.get('page'))
    from collections import defaultdict
    from .pool import usage
    used = defaultdict(list)
    for c in Candidate.objects.filter(position__work=position.work).select_related('position'):
        used[c.task_id].append(c)
    numbers = {p.pk: n for n, p in enumerate(position.work.positions.filter(Q(text='') | Q(candidates__isnull=False)).distinct(), 1)}
    recommended, same_topic = list(recommended[:30]), list(same_topic[:30])
    page.object_list = list(page.object_list)
    for task in recommended + same_topic + page.object_list:
        state = usage(position, task, used[task.pk])
        task.pool_blocked, task.pool_partial = state['blocked'], state['partial']
        task.pool_used_parts = state['used']
        task.pool_label = ', '.join('№' + str(n) for n in sorted({numbers[c.position_id] for c in state['rows']}))
    from assignments.task_usage import attach_usage, audience_context
    selected_candidates = list(position.candidates.select_related('task').prefetch_related('task__subitems', 'task__images'))
    context = taxonomy_page_context(filter_state_from_params(request.GET))
    context.update(audience_context(request, attach_usage(
        request, recommended + same_topic + page.object_list + [c.task for c in selected_candidates])))
    context.update({'picker_tab': request.GET.get('tab', 'catalog' if any(k in request.GET for k in ('q', 'grade', 'topic')) or not base else 'recommended'), 'position': position, 'base': base, 'same_topic': same_topic[:30], 'topic_names': topic_names, 'recommended': recommended[:30], 'page': page, 'q': query,
                    'params': request.GET, 'preparation_query': preparation_query(request), 'grade_choices': Task.GRADE_CHOICES,
                    'selected_candidates': selected_candidates})
    return render(request, 'independentworks/pick.html', context)


@enabled
@teacher_required
@require_POST
def create_analog(request, pk, task_id):
    position = get_object_or_404(Position, pk=pk, work__in=Work.visible_to(request.user))
    task = get_object_or_404(visible_tasks(request.user).select_related('variant_of'), pk=task_id)
    if task.variant_of_id and not position.candidates.filter(task=task).exists():
        raise Http404
    token = uuid.uuid4().hex
    request.session['iw_analog_draft_' + token] = {'source': task.pk, 'position': position.pk}
    return redirect('independentworks:analog_draft', pk=position.pk, token=token)


@enabled
@teacher_required
def analog_draft(request, pk, token):
    from .analog_editor import draft
    return draft(request, pk, token)


@enabled
@teacher_required
@require_POST
def finish_analog(request, pk, task_id):
    position = get_object_or_404(Position, pk=pk, work__in=Work.visible_to(request.user))
    family_id = request.session.get(f'iw_analog_{pk}_{task_id}')
    if not family_id:
        raise Http404
    task = get_object_or_404(Task, pk=task_id, created_by=request.user)
    with transaction.atomic():
        get_object_or_404(Family, pk=family_id).tasks.add(task)
        svc.add_candidate(position, task)
    del request.session[f'iw_analog_{pk}_{task_id}']
    return redirect('independentworks:pick', pk=position.pk)


@enabled
@teacher_required
def prepare_run(request, pk):
    work = get_object_or_404(Work.visible_to(request.user), pk=pk)
    if request.method == 'GET' and request.resolver_match.namespace == 'independentworks':
        params = request.GET.copy()
        params['mode'] = 'independent'
        params['work'] = str(pk)
        return redirect(reverse('assignment_create') + '?' + params.urlencode())
    parent = None
    if request.GET.get('parent'):
        parent = own_attempt(request, request.GET['parent'], teacher=True)
        if parent.run.work_id != work.pk:
            raise Http404
    kind = request.GET.get('kind', 'initial')
    if kind not in ('initial', 'correction', 'retake') or (kind == 'initial') != (parent is None):
        raise svc.WorkError('Неизвестный вид повторной попытки.')
    initial = {}
    previous = None
    if request.GET.get('resume'):
        previous = teacher_run(request, request.GET['resume'])
        if previous.work_id != work.pk or previous.parent_id != (parent.pk if parent else None) or previous.kind != kind:
            raise Http404
        initial = {key: getattr(previous, key) for key in ('duration', 'deadline', 'max_variants', 'allow_photos', 'self_check', 'release_mode', 'release_flags', 'restrict_clipboard', 'swap_numbers', 'lock_on_leave', 'lock_device')}
        initial['students'] = list(previous.plan['students'])
    form = RunForm(request.POST or None, teacher=request.user, initial=initial)
    if request.method == 'POST' and form.is_valid():
        data = dict(form.cleaned_data)
        students = [parent.student_id] if parent else form.recipients(request.user)
        data.pop('students'); data.pop('groups'); data.pop('withhold_answers')
        try:
            run = svc.prepare(work, request.user, students, parent=parent, kind=kind, previous=previous, **data)
        except svc.WorkError as error:
            form.add_error(None, str(error))
        else:
            if request.POST.get('action') == 'draft':
                messages.success(
                    request,
                    'Черновик выдачи сохранён. К настройкам можно вернуться '
                    'из раздела «Самостоятельные».')
                return redirect('independentworks:catalog')
            return redirect('independentworks:preview', pk=run.pk)
    from assignments.views import ISSUE_SHEETS_SHOWN, ISSUE_WORKS_LIMIT, recipients_data, work_options
    return render(request, 'assignments/assignment_create.html', {
        'independent': True,
        'work': work,
        'form': form,
        'parent': parent,
        'kind': kind,
        'draft_saved': bool(previous),
        'timezone': timezone.get_current_timezone_name(),
        # Макет E_IssueIW: шаблоны карточками (кроме повторной попытки — там
        # шаблон задан), итог «Кому» по участникам групп
        'work_options': [] if parent else work_options(request.user, current=work),
        'works_limit': ISSUE_WORKS_LIMIT,
        'sheets_shown': ISSUE_SHEETS_SHOWN,
        'work_numbers': work.positions.filter(Q(text='') | Q(candidates__isnull=False)).distinct().count(),
        'issue_data': recipients_data(form),
        'durations': [15, 20, 30, 40, 45],
        'withhold': bool(form.fields['withhold_answers'].to_python(form['withhold_answers'].value())),
    })


def preview_context(run):
    names = {str(u.pk): u.get_full_name() or u.username for u in Profile.student_users_for(run.owner).filter(pk__in=run.plan['students'])}
    variants = []
    for vi, points in enumerate(run.plan['variants'], 1):
        visited, rows = set(), []
        for pi, point in enumerate(points, 1):
            snapshot = point['snapshot']
            rows.append({'point': point, 'common': snapshot.get('common', ''), 'text': snapshot['text'],
                'notes': [n['text'] for n in run.plan['notes'] if n['before'] == point['position']] if point['position'] not in visited else [],
                'content_images': [{'url': reverse('independentworks:preview_asset', args=[run.pk, vi, pi, ai]),
                                    'filename': asset['name'], 'is_pdf': asset['name'].lower().endswith('.pdf')}
                                   for ai, asset in enumerate(snapshot.get('assets', []), 1) if 'statement' in asset['audiences']],
                'reference': snapshot['answer'], 'solution': snapshot['solution'],
                'fragments': render_fragments(parse_mask(snapshot['mask']), f'preview{vi}p{pi}', {}, {}, seed=f'{vi}-{pi}') if parse_mask(snapshot['mask']).is_valid else None})
            rows[-1]['reference_images'] = [{'url': reverse('independentworks:preview_asset', args=[run.pk, vi, pi, ai]), 'filename': asset['name'], 'is_pdf': asset['name'].lower().endswith('.pdf')} for ai, asset in enumerate(snapshot.get('assets', []), 1) if set(asset['audiences']) & {'answer', 'solution'}]
            rows[-1]['repeated'] = point['source_key'] in run.plan['repeats']
            visited.add(point['position'])
        group_point_rows(attach_tasks(rows))
        variants.append({'number': vi, 'rows': rows,
            'tail_notes': [n['text'] for n in run.plan['notes'] if n['before'] > max(visited, default=0)]})
    return {'run': run, 'variants': variants, 'recipients': [(pk, names.get(pk, pk), num) for pk, num in run.plan['students'].items()]}


@enabled
@teacher_required
def preview(request, pk):
    run = teacher_run(request, pk)
    # Распределение сохраняется fetch-запросом: ему — JSON, а не редирект,
    # иначе fetch пройдёт по редиректу и примет чужую страницу за успех
    ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if run.issued_at:
        if ajax:
            raise svc.WorkError('Работа уже выдана, распределение не изменить.', 409)
        return redirect('independentworks:progress', pk=pk)
    if request.method == 'POST':
        with transaction.atomic():
            run = Run.objects.select_for_update().get(pk=pk)
            if run.issued_at:
                raise svc.WorkError('Работа уже выдана.', 409)
            for student in run.plan['students']:
                value = request.POST.get('student_' + student)
                if not value or not value.isdigit() or not 1 <= int(value) <= len(run.plan['variants']):
                    raise svc.WorkError('Выберите существующий вариант каждому ученику.')
                run.plan['students'][student] = int(value)
            run.save(update_fields=['plan'])
        if ajax:
            return JsonResponse({'ok': True})
        messages.success(request, 'Распределение сохранено')
        return redirect('independentworks:preview', pk=pk)
    return render(request, 'independentworks/preview.html', preview_context(run))


def issued_variants_context(run):
    """Варианты выданной работы — из выданных пунктов (Variant → Point), как их
    получили ученики: снимок условия, ответа и решения и копии картинок
    (Asset), а не черновик run.plan, где картинки — живые файлы каталога."""
    variants = []
    for variant in run.variants.prefetch_related('points__assets'):
        visited, rows = set(), []
        for point in variant.points.all():
            snapshot, assets = point.snapshot, list(point.assets.all())

            def images(test):
                return [{'url': reverse('independentworks:run_asset', args=[run.pk, a.pk]), 'filename': a.name,
                         'is_pdf': a.name.lower().endswith('.pdf')} for a in assets if test(set(a.audiences))]
            rows.append({'point': point, 'common': snapshot.get('common', ''), 'text': snapshot['text'],
                         'notes': [n['text'] for n in variant.notes if n['before'] == point.position] if point.position not in visited else [],
                         'content_images': images(lambda a: 'statement' in a),
                         'reference_images': images(lambda a: bool(a & {'answer', 'solution'})),
                         'reference': snapshot['answer'], 'solution': snapshot['solution'],
                         # Пробного ввода здесь нет: признак маски нужен только подсказке «Фото решения»
                         'fragments': parse_mask(snapshot['mask']).is_valid})
            visited.add(point.position)
        group_point_rows(attach_tasks(rows))
        variants.append({'number': variant.number, 'rows': rows,
                         'tail_notes': [n['text'] for n in variant.notes if n['before'] > max(visited, default=0)]})
    return {'run': run, 'variants': variants}


@enabled
@teacher_required
def run_variants(request, pk):
    """Варианты выданной работы целиком: условия, ответы и решения, у каждого
    задания — открыть задачу, в корзину, картинкой. Те же строки, что
    «Перед выдачей» (_variant_rows.html), без пробного ввода и распределения."""
    run = teacher_run(request, pk)
    if not run.issued_at:
        return redirect('independentworks:preview', pk=pk)
    return render(request, 'independentworks/variants.html', issued_variants_context(run))


@enabled
@teacher_required
def run_asset(request, pk, asset_id):
    """Картинка выданного пункта для страницы «Варианты» — копия, сохранённая
    при выдаче, без привязки к попытке ученика."""
    run = teacher_run(request, pk)
    asset = get_object_or_404(Asset, pk=asset_id, point__variant__run=run)
    return FileResponse(asset.file.open('rb'), filename=asset.name)


@enabled
@teacher_required
def preview_asset(request, pk, variant, point, asset):
    run = teacher_run(request, pk)
    try:
        source = run.plan['variants'][variant - 1][point - 1]['snapshot']['assets'][asset - 1]
        if min(variant, point, asset) < 1:
            raise IndexError
    except (IndexError, KeyError):
        raise Http404
    if 'asset_id' in source:
        file = get_object_or_404(Asset, pk=source['asset_id']).file.open('rb')
    else:
        from django.core.files.storage import default_storage
        file = default_storage.open(source['path'], 'rb')
    return FileResponse(file, filename=source['name'])


@enabled
@teacher_required
@require_POST
def issue_run(request, pk):
    run = teacher_run(request, pk)
    recipients = set(map(int, run.plan['students']))
    if set(Profile.student_users_for(request.user).filter(pk__in=recipients).values_list('pk', flat=True)) != recipients:
        raise svc.WorkError('Состав доступных учеников изменился.')
    svc.issue(pk, request.POST.get('confirm') == 'on')
    return redirect('independentworks:progress', pk=pk)


def group_point_rows(rows):
    """Общее условие показываем один раз внутри карточки номера."""
    previous = None
    for row in rows:
        point = row['point']
        key = (point['position'], point['candidate_key']) if isinstance(point, dict) else (point.position, point.candidate_key)
        row['group_start'] = key != previous
        if not row['group_start']:
            row['common'] = ''
        previous = key
    for index, row in enumerate(rows):
        row['group_end'] = index == len(rows) - 1 or rows[index + 1]['group_start']
    return rows


def point_task_id(point):
    """Номер задачи каталога, из которой взят пункт выдачи: ключ кандидата
    «t<pk>:<подпункты>» (services.candidate_data). Пункт хранит только снимок
    условия, поэтому окну задания, хронологии и вариантам задача нужна
    отдельно — для панели действий учителя (includes/task_actions.html)."""
    for key in ((point['candidate_key'], point['source_key']) if isinstance(point, dict)
                else (point.candidate_key, point.source_key)):
        match = re.match(r't(\d+)(?::|$)', key or '')
        if match:
            return int(match.group(1))
    return None


def attach_tasks(rows):
    """row['task'] — задача пункта одним запросом на все строки; удалённой
    задачи нет — панель действий у такой строки не рисуется."""
    ids = [point_task_id(row['point']) for row in rows]
    tasks = Task.objects.in_bulk({pk for pk in ids if pk})
    for row, pk in zip(rows, ids):
        row['task'] = tasks.get(pk)
    return rows


def point_rows(attempt, teacher=False):
    disclosure = svc.FLAGS if teacher else attempt.disclosure
    answers = {a.point_id: a for a in attempt.answers.all()}
    rows = []
    visited = set()
    for point in attempt.variant.points.all():
        answer = answers.get(point.pk)
        spec = parse_mask(point.snapshot['mask'])
        prefix = f'p{point.pk}'
        reveal_live = bool(answer and attempt.run.self_check and answer.check_revealed and not attempt.finished)
        reveal_checks = 'checks' in disclosure or reveal_live
        rows.append({'point': point, 'answer': answer, 'prefix': prefix,
                     'notes': [note['text'] for note in attempt.variant.notes if note['before'] == point.position] if point.position not in visited else [],
                     'common': point.snapshot.get('common', ''), 'text': point.snapshot['text'],
                     'fragments': render_fragments(spec, prefix, answer.values if answer else {}, answer.checks if answer and reveal_checks else {}, seed=prefix) if spec.is_valid else None,
                     'display': svc.answer_display(point, answer),
                     'reference': point.snapshot['answer'] if 'answer' in disclosure else '',
                     'solution': point.snapshot['solution'] if 'solution' in disclosure else '',
                     'comment': answer.comment if answer and 'comment' in disclosure else '',
                     'grade': (Review.SYMBOLS.get(answer.grade, answer.grade) + ' ' + answer.get_grade_display()) if answer and answer.grade and 'checks' in disclosure else '',
                     'grade_symbol': Review.SYMBOLS.get(answer.grade, answer.grade) if answer and 'checks' in disclosure else '',
                     'grade_url': reverse('independentworks:review', args=[attempt.pk, point.pk]) if teacher else '',
                     'comment_name': f'p{point.pk}_comment',
                     'auto': answer.auto_check if answer and reveal_checks else '',
                     'pending': (answer.pending if answer else not spec.is_valid),
                     'assets': [a for a in point.assets.all() if 'statement' in a.audiences or set(a.audiences) & disclosure]})
        rows[-1]['content_images'] = [{'url': reverse('independentworks:asset', args=[attempt.pk, a.pk]), 'filename': a.name, 'is_pdf': a.name.lower().endswith('.pdf')} for a in rows[-1]['assets']]
        visited.add(point.position)
    return rows


def focus_rows(rows):
    """Экран ученика «одно задание» (макет A2): состояние номера в ленте —
    saved (есть ответ), wrong (самопроверка: неверно), empty; соседи для
    кнопок «Задание N»; общее условие у каждого пункта блока, ведь пункты
    показываются по одному."""
    from .integration import has_answer
    for index, row in enumerate(rows):
        row['state'] = ('wrong' if row['auto'] == 'wrong'
                        else 'saved' if has_answer(row['answer']) else 'empty')
        row['common'] = row['point'].snapshot.get('common', '')
        row['prev'] = rows[index - 1]['point'] if index else None
        row['next'] = rows[index + 1]['point'] if index + 1 < len(rows) else None
    return rows


@enabled
def attempt_page(request, pk):
    teacher = get_role(request.user) == 'teacher'
    attempt = own_attempt(request, pk, teacher=teacher)
    svc.finish_expired(attempt)
    if teacher:
        # Учителю — работа ученика по макету D_Timeline (timeline.py)
        from .timeline import attempt_timeline
        return attempt_timeline(request, attempt)
    accessible = teacher or bool(attempt.started_at)
    # Идущую работу открывают с одного устройства (devices.py): чужое при
    # включённой блокировке получает страницу без заданий, под заглушкой
    device_key, foreign = None, False
    if devices.active(attempt):
        device_key = devices.device_key(request) or uuid.uuid4()
        foreign = devices.enter(attempt.pk, device_key, request.headers.get('User-Agent', ''))
    if accessible and not teacher and not foreign:
        # Досверка только своей работы: общая сводка и экспорт ничего
        # не вычисляют. За открытие страницы повторяем максимум один ответ.
        svc.recheck_unavailable(attempt)
    editable = not teacher and bool(attempt.started_at) and not attempt.finished
    rows = group_point_rows(point_rows(attempt, teacher)) if accessible else []
    clock = {}
    if editable:
        rows = focus_rows(rows)
        remaining = max(0, int((attempt.ends_at - timezone.now()).total_seconds())) if attempt.ends_at else 0
        clock = {'remaining_label': f'{remaining // 60}:{remaining % 60:02}',
                 'elapsed_percent': max(0, min(100, round(100 - 100 * remaining / (attempt.run.duration * 60)))) if attempt.run.duration else 0,
                 'answered': sum(1 for row in rows if row['state'] != 'empty')}
    response = render(request, 'independentworks/attempt.html', {
        'attempt': attempt, 'teacher_view': teacher, 'rows': rows, 'clock': clock,
        'editable': editable, 'locked': bool(attempt.locked_at) and not attempt.finished,
        'foreign': foreign,
        'can_start': not attempt.started_at and not (attempt.run.deadline and timezone.now() >= attempt.run.deadline),
        'accessible': accessible, 'show_checks': teacher or 'checks' in attempt.disclosure,
        'tail_notes': [n['text'] for n in attempt.variant.notes if n['before'] > max((p.position for p in attempt.variant.points.all()), default=0)] if accessible else [],
        'result': svc.result(attempt) if teacher or 'checks' in attempt.disclosure else None,
        'grades': [('', 'По автосверке', '↺')] + Review.grade_options(), 'now': timezone.now().isoformat(),
        'cumulative': svc.cumulative(attempt, student_view=not teacher) if teacher or 'checks' in attempt.disclosure else None})
    if device_key:
        devices.remember(request, response, device_key)
    return response


@enabled
def attempt_lock(request, pk):
    """Заглушка «Вы ушли со страницы»: POST — ученик ушёл дольше порога,
    GET — опрос, пока страница закрыта (не разблокировал ли учитель)."""
    attempt = own_attempt(request, pk)
    # Уход с чужого устройства работу не блокирует
    devices.guard(request, attempt)
    if request.method == 'POST':
        attempt = svc.lock_on_leave(attempt.pk)
    else:
        svc.finish_expired(attempt)
    return JsonResponse({'locked': bool(attempt.locked_at) and not attempt.finished,
                         'enabled': attempt.run.lock_on_leave, 'finished': attempt.finished})


@enabled
@teacher_required
@require_POST
def unlock_attempt(request, pk):
    attempt = own_attempt(request, pk, teacher=True)
    svc.unlock(Attempt.objects.filter(pk=attempt.pk))
    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({'ok': True})
    messages.success(request, 'Задания разблокированы')
    if request.POST.get('back') == 'attempt':
        return redirect('independentworks:attempt', pk=pk)
    return redirect('independentworks:progress', pk=attempt.run_id)


@enabled
@require_POST
def start_attempt(request, pk):
    attempt = own_attempt(request, pk)
    svc.start(attempt.pk)
    return redirect('independentworks:attempt', pk=pk)


@enabled
@require_POST
def save(request, pk, point_id):
    attempt = own_attempt(request, pk)
    devices.guard(request, attempt)
    point = get_object_or_404(Point, pk=point_id, variant=attempt.variant)
    try:
        version = int(request.POST.get('version', '-1'))
    except ValueError:
        raise svc.WorkError('Неверная версия ответа.')
    values = collect_values(request.POST, f'p{point.pk}', parse_mask(point.snapshot['mask']))
    answer = svc.save_answer(pk, point_id, version, values)
    return JsonResponse({'version': answer.version, 'saved_at': answer.updated_at.isoformat(),
                         'state': 'saved', 'attempt_state': answer.attempt.state})


@enabled
@require_POST
def check_answer(request, pk, point_id):
    attempt = own_attempt(request, pk)
    devices.guard(request, attempt)
    if not attempt.run.self_check:
        raise PermissionDenied('Самопроверка для этой работы выключена.')
    point = get_object_or_404(Point, pk=point_id, variant=attempt.variant)
    try:
        version = int(request.POST.get('version', '-1'))
    except ValueError:
        raise svc.WorkError('Неверная версия ответа.')
    values = collect_values(request.POST, f'p{point.pk}', parse_mask(point.snapshot['mask']))
    if not any(values.values()):
        return JsonResponse({'ok': True, 'message': 'Сначала введите ответ', 'checks': {}})
    answer = svc.save_answer(pk, point_id, version, values)
    if not answer.auto_check:
        # Сверка временно не состоялась: попытку не списываем
        return JsonResponse({'ok': False, 'checks': {},
                             'message': 'Проверка временно недоступна — попробуйте ещё раз через минуту',
                             'version': answer.version, 'saved_at': answer.updated_at.isoformat()})
    with transaction.atomic():
        answer = Answer.objects.select_for_update().get(pk=answer.pk)
        answer.check_revealed = True
        answer.save(update_fields=['check_revealed'])
        latest = answer.check_history.order_by('-number').values_list('number', flat=True).first() or 0
        from .models import AnswerCheckAttempt
        AnswerCheckAttempt.objects.create(
            answer=answer, number=latest + 1, result=answer.auto_check,
            snapshot={'values': answer.values, 'checks': answer.checks})
    checks = {f'p{point.pk}': answer.auto_check}
    checks.update({f'p{point.pk}_{name}': status for name, status in answer.checks.items()
                   if not name.startswith('_')})
    return JsonResponse({'ok': True, 'message': 'Проверено', 'checks': checks,
                         'version': answer.version, 'saved_at': answer.updated_at.isoformat()})


@enabled
@require_POST
def submit_attempt(request, pk):
    attempt = own_attempt(request, pk)
    devices.guard(request, attempt)
    svc.submit(attempt.pk)
    return redirect('independentworks:attempt', pk=pk)


@enabled
@teacher_required
@require_POST
def review(request, pk, point_id):
    attempt = own_attempt(request, pk, teacher=True)
    point = get_object_or_404(Point, pk=point_id, variant=attempt.variant)
    if not attempt.finished:
        raise svc.WorkError('Ручная проверка доступна после сдачи.')
    grade = request.POST.get('grade', '')
    if grade not in dict(Review.GRADE_CHOICES) and grade != '':
        raise svc.WorkError('Неизвестная оценка.')
    with transaction.atomic():
        Attempt.objects.select_for_update().get(pk=pk)
        answer, _ = Answer.objects.get_or_create(attempt=attempt, point=point)
        if 'grade' in request.POST:
            answer.grade = grade
        comment_key = f'p{point.pk}_comment'
        if 'comment' in request.POST or comment_key in request.POST:
            answer.comment = request.POST.get(comment_key, request.POST.get('comment', ''))[:20000]
        answer.save(update_fields=['grade', 'comment', 'updated_at'])
    if request.headers.get('Accept') == 'application/json':
        # own_attempt заранее загрузил ответы; после проверки нужен свежий итог.
        attempt._prefetched_objects_cache.pop('answers', None)
        from assignments.windows import grade_caption
        feedback = (Review.SYMBOLS.get(answer.grade, answer.grade) + ' ' + answer.get_grade_display()) if answer.grade else ('На проверке' if answer.pending else {'ok': 'Верно', 'wrong': 'Неверно'}.get(answer.auto_check, 'Ответ не введён'))
        return JsonResponse({'grade': answer.grade, 'feedback': feedback, 'result': svc.result(attempt), 'cumulative': svc.cumulative(attempt),
                             'caption': grade_caption(answer)})
    messages.success(request, 'Проверка сохранена')
    return redirect('independentworks:attempt', pk=pk)


@enabled
@teacher_required
@require_POST
def self_check_settings(request, pk):
    run = teacher_run(request, pk)
    run.self_check = 'self_check' in request.POST
    run.save(update_fields=['self_check'])
    if not run.self_check:
        Answer.objects.filter(attempt__run=run).update(check_revealed=False)
    messages.success(request, 'Настройка самопроверки сохранена')
    return redirect('independentworks:progress', pk=pk)


@enabled
@teacher_required
@require_POST
def lock_settings(request, pk):
    run = teacher_run(request, pk)
    run.lock_on_leave = 'lock_on_leave' in request.POST
    run.save(update_fields=['lock_on_leave'])
    # Выключили — заглушки снимаются у всех сразу, без кнопки у каждого
    if not run.lock_on_leave:
        svc.unlock(run.attempts.all())
    messages.success(request, 'Настройка блокировки сохранена')
    return redirect('independentworks:progress', pk=pk)


@enabled
@teacher_required
@require_POST
def publish(request, pk):
    run = teacher_run(request, pk)
    flags = sorted(set(request.POST.getlist('flags')) & svc.FLAGS)
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run.pk)
        run.release_flags = flags
        run.release_mode = 'auto' if flags else 'manual'
        run.save(update_fields=['release_flags', 'release_mode'])
        run.attempts.update(published_at=None, release_flags=[])
    messages.success(request, 'Настройки показа после сдачи сохранены')
    return redirect('independentworks:progress', pk=pk)


@enabled
@teacher_required
@require_POST
def add_students(request, pk):
    run = teacher_run(request, pk)
    try:
        students = {int(value) for value in request.POST.getlist('students')}
        if not students:
            raise svc.WorkError('Выберите учеников для добавления.')
        variant = int(request.POST.get('variant', ''))
        with transaction.atomic():
            Run.objects.select_for_update().get(pk=run.pk)
            choices = dict(run.attempts.values_list('student_id', 'variant_id'))
            for student in students:
                choices.setdefault(student, variant)
            svc.update_recipients(run.pk, set(choices), choices)
    except (ValueError, svc.WorkError) as error:
        context = settings_context(progress_context(run))
        context['recipient_error'] = str(error) if isinstance(error, svc.WorkError) else 'Выберите вариант.'
        return render(request, 'independentworks/progress.html', context, status=400)
    messages.success(request, 'Ученики добавлены в этот запуск')
    return redirect('independentworks:progress', pk=pk)


@enabled
@teacher_required
@require_POST
def recipients(request, pk):
    run = teacher_run(request, pk)
    try:
        students = {int(value) for value in request.POST.getlist('students')}
        choices = {student: int(request.POST.get(f'variant_{student}', '')) for student in students}
    except ValueError:
        raise svc.WorkError('Выберите учеников и варианты.')
    svc.update_recipients(run.pk, students, choices)
    messages.success(request, 'Получатели самостоятельной сохранены')
    return redirect(reverse('assignment_list') + ('?' + request.GET.urlencode() if request.GET else ''))


@enabled
@teacher_required
@require_POST
def reassign(request, pk):
    attempt = own_attempt(request, pk, teacher=True)
    variant = get_object_or_404(attempt.run.variants, pk=request.POST.get('variant'))
    changed = Attempt.objects.filter(pk=pk, started_at__isnull=True).update(variant=variant)
    if not changed:
        raise svc.WorkError('Ученик уже начал работу.', 409)
    svc.touch_attempt(attempt)
    return redirect('independentworks:progress', pk=attempt.run_id)


@enabled
@teacher_required
@require_POST
def repeat(request, pk):
    attempt = own_attempt(request, pk, teacher=True)
    kind = request.POST.get('kind')
    if kind not in ('correction', 'retake'):
        raise svc.WorkError('Неизвестный вид попытки.')
    return redirect(reverse('independentworks:prepare', args=[attempt.run.work_id]) + f'?parent={pk}&kind={kind}')


@enabled
@require_POST
def upload_photo(request, pk, point_id):
    attempt = own_attempt(request, pk)
    devices.guard(request, attempt)
    point = get_object_or_404(Point, pk=point_id, variant=attempt.variant)
    if not attempt.run.allow_photos:
        raise PermissionDenied
    uploaded = request.FILES.get('photo')
    if not uploaded or uploaded.size > settings.SUBMISSION_PHOTO_MAX_SIZE_MB * 1024 * 1024:
        raise svc.WorkError('Выберите фотографию допустимого размера.')
    try:
        content = SubmissionPhoto._compress(uploaded)
    except Exception:
        raise svc.WorkError('Не удалось прочитать фотографию.')
    with transaction.atomic():
        locked = Attempt.objects.select_for_update().get(pk=pk)
        svc.editable(locked)
        answer, _ = Answer.objects.get_or_create(attempt=attempt, point=point)
        if answer.photos.count() >= settings.SUBMISSION_PHOTO_MAX_COUNT:
            raise svc.WorkError('Достигнуто ограничение числа фотографий.')
        photo = Photo(answer=answer)
        photo.file.save(uuid.uuid4().hex + '.jpg', content, save=True)
    # Страница ученика грузит фото fetch'ем и сама дорисовывает миниатюру;
    # без скрипта — обратно к тому же заданию (одно задание на экран)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': True, 'id': photo.pk,
                             'url': reverse('independentworks:photo', args=[photo.pk]),
                             'delete_url': reverse('independentworks:delete_photo', args=[photo.pk])})
    return redirect(reverse('independentworks:attempt', args=[pk]) + f'#point-{point.pk}')


@enabled
@require_POST
def delete_photo(request, pk):
    photo = get_object_or_404(Photo.objects.select_related('answer__attempt'), pk=pk, answer__attempt__student=request.user)
    with transaction.atomic():
        attempt = Attempt.objects.select_for_update().get(pk=photo.answer.attempt_id)
        devices.guard(request, attempt)
        svc.editable(attempt)
        point_id = photo.answer.point_id
        photo.delete()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': True})
    return redirect(reverse('independentworks:attempt', args=[attempt.pk]) + f'#point-{point_id}')


@enabled
def asset_file(request, pk, asset_id):
    teacher = get_role(request.user) == 'teacher'
    attempt = own_attempt(request, pk, teacher=teacher)
    asset = get_object_or_404(Asset, pk=asset_id, point__variant=attempt.variant)
    if not teacher:
        devices.guard(request, attempt)
    if not teacher and (not attempt.started_at or ('statement' not in asset.audiences and not set(asset.audiences) & attempt.disclosure)):
        raise Http404
    return FileResponse(asset.file.open('rb'), filename=asset.name)


@enabled
def photo_file(request, pk):
    photo = get_object_or_404(Photo.objects.select_related('answer__attempt__run'), pk=pk)
    teacher = get_role(request.user) == 'teacher'
    attempt = own_attempt(request, photo.answer.attempt_id, teacher=teacher)
    if not teacher:
        devices.guard(request, attempt)
    return FileResponse(photo.file.open('rb'), filename='solution.jpg')


def progress_context(run):
    attempts = list(run.attempts.select_related('student', 'run', 'variant', 'root').prefetch_related('variant__points__assets', 'answers__photos', 'answers__point', 'corrections__answers__point', 'root__variant__points', 'root__answers__point', 'root__corrections__answers__point'))
    numbers = sorted(set(p.position for a in attempts for p in a.variant.points.all()))
    people = []
    copied = whole_copies('attempt', attempts)
    device_report = devices.report(attempts)
    variant_stats = {}
    for a in attempts:
        svc.finish_expired(a)
        rows = point_rows(a, teacher=True)
        cells = []
        for number in numbers:
            points = []
            for row in rows:
                if row['point'].position != number:
                    continue
                status = 'ok' if row['auto'] == 'ok' else 'wrong' if row['auto'] == 'wrong' else 'draft' if row['answer'] else 'empty'
                if row['answer'] and row['answer'].grade:
                    status = 'ok' if row['answer'].credit == 1 else 'draft' if row['answer'].credit else 'wrong'
                points.append({'detail_url': reverse('independentworks:point_detail', args=[a.pk, row['point'].pk]), 'label': row['point'].label, 'status': status, 'status_label': row['grade'] or ('На проверке' if row['pending'] else {'ok': 'Верно', 'wrong': 'Неверно'}.get(row['auto'], 'Ответ не введён')), 'mark': row['grade_symbol'], 'attempt_count': 0})
            cells.append({'item': {'pk': number}, 'owner': {'pk': number}, 'points': points, 'hidden': not points})
        people.append({'attempt': a, 'assignment': a, 'review_url': reverse('independentworks:attempt', args=[a.pk]), 'cells': cells, 'result': svc.result(a), 'cumulative': svc.cumulative(a), 'show_cumulative': bool(a.root_id or any(c.started_at for c in a.corrections.all())), 'copied_whole': copied.get(a.pk, 0), 'device': device_report.get(a.pk)})
        variant_stat = variant_stats.setdefault(a.variant_id, {
            'number': a.variant.number, 'count': 0, 'started': 0,
            'by_number': {}, 'points': 0, 'done': 0})
        variant_stat['count'] += 1
        if a.started_at:
            variant_stat['started'] += 1
            for row in rows:
                number_stat = variant_stat['by_number'].setdefault(
                    row['point'].position, {'points': 0, 'done': 0})
                credit = row['answer'].credit if row['answer'] else 0
                number_stat['points'] += 1
                number_stat['done'] += credit
                variant_stat['points'] += 1
                variant_stat['done'] += credit
    for stat in variant_stats.values():
        stat['cells'] = []
        for number in numbers:
            cell = stat['by_number'].get(number)
            if cell:
                cell['percent'] = round(100 * cell['done'] / cell['points'])
            stat['cells'].append(cell)
        stat['percent'] = round(100 * stat['done'] / stat['points']) if stat['points'] else 0
        del stat['by_number']
    return {'independent': True, 'point_groups': [{'item': {'pk': n}, 'number': n, 'columns': [{'owner': {'pk': n}, 'label': 'Пункты'}]} for n in numbers], 'run': run, 'people': people, 'numbers': numbers, 'variant_stats': sorted(variant_stats.values(), key=lambda row: row['number']), 'variants': run.variants.all(), 'available_students': Profile.student_users_for(run.owner).exclude(pk__in=[a.student_id for a in attempts]), 'can_add_students': run.kind == 'initial' and bool(run.issued_at) and not run.closed_at and not (run.deadline and run.deadline <= timezone.now())}


@enabled
@teacher_required
def progress(request, pk):
    run = teacher_run(request, pk)
    context = progress_context(run)
    if request.GET.get('fragment'):
        from django.template.loader import render_to_string
        html = render_to_string('independentworks/_progress.html', context, request=request)
        etag = '"' + svc.digest(html) + '"'
        response = HttpResponseNotModified() if etags.matches(request, etag) else HttpResponse(html)
        response['ETag'] = etag
        return response
    return render(request, 'independentworks/progress.html', settings_context(context))


def settings_context(context):
    """Панель «Настройки выдачи» (макет E_Settings) поверх progress_context:
    сводка по времени, не начавшие, флажки показа после сдачи. Нужна везде,
    где рендерится progress.html, в том числе на ошибке add_students."""
    attempts = [person['attempt'] for person in context['people']]
    context['time_summary'] = {
        'active': sum(1 for a in attempts if a.started_at and not a.finished),
        'finished': sum(1 for a in attempts if a.finished),
        'unopened': sum(1 for a in attempts if not a.started_at),
    }
    context['not_started'] = [a for a in attempts if not a.started_at]
    context['release_choices'] = [('checks', 'Правильность и итог'), ('answer', 'Правильный ответ'),
                                  ('solution', 'Решение'), ('comment', 'Комментарий учителя')]
    return context


@enabled
@teacher_required
@require_POST
def run_deadline(request, pk):
    """«Закончить не позже» из панели настроек выдачи: общий срок
    проведения; services.set_deadline пересчитывает срок начатых попыток
    (продление даёт время, сокращение завершает работу по новому сроку).
    Срок в прошлом не принимаем, как prepare и issue: он необратимо закрыл
    бы все начатые попытки."""
    run = teacher_run(request, pk)
    raw = request.POST.get('deadline', '').strip()
    deadline = None
    if raw:
        try:
            deadline = timezone.make_aware(datetime.strptime(raw, '%Y-%m-%dT%H:%M'))
        except ValueError:
            messages.error(request, 'Не удалось разобрать срок')
            return redirect('independentworks:progress', pk=pk)
        if deadline <= timezone.now():
            messages.error(request, 'Срок уже прошёл. Укажите время в будущем.')
            return redirect('independentworks:progress', pk=pk)
    with transaction.atomic():
        svc.set_deadline(run.pk, deadline)
    messages.success(request, 'Срок сохранён' if deadline else 'Срок снят')
    return redirect('independentworks:progress', pk=pk)


@enabled
@teacher_required
def export(request, pk):
    from openpyxl import Workbook
    run = teacher_run(request, pk)
    book = Workbook()
    summary = book.active
    summary.title = 'Сводка'
    detail = book.create_sheet('Пункты')
    summary.append(['Ученик', 'Попытка', 'Вариант', 'Статус', 'Зачтено', 'Всего', 'Процент', 'На проверке', 'С учётом исправлений'])
    detail.append(['Ученик', 'Попытка', 'Пункт', 'Ответ', 'Автосверка', 'Знак', 'Комментарий', 'Зачтено'])
    for item in progress_context(run)['people']:
        a, result = item['attempt'], item['result']
        name = a.student.get_full_name() or a.student.username
        summary.append([name, a.pk, a.variant.number, a.state, result['done'], result['total'], result['percent'], result['pending'], item['cumulative']['percent'] if a.started_at else None])
        for row in point_rows(a, teacher=True):
            answer = row['answer']
            detail.append([name, a.pk, row['point'].label, row['display'], row['auto'] or 'На проверке', answer.grade if answer else '', row['comment'], answer.credit if answer else None])
    for sheet in book:
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for row in sheet:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
        for column in sheet.columns:
            sheet.column_dimensions[column[0].column_letter].width = 22
    stream = io.BytesIO()
    book.save(stream)
    stream.seek(0)
    return FileResponse(stream, as_attachment=True, filename=f'independent-work-{pk}.xlsx')
