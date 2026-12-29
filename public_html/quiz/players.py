"""Участники: вход, связь, имя, удаление (docs/system/game/states.md, S73–S93, S139–S144).

Место и имя держит строка ``Participant``. Телефон узнаётся по ключу в cookie,
открытая вкладка — по случайному номеру ``tab``: работает последняя открытая.
"""
import hashlib
import secrets
import unicodedata
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import engine
from .models import ONLINE_FOR, Game, Participant

MAX_PLAYERS = 30
RETURN_FOR = timedelta(seconds=5)
NAME_LENGTH = Participant._meta.get_field('name').max_length
TAB_LENGTH = Participant._meta.get_field('tab').max_length
Status = Participant.Status


class JoinError(ValueError):
    """``finished cancelled closed full empty_name long_name name_taken``."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


# Буквы по таблице Unicode, на экране пустое место
_BLANK = set('\u115f\u1160\u2800\u3164\uffa0')
# Соединитель и варианты начертания: на вид имя с ними и без них одинаковое
_JOINERS = {0x200d: None, **dict.fromkeys(range(0xfe00, 0xfe10))}


def clean_name(raw):
    """Имя без лишних пробелов и невидимых знаков; соединитель внутри эмодзи остаётся."""
    if not isinstance(raw, str):
        return ''
    kept = ''.join(ch for ch in raw[:500] if ch not in _BLANK and (ch.isspace() or ch == '\u200d' or unicodedata.category(ch)[0] != 'C'))
    name = ' '.join(kept.split()).strip('\u200d')
    return name if any(unicodedata.category(ch)[0] in 'LNPS' for ch in name) else ''


def name_key(name):
    """Одинаковые на вид имена дают один ключ. Хэш, потому что MySQL сравнивает
    строки по своим правилам: для него равны, например, любые два эмодзи."""
    text = unicodedata.normalize('NFKC', name.translate(_JOINERS)).casefold().replace('ё', 'е')
    return hashlib.sha256(text.encode()).hexdigest()[:40]


def clean_tab(raw):
    return raw[:TAB_LENGTH] if isinstance(raw, str) else ''


def join(code, name, tab, now=None):
    """Вход по общей ссылке. Повтор из той же вкладки — тот же участник:
    ответ на первый запрос мог потеряться по дороге."""
    now = now or timezone.now()
    game = engine.tick(Game.objects.values_list('pk', flat=True).get(code=code), now)
    name, tab = clean_name(name), clean_tab(tab)
    with transaction.atomic():
        game = engine.lock(game.pk)
        if game.phase in engine.ENDED:
            raise JoinError(game.phase)
        same = game.participants.filter(name_key=name_key(name)).first() if name else None
        if same and tab and same.tab == tab and same.status == Status.JOINED:
            return same
        if refusal := entry_refusal(game):
            raise JoinError(refusal)
        if not name:
            raise JoinError('empty_name')
        if len(name) > NAME_LENGTH:
            raise JoinError('long_name')
        if same:
            raise JoinError('name_taken')
        participant = Participant.objects.create(
            game=game, name=name, name_key=name_key(name), device_token=secrets.token_urlsafe(24), tab=tab, seen_at=now)
        engine.touch(game, 'quiz', 'quiz-screen', 'quiz-host')
    return participant


def entry_refusal(game):
    """Почему по общей ссылке сейчас не войти; ``None`` — можно."""
    if game.phase in engine.ENDED:
        return game.phase
    if not game.entry_open or game.invite != Game.Invite.SHARED:
        return 'closed'
    if game.participants.exclude(status=Status.REMOVED).count() >= MAX_PLAYERS:
        return 'full'
    return None


def enter(game, device_token, tab, now):
    """Возвращение с того же телефона: новая вкладка вытесняет прежнюю (S86–S88)."""
    participant = game.participants.filter(device_token=device_token).first() if device_token else None
    if participant is None or participant.status != Status.JOINED:
        return participant
    was_online = participant.is_online(now)
    participant.tab, participant.seen_at = clean_tab(tab), now
    participant.save(update_fields=['tab', 'seen_at'])
    # Прежняя вкладка, если она открыта, узнает об этом сразу
    engine.touch(game, 'quiz' if was_online else 'quiz-host')
    return participant


def heartbeat(participant, tab, now):
    if participant.status == Status.REMOVED:
        return 'removed'
    if participant.tab != tab:
        return 'replaced'
    was_online = participant.is_online(now)
    Participant.objects.filter(pk=participant.pk, tab=tab).update(seen_at=now)
    if not was_online:
        engine.touch(participant.game, 'quiz-host')
    if participant.game.phase == Game.Phase.QUESTION:
        # Замолчавший телефон сам о себе не сообщит: это замечают остальные
        engine.close_if_answered(participant.game_id, now)
    return 'ok'


def leave(participant, tab, now):
    """Страница закрыта. Запрос приходит последним, поэтому вкладку сверяем.
    Связь гаснет через ``RETURN_FOR``: тот, кто обновил страницу, ещё вернётся,
    и вопрос не должен закрыться у него под руками."""
    until = now - ONLINE_FOR + RETURN_FOR
    Participant.objects.filter(pk=participant.pk, tab=tab, seen_at__gt=until).update(seen_at=until)


def rename(participant, raw, now):
    """Ведущий меняет имя: место, очки и ответы остаются (S139–S144)."""
    name = clean_name(raw)
    if not name:
        raise JoinError('empty_name')
    if len(name) > NAME_LENGTH:
        raise JoinError('long_name')
    with transaction.atomic():
        game = engine.lock(participant.game_id)
        active = game.participants.exclude(status=Status.REMOVED)
        if active.filter(name_key=name_key(name)).exclude(pk=participant.pk).exists():
            raise JoinError('name_taken')
        if active.filter(pk=participant.pk).update(name=name, name_key=name_key(name)):
            engine.touch(game)


def remove(participant, now):
    """Место и имя свободны, ответов в разборе и итогах нет, очки остальных
    прежние (S93, S108). Ключ телефона остаётся: по нему видно, что вас удалили."""
    with transaction.atomic():
        game = engine.lock(participant.game_id)
        removed = game.participants.exclude(status=Status.REMOVED).filter(pk=participant.pk).update(
            status=Status.REMOVED, name_key=None, seen_at=None)
        if removed:
            participant.answers.all().delete()
            participant.signals.all().delete()
            if not engine.close_if_all_in(game, now):
                engine.touch(game)
