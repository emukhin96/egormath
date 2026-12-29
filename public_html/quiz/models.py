"""Данные викторин. Названия и связи — docs/system/game/{glossary,links}.md.

Набор хранит вопросы, игра хранит события: при запуске каждый вопрос
копируется в раунд (``Round.snapshot``), поэтому правка набора не меняет
созданных игр (L7, L16).
"""
from datetime import timedelta

from django.conf import settings
from django.db import models

# Телефон напоминает о себе раз в 10 секунд; молчит дольше — связи нет (S90)
ONLINE_FOR = timedelta(seconds=25)


class QuizImage(models.Model):
    """Картинка вопроса: исходник и копия до 2000 точек. Файл живёт, пока на
    него ссылается хотя бы один вопрос или раунд (L15, S128)."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='quiz_images')
    token = models.CharField(max_length=43, unique=True)
    original = models.FileField(upload_to='quiz/%Y/%m/')
    copy = models.FileField(upload_to='quiz/%Y/%m/')
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class QuizSet(models.Model):
    """Набор. ``version`` растёт при каждом сохранении: по ней видно правку
    в другом окне (S17). ``is_ready`` — у набора нет ошибок, его можно запустить."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='quiz_sets')
    title = models.CharField('Название', max_length=120, blank=True)
    version = models.PositiveIntegerField(default=1)
    is_ready = models.BooleanField(default=False)
    # Окно редактора, которое сохраняло последним: если ответ сервера до него
    # не дошёл, оно повторит со старой версией, и это не правка в другом окне
    editor = models.CharField(max_length=36, blank=True)
    # Номер правки в этом окне: запоздавший старый запрос узнаётся по меньшему
    editor_rev = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Набор'
        verbose_name_plural = 'Наборы'
        ordering = ['-updated_at']

    def __str__(self):
        return self.title or 'Без названия'


class Kind(models.TextChoices):
    TRUE_FALSE = 'tf', 'Верно или неверно'
    ONE = 'one', 'Один вариант'
    NUMBER = 'num', 'Число'
    NEAREST = 'near', 'Ближе всех'
    ESTIMATE = 'est', 'Прикидка'
    ERROR = 'err', 'Где ошибка'
    COUNTER = 'ctr', 'Контрпример'
    HINTS = 'hint', 'Подсказки'
    WORD = 'word', 'Слово'
    LIST = 'list', 'Список'
    MASK = 'mask', 'Ответ формулой'
    POLL = 'poll', 'Опрос'


class Question(models.Model):
    """Вопрос набора. Поля ``data`` у каждого типа свои — quiz/kinds.py."""

    quiz_set = models.ForeignKey(QuizSet, on_delete=models.CASCADE, related_name='questions')
    order = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=4, choices=Kind.choices)
    text = models.TextField(blank=True)
    seconds = models.PositiveSmallIntegerField(default=20)
    double = models.BooleanField(default=False)
    explanation = models.TextField(blank=True)
    data = models.JSONField(default=dict)
    image = models.ForeignKey(QuizImage, null=True, blank=True, on_delete=models.PROTECT, related_name='questions')
    # Ошибки последнего сохранения: формулы проверяет KaTeX в браузере, сервер
    # восстановить этот список сам не может
    problems = models.JSONField(default=list)

    class Meta:
        verbose_name = 'Вопрос'
        verbose_name_plural = 'Вопросы'
        ordering = ['order', 'pk']


class Game(models.Model):
    class Phase(models.TextChoices):
        LOBBY = 'lobby', 'Сбор'
        QUESTION = 'question', 'Вопрос'
        REVIEW = 'review', 'Разбор'
        TABLE = 'table', 'Таблица'
        FINISHED = 'finished', 'Завершена'
        CANCELLED = 'cancelled', 'Отменена'

    class Invite(models.TextChoices):
        SHARED = 'shared', 'Общая ссылка'
        PERSONAL = 'personal', 'Личные ссылки'

    class Scoring(models.TextChoices):
        SPEED = 'speed', 'За скорость'
        EXACT = 'exact', 'За точность'

    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='quiz_games')
    source = models.ForeignKey(QuizSet, null=True, blank=True, on_delete=models.SET_NULL, related_name='games')
    title = models.CharField(max_length=120)
    code = models.CharField('Общая ссылка', max_length=8, unique=True)
    screen_token = models.CharField('Общий экран', max_length=43, null=True, unique=True)
    invite = models.CharField(max_length=8, choices=Invite.choices, default=Invite.SHARED)
    scoring = models.CharField(max_length=5, choices=Scoring.choices, default=Scoring.SPEED)
    phase = models.CharField(max_length=9, choices=Phase.choices, default=Phase.LOBBY)
    round_no = models.PositiveSmallIntegerField(default=0)
    entry_open = models.BooleanField(default=True)
    # Контроль (quiz/watch.py): выбирают при запуске
    lock_on_leave = models.BooleanField(default=True)
    swap_numbers = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    phase_at = models.DateTimeField(auto_now_add=True)
    # Последняя команда ведущего (S58) и последний признак связи с ним (S48)
    command_at = models.DateTimeField(null=True, blank=True)
    host_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Игра'
        verbose_name_plural = 'Игры'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['phase', 'phase_at'], name='quiz_game_phase_at')]


