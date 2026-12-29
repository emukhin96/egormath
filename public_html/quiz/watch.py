"""Контроль: копирование текста вопроса и уход со страницы (S145–S162).

Что произошло, замечает телефон (static/js/quiz/guard.js), сервер это
записывает и при уходе закрывает вопрос. Блокировка относится к одному раунду:
``Participant.locked_round`` равен его номеру, в следующем вопросе она не
действует сама собой.
"""
from django.db import transaction

from . import engine
from .models import Game, Participant, Signal

TEXT_LIMIT = 500
# Телефон с подменённым скриптом не должен засыпать базу записями
PER_PARTICIPANT = 100


def is_locked(game, participant):
    return game.phase == Game.Phase.QUESTION and participant.locked_round == game.round_no


def _text(raw):
    return raw.replace('\0', '')[:TEXT_LIMIT] if isinstance(raw, str) else ''


def record(participant, data, now):
    """Записать сигнал телефона. Возвращает, закрыт ли сейчас вопрос. Повтор
    узнаётся по ``key``: ответ на первую отправку мог не дойти."""
    kind, key, no = data.get('kind'), data.get('key'), data.get('round_no')
    if kind not in Signal.Kind.values or not isinstance(key, str) or not 0 < len(key) <= 36 or type(no) is not int:
        raise ValueError('сигнал')
    with transaction.atomic():
        game = engine.lock(participant.game_id)
        participant = game.participants.get(pk=participant.pk)
        rnd = game.rounds.filter(no=no, opens_at__lte=now).first()
        if (rnd is None or participant.status != Participant.Status.JOINED
                or participant.signals.filter(key=key).exists() or participant.signals.count() >= PER_PARTICIPANT):
            return is_locked(game, participant)
        if kind == Signal.Kind.LEAVE:
            is_open = (game.phase, game.round_no) == (Game.Phase.QUESTION, no) and now < rnd.closes_at
            # После ответа и после закрытия приёма уходить можно
            if not is_open or rnd.answers.filter(participant=participant).exists():
                return is_locked(game, participant)
            if game.lock_on_leave:
                participant.locked_round = no
                participant.save(update_fields=['locked_round'])
        Signal.objects.create(participant=participant, round=rnd, kind=kind, key=key, at=now,
                              text=_text(data.get('text')), swapped=_text(data.get('swapped')))
        engine.touch(game, 'quiz-host')
        return is_locked(game, participant)


def unlock(game_id, participant_id=None):
    """Ведущий открывает вопрос одному участнику или всем сразу."""
    with transaction.atomic():
        game = engine.lock(game_id)
        locked = game.participants.filter(locked_round__gt=0)
        if participant_id is not None:
            locked = locked.filter(pk=participant_id)
        if locked.update(locked_round=0):
            engine.touch(game, 'quiz', 'quiz-host')
