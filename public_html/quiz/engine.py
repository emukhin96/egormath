"""Ход игры: запуск, команды ведущего, сроки.

Таблица переходов — docs/system/game/states.md, S22–S70. Игру двигает ведущий,
время считает сервер. Отдельного процесса с таймером нет: просроченный переход
делает ``tick`` при первом же запросе любого экрана и ставит ему время срока,
а не время запроса.

Каждое изменение идёт под блокировкой строки игры, поэтому шаги, ответы и вход
участников не накладываются друг на друга.
"""
import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from livefile import files as livefiles

from . import scoring, sets
from .models import Game, Kind, Participant, QuizSet, Round

P = Game.Phase
# За это время все экраны узнают о вопросе и покажут его одновременно
OPEN_LEAD = timedelta(seconds=2)
# Столько после конца времени ждём ответы, которые нажали вовремя, но связь их задержала
DELIVERY = timedelta(seconds=2)
LOBBY_TTL = timedelta(days=7)
IDLE_TTL = timedelta(hours=3)
MIN_PLAYERS = 2
CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
CODE_LENGTH = 4
SCREENS = ('quiz', 'quiz-screen', 'quiz-host')
ENDED = (P.FINISHED, P.CANCELLED)
COMMANDS = ('start', 'next', 'close', 'finish', 'cancel', 'open_entry', 'close_entry', 'skip')
MIN_SECONDS, MAX_SECONDS = 5, 300


class NotReady(ValueError):
    """Набор с ошибками запустить нельзя (S20)."""


# --- Запуск ---

def create_game(quiz_set, invite, mode, **watch):
    """``watch`` — настройки контроля: ``lock_on_leave``, ``swap_numbers``."""
    with transaction.atomic():
        quiz_set = QuizSet.objects.select_for_update().get(pk=quiz_set.pk)
        if not quiz_set.is_ready:
            raise NotReady
        game = _new_game(host=quiz_set.owner, source=quiz_set, title=quiz_set.title, invite=invite, scoring=mode,
                         screen_token=secrets.token_urlsafe(16), **watch)
        Round.objects.bulk_create(
            Round(game=game, no=no, snapshot=sets.as_dict(question), image_id=question.image_id)
            for no, question in enumerate(quiz_set.questions.all(), 1))
    return game


def _new_game(**fields):
    for _ in range(20):
        code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        try:
            with transaction.atomic():
                return Game.objects.create(code=code, **fields)
        except IntegrityError:
            continue
    raise RuntimeError('не нашлось свободного кода игры')


# --- Общее ---

def lock(game_id):
    """Строка игры до конца транзакции; только внутри ``atomic``."""
    return Game.objects.select_for_update().get(pk=game_id)


def touch(game, *who):
    """Сообщить экранам, что состояние изменилось: без ``who`` — всем."""
    for kind in who or SCREENS:
        livefiles.touch(kind, game.pk)


def current_round(game):
    return Round.objects.get(game=game, no=game.round_no)


def hints_opened(rnd, now):
    """Сколько подсказок уже видно (S129)."""
    return scoring.open_hints(rnd.snapshot, elapsed_ms(rnd, now)) if rnd.snapshot['kind'] == Kind.HINTS else 0