class Round(models.Model):
    """Копия вопроса внутри игры. ``voided`` — раунд прерван и не входит
    в итоги (S52)."""

    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name='rounds')
    no = models.PositiveSmallIntegerField()
    snapshot = models.JSONField()
    image = models.ForeignKey(QuizImage, null=True, blank=True, on_delete=models.PROTECT, related_name='rounds')
    opens_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    voided = models.BooleanField(default=False)
    # Ведущий пропустил вопрос: в итоги он не входит, но игра шла дальше
    skipped = models.BooleanField(default=False)

    class Meta:
        ordering = ['no']
        constraints = [models.UniqueConstraint(fields=['game', 'no'], name='quiz_round_no')]


class Participant(models.Model):
    """Имя в одной игре. ``name_key`` — имя для сравнения; у удалённого
    ``NULL``, поэтому имя свободно, а уникальность держит база (S93)."""

    class Status(models.TextChoices):
        INVITED = 'invited', 'Приглашён'
        JOINED = 'joined', 'Вошёл'
        REMOVED = 'removed', 'Удалён'

    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name='participants')
    name = models.CharField(max_length=20)
    name_key = models.CharField(max_length=60, null=True, blank=True)
    link_token = models.CharField('Личная ссылка', max_length=43, null=True, blank=True, unique=True)
    device_token = models.CharField(max_length=43, null=True, blank=True, unique=True)
    # Открытая вкладка: работает последняя, прежняя отключается (S79, S87)
    tab = models.CharField(max_length=36, blank=True)
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.JOINED)
    seen_at = models.DateTimeField(null=True, blank=True)
    score = models.PositiveIntegerField(default=0)
    prev_score = models.PositiveIntegerField(default=0)
    streak = models.PositiveSmallIntegerField(default=0)
    # Раунд, закрытый для участника после ухода со страницы; 0 — такого нет
    locked_round = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = 'Участник'
        verbose_name_plural = 'Участники'
        ordering = ['pk']
        constraints = [models.UniqueConstraint(fields=['game', 'name_key'], name='quiz_participant_name')]

    def is_online(self, now):
        return self.status == self.Status.JOINED and self.seen_at is not None and now - self.seen_at <= ONLINE_FOR


class Answer(models.Model):
    """Засчитан первый ответ, это держит уникальность в базе (S95).
    ``correct`` — ``None`` у вопросов без верных и неверных ответов."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name='answers')
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name='answers')
    value = models.JSONField()
    received_at = models.DateTimeField()
    elapsed_ms = models.PositiveIntegerField()
    correct = models.BooleanField(null=True)
    base = models.PositiveSmallIntegerField(default=0)
    bonus = models.PositiveSmallIntegerField(default=0)
    points = models.PositiveSmallIntegerField(default=0)
    speed_place = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['round', 'participant'], name='quiz_one_answer')]


class Signal(models.Model):
    """Копирование текста вопроса или уход со страницы (quiz/watch.py).
    ``swapped`` — что попало в буфер вместо ``text`` при подмене чисел."""

    class Kind(models.TextChoices):
        COPY = 'copy', 'Копирование'
        LEAVE = 'leave', 'Уход со страницы'

    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name='signals')
    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name='signals')
    kind = models.CharField(max_length=5, choices=Kind.choices)
    key = models.CharField(max_length=36)
    at = models.DateTimeField()
    text = models.TextField(blank=True)
    swapped = models.TextField(blank=True)

    class Meta:
        ordering = ['at', 'pk']
        constraints = [models.UniqueConstraint(fields=['participant', 'key'], name='quiz_signal_key')]
