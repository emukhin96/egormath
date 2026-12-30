"""Приём ответа (docs/system/game/states.md, S94–S101, S131–S138)."""
import hashlib
import json

from django.core.cache import caches
from django.db import transaction

from . import engine, kinds, watch
from .models import Answer, Game, Kind, Participant

# Самая большая задержка связи, которую прощаем участнику, миллисекунды
MAX_DELAY = 5000


def submit(participant, round_no, raw, now, spent=None):
    """``accepted``, ``late``, ``early``, ``locked`` или код ``kinds.AnswerError``.

    ``now`` — время получения запроса, ``spent`` — сколько миллисекунд участник
    отвечал по часам телефона. Засчитан первый ответ: повтор
    подтверждается, но ничего не меняет, даже если приём уже закрыт.
    """
    rnd = participant.game.rounds.filter(no=round_no).first() if type(round_no) is int else None
    if rnd is None or rnd.opens_at is None:
        return 'late'
    try:
        value = kinds.clean_answer(rnd.snapshot, raw)
        # До блокировки: проверка контрпримера бывает заметной
        correct, problem = kinds.is_correct(rnd.snapshot, value), None
    except kinds.AnswerError as error:
        problem = error.code
    now = _first_received(rnd, participant, raw, now, problem == 'busy')
    with transaction.atomic():
        game = engine.lock(participant.game_id)
        if rnd.answers.filter(participant=participant).exists():
            return 'accepted'
        if (game.phase, game.round_no) != (Game.Phase.QUESTION, rnd.no) or now >= rnd.closes_at + engine.DELIVERY:
            return 'late'
        if now < rnd.opens_at:
            return 'early'
        current = game.participants.filter(pk=participant.pk, status=Participant.Status.JOINED).first()
        if current is None:
            return 'late'
        # Экран блокировки можно убрать из страницы вручную, ответ всё равно не примем
        if watch.is_locked(game, current):
            return 'locked'
        if problem:
            return problem
        Answer.objects.create(round=rnd, participant=participant, value=value, received_at=now,
                              elapsed_ms=_elapsed(rnd, now, spent), correct=correct)
        if not engine.close_if_all_in(game, now):
            engine.touch(game, 'quiz-host')
    return 'accepted'


def _elapsed(rnd, now, spent):
    """Время ответа по часам телефона: связь на него не влияет.

    Телефону верим в пределах ``MAX_DELAY`` от серверного времени: выдуманный
    ноль не даёт первого места. Подсказки сервер открывает всем сразу, и цену
    ответа с ними определяет только его время."""
    received = engine.elapsed_ms(rnd, now)
    if type(spent) is not int or rnd.snapshot['kind'] == Kind.HINTS:
        return received
    return min(max(spent, received - MAX_DELAY, 0), received)


def _first_received(rnd, participant, raw, now, busy):
    """Пока вычислитель занят, телефон повторяет тот же ответ. Время такого
    ответа — получение первой отправки (S137)."""
    if not kinds.mask_text(rnd.snapshot):
        return now
    sent = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    key, cache = f'quiz-sent:{rnd.pk}:{participant.pk}:{sent}', caches['numeric']
    if busy:
        cache.add(key, now, 600)
        return now
    return cache.get(key, now)
