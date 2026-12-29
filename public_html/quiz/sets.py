"""Хранение наборов: создание, сохранение целиком, копия, удаление.

Редактор присылает весь набор одним JSON:
``{title, editor, rev, questions: [{kind, text, seconds, double, explanation, data,
image_token}], bad_formulas: [номера вопросов]}``. Набор с ошибками тоже
сохраняется, но запустить его нельзя (S13).
"""
import time
from dataclasses import dataclass, field
from datetime import datetime

from django.db import transaction

from . import kinds
from .models import Kind, Question, QuizImage, QuizSet

MAX_QUESTIONS = 50
# Пределы хранения, а не правила для автора: дальше запрос отклоняется целиком
HARD_QUESTIONS = 200
HARD_TEXT = 20_000
# Сколько всего считать контрпримеры за одно сохранение: процесс общий с сайтом
CHECK_SECONDS = 3
TITLE_LENGTH = QuizSet._meta.get_field('title').max_length
COPY_SUFFIX = ' копия'


class BadPayload(ValueError):
    """Такой JSON редактор прислать не мог."""


@dataclass
class SaveResult:
    version: int
    conflict: bool = False
    errors: dict[int, list[str]] = field(default_factory=dict)
    set_errors: list[str] = field(default_factory=list)
    saved_at: datetime | None = None

    @property
    def ready(self):
        return not (self.conflict or self.errors or self.set_errors)


def create(owner, title=''):
    return QuizSet.objects.create(owner=owner, title=title)


def as_dict(question):
    """Вопрос набора в том виде, с которым работает quiz/kinds.py."""
    return {name: getattr(question, name)
            for name in ('kind', 'text', 'seconds', 'double', 'explanation', 'data')}


def save(quiz_set, version, payload):
    """Записывает набор, если с версии ``version`` его никто не менял."""
    title, editor, rev, questions, bad = _parse(payload)
    images = _images(quiz_set.owner_id, questions)
    rows, found, deadline = [], {}, time.monotonic() + CHECK_SECONDS
    # Ошибки считаем до транзакции: подбор контрпримеров бывает долгим
    for i, (question, token) in enumerate(questions):
        row = Question(quiz_set=quiz_set, order=i, image=images.get(token), **question)
        row.problems = kinds.errors(question, hurry=time.monotonic() > deadline)
        if i in bad:
            row.problems.append('Исправьте формулу')
        if token and token not in images:
            row.problems.append('Картинка не нашлась, выберите её ещё раз')
        if row.problems:
            found[i] = row.problems
        rows.append(row)
    result = SaveResult(version, errors=found, set_errors=set_errors(title, len(rows)))
    with transaction.atomic():
        current = QuizSet.objects.select_for_update().get(pk=quiz_set.pk)
        # Повтор из того же окна — не правка в другом, но запоздавший старый запрос
        # не должен затереть новый текст
        same_window = editor and editor == current.editor and rev >= current.editor_rev
        if current.version != version and not same_window:
            return SaveResult(current.version, conflict=True)
        current.questions.all().delete()
        Question.objects.bulk_create(rows)
        current.title, current.is_ready = title, result.ready
        current.editor, current.editor_rev = editor, rev
        current.version += 1
        current.save()
    result.version, result.saved_at = current.version, current.updated_at
    return result


def set_errors(title, count):
    found = []
    if not title:
        found.append('Введите название')
    if not count:
        found.append('Добавьте вопрос')
    if count > MAX_QUESTIONS:
        found.append(f'Не больше {MAX_QUESTIONS} вопросов')
    return found


def copy(quiz_set):
    with transaction.atomic():
        quiz_set = QuizSet.objects.select_for_update().get(pk=quiz_set.pk)
        copied = QuizSet.objects.create(owner=quiz_set.owner, title=copy_title(quiz_set.title),
                                        is_ready=quiz_set.is_ready)
        rows = list(quiz_set.questions.all())
        for row in rows:
            row.pk, row.quiz_set = None, copied
            row._state.adding = True
        Question.objects.bulk_create(rows)
    return copied


def create_from(owner, payload):
    """Правки из окна, которое опоздало сохранить, — отдельным набором (S17)."""
    if not isinstance(payload, dict):
        raise BadPayload('нужен объект')
    with transaction.atomic():
        quiz_set = create(owner)
        save(quiz_set, quiz_set.version, {**payload, 'title': copy_title(clean_text(payload.get('title')))})
    return quiz_set


def copy_title(title):
    return title[:TITLE_LENGTH - len(COPY_SUFFIX)] + COPY_SUFFIX


def delete(quiz_set):
    quiz_set.delete()


def clean_text(value):
    """Строка, которую примет база: без нулевых знаков и половинок эмодзи."""
    if not isinstance(value, str):
        return ''
    if len(value) > HARD_TEXT:
        raise BadPayload('слишком длинный текст')
    return value.replace('\x00', '').encode('utf-8', 'ignore').decode('utf-8')


def _parse(payload):
    if not isinstance(payload, dict):
        raise BadPayload('нужен объект')
    raw, bad = payload.get('questions'), payload.get('bad_formulas', [])
    if not isinstance(raw, list) or len(raw) > HARD_QUESTIONS or not isinstance(bad, list):
        raise BadPayload('нужны списки')
    title = clean_text(payload.get('title')).strip()[:TITLE_LENGTH]
    questions = [_question(item) for item in raw]
    rev = payload.get('rev')
    rev = rev if type(rev) is int and 0 <= rev < 2 ** 31 else 0
    return title, clean_text(payload.get('editor'))[:36], rev, questions, {i for i in bad if isinstance(i, int)}


def _question(item):
    if not isinstance(item, dict) or item.get('kind') not in Kind.values:
        raise BadPayload('неизвестный тип вопроса')
    seconds, kind = item.get('seconds'), item['kind']
    token = item.get('image_token')
    return {
        'kind': kind,
        'text': clean_text(item.get('text')),
        # 0 — «не задано»: об этом скажет kinds.errors
        'seconds': seconds if type(seconds) is int and 0 <= seconds <= 1000 else 0,
        'double': item.get('double') is True,
        'explanation': clean_text(item.get('explanation')),
        'data': kinds.clean_data(kind, item.get('data'), clean_text),
    }, clean_text(token) or None


def _images(owner_id, questions):
    tokens = {token for _, token in questions if token}
    return {image.token: image for image in QuizImage.objects.filter(owner_id=owner_id, token__in=tokens)}
