"""Очки за раунд — чистые функции, без базы.

Правила: docs/system/game/explanation.md, раздел «Очки». Время здесь — целые
миллисекунды от открытия вопроса, счёт точный (Fraction).
"""
from dataclasses import dataclass
from fractions import Fraction

from .kinds import EXACT, _round, deviation, is_correct, price, scale
from .models import Game, Kind

FULL = 1000
STREAK_FROM = 3
STREAK_BONUS = 100


@dataclass(frozen=True)
class Entry:
    """Участник раунда; у пропустившего ``value`` и ``elapsed_ms`` — ``None``."""

    pk: int
    value: object
    elapsed_ms: int | None
    streak: int
    # Верность, посчитанная при приёме; ``None`` — посчитать здесь
    correct: bool | None = None


@dataclass(frozen=True)
class Result:
    pk: int
    correct: bool | None
    base: int
    bonus: int
    points: int
    streak: int
    # Место по скорости среди верных; у единственного верного его нет
    speed_place: int | None
    only: bool


def speed(elapsed_ms, seconds):
    """1000 в первой четверти времени, дальше ровно до 500 к концу."""
    total = seconds * 1000
    quarter = Fraction(total, 4)
    late = min(max(elapsed_ms, 0), total) - quarter
    return FULL if late <= 0 else _round(FULL - 500 * late / (total - quarter))


def open_hints(q, elapsed_ms):
    """Сколько подсказок открыто: первая сразу, остальные через равные промежутки."""
    count = len(q['data']['hints'])
    return min(count, max(elapsed_ms, 0) * count // (q['seconds'] * 1000) + 1)


def _exact_base(q, mode, entry):
    if q['kind'] == Kind.HINTS:
        return price(q, open_hints(q, entry.elapsed_ms))
    return speed(entry.elapsed_ms, q['seconds']) if mode == Game.Scoring.SPEED else FULL


def _nearest_bases(q, entries):
    """Точный ответ — 1000, остальные — от 800 до 0 с равным шагом по местам."""
    gaps = {entry.pk: deviation(q, entry.value) for entry in entries}
    missed = sorted(gap for gap in gaps.values() if gap)
    last = len(missed) - 1
    return {pk: FULL if not gap else 800 if last == 0 else _round(Fraction(800 * (last - missed.index(gap)), last))
            for pk, gap in gaps.items()}


def _estimate_base(q, entry):
    return max(0, _round(FULL * (1 - deviation(q, entry.value) / (scale(q) / 4))))


def score_round(q, mode, players):
    answered = [entry for entry in players if entry.value is not None]
    exact = q['kind'] in EXACT
    right = {e.pk: e.elapsed_ms for e in answered
             if exact and (is_correct(q, e.value) if e.correct is None else e.correct)}
    if exact:
        bases = {e.pk: _exact_base(q, mode, e) for e in answered if e.pk in right}
    elif q['kind'] == Kind.NEAREST:
        bases = _nearest_bases(q, answered)
    elif q['kind'] == Kind.ESTIMATE:
        bases = {e.pk: _estimate_base(q, e) for e in answered}
    else:
        bases = {}

    results = []
    for entry in players:
        correct = entry.pk in right if exact else None
        base = bases.get(entry.pk, 0) * (2 if q['double'] else 1)
        streak = entry.streak if not exact else entry.streak + 1 if correct else 0
        bonus = STREAK_BONUS if correct and streak >= STREAK_FROM else 0
        only = bool(correct) and len(right) == 1
        place = None
        if correct and not only:
            place = 1 + sum(ms < entry.elapsed_ms for ms in right.values())
        results.append(Result(entry.pk, correct, base, bonus, base + bonus, streak, place, only))
    return results