def next_hint_at(rnd, now):
    if rnd.snapshot['kind'] != Kind.HINTS:
        return None
    opened, total = hints_opened(rnd, now), len(rnd.snapshot['data']['hints'])
    # Вверх до миллисекунды: в этот момент подсказка уже открыта
    step = -(-rnd.snapshot['seconds'] * 1000 * opened // total)
    return rnd.opens_at + timedelta(milliseconds=step) if opened < total else None


def elapsed_ms(rnd, now):
    return max(0, (now - rnd.opens_at) // timedelta(milliseconds=1))


# --- Сроки ---

def tick(game_id, now=None):
    """Состояние игры с учётом сроков. Без просрочки — один запрос к базе."""
    now = now or timezone.now()
    closes = Round.objects.filter(game=OuterRef('pk'), no=OuterRef('round_no')).values('closes_at')
    game = Game.objects.annotate(round_closes_at=Subquery(closes)).get(pk=game_id)
    if not _overdue(game, game.round_closes_at, now):
        return game
    with transaction.atomic():
        game = lock(game_id)
        _catch_up(game, now)
    return game


def _overdue(game, closes_at, now):
    if game.phase == P.LOBBY:
        return now >= game.created_at + LOBBY_TTL
    if game.phase == P.QUESTION:
        return now >= closes_at + DELIVERY
    if game.phase in (P.REVIEW, P.TABLE):
        return now >= game.command_at + IDLE_TTL
    return False


def _catch_up(game, now):
    """Все просроченные переходы подряд, каждый — временем своего срока."""
    while _overdue(game, closes := current_round(game).closes_at if game.phase == P.QUESTION else None, now):
        if game.phase == P.LOBBY:
            _move(game, P.CANCELLED, game.created_at + LOBBY_TTL)
        elif game.phase == P.QUESTION:
            close_round(game, closes + DELIVERY)
        else:
            _move(game, P.FINISHED, game.command_at + IDLE_TTL)


# --- Переходы; игра уже заблокирована ---

def _move(game, phase, now):
    game.phase, game.phase_at = phase, now
    game.save(update_fields=['phase', 'phase_at', 'round_no', 'command_at'])
    touch(game)


def _open_round(game, now):
    game.round_no += 1
    rnd = current_round(game)
    rnd.opens_at = now + OPEN_LEAD
    rnd.closes_at = rnd.opens_at + timedelta(seconds=rnd.snapshot['seconds'])
    rnd.save(update_fields=['opens_at', 'closes_at'])
    _move(game, P.QUESTION, now)


def close_round(game, now):
    """Закрыть приём и поставить очки: ответ либо оценён здесь, либо отклонён."""
    rnd = current_round(game)
    rnd.closed_at = now
    rnd.save(update_fields=['closed_at'])
    answers = {answer.participant_id: answer for answer in rnd.answers.all()}
    players = {p.pk: p for p in game.participants.filter(status=Participant.Status.JOINED)}
    entries = [scoring.Entry(pk, answers[pk].value, answers[pk].elapsed_ms, p.streak, answers[pk].correct)
               if pk in answers
               else scoring.Entry(pk, None, None, p.streak) for pk, p in players.items()]
    for result in scoring.score_round(rnd.snapshot, game.scoring, entries):
        player = players[result.pk]
        player.prev_score, player.score, player.streak = player.score, player.score + result.points, result.streak
        if answer := answers.get(result.pk):
            for name in ('correct', 'base', 'bonus', 'points', 'speed_place'):
                setattr(answer, name, getattr(result, name))
    Participant.objects.bulk_update(players.values(), ['prev_score', 'score', 'streak'])
    rnd.answers.bulk_update(answers.values(), ['correct', 'base', 'bonus', 'points', 'speed_place'])
    _move(game, P.REVIEW, now)


def close_if_answered(game_id, now):
    """Все на связи ответили — ждать конца времени незачем (S29)."""
    with transaction.atomic():
        game = lock(game_id)
        return close_if_all_in(game, now)


def close_if_all_in(game, now):
    if game.phase != P.QUESTION:
        return False
    rnd = current_round(game)
    if not rnd.opens_at <= now < rnd.closes_at + DELIVERY:
        return False
    answered = set(rnd.answers.values_list('participant_id', flat=True))
    waiting = any(p.is_online(now) and p.pk not in answered
                  for p in game.participants.filter(status=Participant.Status.JOINED))
    if not answered or waiting:
        return False
    close_round(game, now)
    return True


# --- Команды ведущего ---

def command(game_id, name, seen_phase, seen_round, now=None):
    """Команда содержит состояние, которое видел ведущий. Если игра уже ушла
    дальше, это повтор: он ничего не меняет (S40–S45)."""
    if name not in COMMANDS:
        raise ValueError(name)
    now = now or timezone.now()
    with transaction.atomic():
        game = lock(game_id)
        _catch_up(game, now)
        if (game.phase, game.round_no) == (seen_phase, seen_round):
            _run(game, name, now)
    return game


def upcoming(game):
    """Вопрос, который откроет следующая команда ведущего: до его открытия
    ведущий меняет время и может его пропустить (S163–S176)."""
    if game.phase in (P.LOBBY, P.TABLE) or game.phase == P.REVIEW and current_round(game).snapshot['kind'] == Kind.POLL:
        return Round.objects.filter(game=game, no=game.round_no + 1).select_related('image').first()
    return None


def set_time(game_id, seconds, seen_phase, seen_round, now=None):
    """Другое время следующего вопроса. Набор не меняется, только раунд."""
    if type(seconds) is not int or not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError('время')
    now = now or timezone.now()
    with transaction.atomic():
        game = lock(game_id)
        _catch_up(game, now)
        rnd = upcoming(game)
        if rnd and (game.phase, game.round_no) == (seen_phase, seen_round):
            rnd.snapshot['seconds'] = seconds
            rnd.save(update_fields=['snapshot'])
            game.command_at = now
            game.save(update_fields=['command_at'])
            touch(game, 'quiz-host')


def _skip(game, now):
    rounds = Round.objects.filter(game=game)
    if game.phase == P.QUESTION:
        _void_round(game, now)
    elif upcoming(game) and not (game.phase == P.LOBBY and not rounds.filter(no__gt=game.round_no + 1).exists()):
        game.round_no += 1
        rounds.filter(no=game.round_no).update(voided=True, closed_at=now)
    else:
        return
    rounds.filter(no=game.round_no).update(skipped=True)
    if not rounds.filter(no__gt=game.round_no).exists():
        _move(game, P.FINISHED, now)
    else:
        _move(game, P.LOBBY if game.phase == P.LOBBY else P.TABLE, now)


def _run(game, name, now):
    phase = game.phase
    if name in ('open_entry', 'close_entry'):
        opened = name == 'open_entry'
        if phase not in ENDED and game.entry_open != opened:
            game.entry_open, game.command_at = opened, now
            game.save(update_fields=['entry_open', 'command_at'])
            touch(game)
        return
    game.command_at = now
    if name == 'start' and phase == P.LOBBY:
        if game.participants.filter(status=Participant.Status.JOINED).count() >= MIN_PLAYERS:
            _open_round(game, now)
    elif name == 'close' and phase == P.QUESTION:
        close_round(game, now)
    elif name == 'next' and phase == P.REVIEW:
        if not game.rounds.filter(no__gt=game.round_no).exists():
            _move(game, P.FINISHED, now)
        elif current_round(game).snapshot['kind'] == Kind.POLL:
            _open_round(game, now)
        else:
            _move(game, P.TABLE, now)
    elif name == 'next' and phase == P.TABLE:
        _open_round(game, now)
    elif name == 'skip':
        _skip(game, now)
    elif name == 'cancel' and phase == P.LOBBY:
        _move(game, P.CANCELLED, now)
    elif name == 'finish' and phase in (P.QUESTION, P.REVIEW, P.TABLE):
        if phase == P.QUESTION:
            _void_round(game, now)
        _move(game, P.FINISHED, now)


def _void_round(game, now):
    """Открытый раунд прерван: ответы исчезают, очков за него нет (S52, S106)."""
    rnd = current_round(game)
    rnd.voided, rnd.closed_at = True, now
    rnd.save(update_fields=['voided', 'closed_at'])
    rnd.answers.all().delete()
