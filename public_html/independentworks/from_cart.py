"""Корзина задач → номера самостоятельной.

Каждая задача корзины становится новым номером в конце шаблона через
``services.add_candidate``: блок связанных задач занимает подряд идущие
номера. С ``group_similar`` задачи одной семьи аналогов
(``analogs.similar_groups``) становятся кандидатами одного номера — в
порядке первого появления в корзине, а аналог задачи, которая уже стоит
в номере самостоятельной, становится вариантом этого номера (первого по
порядку), а не новым номером. Номера общих блоков так не пополняются.
Задачи, уже использованные в
самостоятельной, пропускаются (``pool.validate_selection``). Разное число
подпунктов в одном номере — штатное предупреждение конструктора, не
ошибка.
"""
from django.db import transaction
from django.db.models import Max

from problems.task_blocks import block_members

from .analogs import similar_groups
from .models import Position, Work
from .pool import validate_selection
from .services import WorkError, add_candidate


def _existing_numbers(work):
    """Задачи номеров без блоков: ``[(номер, [id задач])]`` по порядку."""
    numbers = {}
    for position_id, task_id, block_id in (
            work.positions.values_list('pk', 'candidates__task_id', 'candidates__task__block_id')
            .order_by('order', 'pk', 'candidates__pk')):
        numbers.setdefault(position_id, [])
        if block_id:
            numbers[position_id] = None
        elif task_id and numbers[position_id] is not None:
            numbers[position_id].append(task_id)
    return [(pk, ids) for pk, ids in numbers.items() if ids]


def _already_used(work, task):
    try:
        validate_selection(Position(work=work), task, [])
    except WorkError:
        return True
    return False


@transaction.atomic
def add_tasks(work, tasks, group_similar=True):
    """Добавляет задачи в ``work``.

    Возвращает ``(id новых номеров, id прежних номеров — по одному на
    каждую задачу, ставшую там вариантом, пропущено)``.
    """
    Work.objects.select_for_update().get(pk=work.pk)
    before = set(work.positions.values_list('pk', flat=True))
    group_positions = {}
    groups = {}
    if group_similar:
        existing = _existing_numbers(work)
        groups = similar_groups([pk for _, ids in existing for pk in ids]
                                + [t.pk for t in tasks if not t.block_id])
        positions = {p.pk: p for p in work.positions.filter(pk__in=[pk for pk, _ in existing])}
        for position_id, ids in existing:
            for pk in ids:
                if pk in groups:
                    group_positions.setdefault(groups[pk], positions[position_id])
    extended = []
    seen_blocks = set()
    skipped = 0

    def new_position():
        order = (work.positions.aggregate(n=Max('order'))['n'] or 0) + 1
        return Position.objects.create(work=work, order=order)

    for task in tasks:
        if task.block_id:
            if task.block_id in seen_blocks:
                continue
            seen_blocks.add(task.block_id)
            try:
                members = block_members(task)
            except ValueError as error:
                raise WorkError(str(error))
            if any(_already_used(work, member) for member in members):
                skipped += len(members)
                continue
            add_candidate(new_position(), members[0])
            continue
        if _already_used(work, task):
            skipped += 1
            continue
        group = groups.get(task.pk)
        if group is not None and group in group_positions:
            add_candidate(group_positions[group], task)
            if group_positions[group].pk in before:
                extended.append(group_positions[group].pk)
            continue
        position = new_position()
        add_candidate(position, task)
        if group is not None:
            group_positions[group] = position
    created = [pk for pk in work.positions.values_list('pk', flat=True) if pk not in before]
    return created, extended, skipped
