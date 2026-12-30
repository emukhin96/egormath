"""Что получает каждый экран: телефон, общий экран, пульт.

Правило одно: верный ответ, закрытые подсказки и число ответивших попадают
на телефон и общий экран только после закрытия приёма (explanation.md,
«Кто что видит»). Поэтому вопрос собирает ``kinds.public``, а всё, что
раскрывает ответ, добавляют только ветки разбора и пульт.
"""
from collections import Counter
from fractions import Fraction

from . import engine, images, kinds, scoring, watch
from .models import ONLINE_FOR, Answer, Game, Kind, Participant, Round, Signal

P = Game.Phase
Status = Participant.Status


def _ms(moment):
    return moment and int(moment.timestamp() * 1000)


def _people(game):
    return list(game.participants.filter(status=Status.JOINED))


def _place(people, score, field='score'):
    return 1 + sum(getattr(p, field) > score for p in people)


def _question(rnd, opened):
    return {**kinds.public(rnd.snapshot, opened), 'image': rnd.image and images.public(rnd.image)}


def _answer(q):
    """Верный ответ. Число — и дробью для шкалы, и так, как его записал автор."""
    shown = kinds.reveal(q)
    if q['kind'] in (Kind.NUMBER, Kind.NEAREST, Kind.ESTIMATE, Kind.HINTS) and not kinds.mask_text(q):
        shown['written'] = q['data']['answer']
    return shown


def _common(game, now):
    """Общая часть и текущий раунд. До начала и после конца раунда нет."""
    state = {'server_now': _ms(now), 'title': game.title, 'phase': game.phase, 'round_no': game.round_no,
             'rounds': 0, 'opens_at': None, 'closes_at': None, 'accepts_until': None, 'hint_at': None, 'question': None, 'next_image': None}
    # Текущий раунд и следующий: у него нужна только картинка и анонс на пульте
    near = {r.no: r for r in game.rounds.select_related('image').filter(no__in=(game.round_no, game.round_no + 1))}
    state['rounds'] = game.rounds.count()
    rnd, following = near.get(game.round_no), near.get(game.round_no + 1)
    if game.phase == P.QUESTION:
        state.update(opens_at=_ms(rnd.opens_at), closes_at=_ms(rnd.closes_at), accepts_until=_ms(rnd.closes_at + engine.DELIVERY),
                     hint_at=_ms(engine.next_hint_at(rnd, now)), question=_question(rnd, engine.hints_opened(rnd, now)))
    elif game.phase == P.REVIEW:
        state['question'] = _question(rnd, len(rnd.snapshot['data'].get('hints', ())))
        state['answer'] = _answer(rnd.snapshot)
    after_poll = game.phase == P.REVIEW and rnd.snapshot['kind'] == Kind.POLL
    if following and following.image and (game.phase == P.TABLE or after_poll):
        state['next_image'] = images.public(following.image)
    return state, rnd, following


# --- Телефон ---

def visitor(game, refusal, now):
    """Телефон, с которого ещё не входили."""
    return {'status': 'join', 'server_now': _ms(now), 'title': game.title, 'phase': game.phase, 'refusal': refusal}


def player(game, participant, now):
    state, rnd, _ = _common(game, now)
    people = _people(game)
    state.update(status='in', host_offline=host_offline(game, now), me=_me(participant, people))
    if game.phase == P.LOBBY:
        state['joined'] = len(people)
    elif watch.is_locked(game, participant):
        # Закрытый вопрос не приходит на телефон вовсе (S145)
        state.update(locked=True, question=None)
    elif game.phase in (P.QUESTION, P.REVIEW):
        answer = rnd.answers.filter(participant=participant).first()
        # Свой ответ виден сразу, оценка — после закрытия приёма
        state['value'] = answer and kinds.display(rnd.snapshot, answer.value)
        if game.phase == P.REVIEW:
            state['result'] = answer and {
                'correct': answer.correct, 'base': answer.base, 'bonus': answer.bonus, 'points': answer.points,
                'speed_place': answer.speed_place, 'only': answer.correct is True and answer.speed_place is None}
    elif game.phase == P.FINISHED:
        state['summary'] = _summary(game, participant)
    return state


def _me(participant, people):
    me = next((p for p in people if p.pk == participant.pk), participant)
    ahead = min((p for p in people if p.score > me.score), key=lambda p: p.score, default=None)
    return {'name': me.name, 'score': me.score, 'streak': me.streak, 'place': _place(people, me.score),
            'ahead': ahead and {'name': ahead.name, 'score': ahead.score}}


def host_offline(game, now):
    """Без ведущего игра стоит только в разборе и таблице (S46–S50)."""
    if game.phase not in (P.REVIEW, P.TABLE):
        return False
    return game.host_seen_at is None or now - game.host_seen_at > ONLINE_FOR


def _played(game):
    return game.rounds.filter(closed_at__isnull=False, voided=False)


def _summary(game, participant):
    given = {a.round_id: a for a in Answer.objects.filter(participant=participant, round__game=game)}
    exact = [r for r in _played(game) if r.snapshot['kind'] in kinds.EXACT]
    right = {pk for pk, answer in given.items() if answer.correct}
    return {
        'right': sum(r.pk in right for r in exact), 'total': len(exact),
        'voided': next(iter(game.rounds.filter(voided=True, skipped=False).values_list('no', flat=True)), None),
        'mistakes': [{'question': kinds.public(r.snapshot, 0), 'answer': _answer(r.snapshot),
                      'value': kinds.display(r.snapshot, given[r.pk].value) if r.pk in given else None} for r in exact if r.pk not in right],
    }


# --- Общий экран ---

def screen(game, now):
    state, rnd, _ = _common(game, now)
    people = _people(game)
    if game.phase == P.LOBBY:
        state.update(entry_open=game.entry_open, names=[p.name for p in people])
    elif game.phase == P.REVIEW:
        state['review'] = _review(rnd, people)
    elif game.phase == P.TABLE:
        state['table'] = _table(people)
    elif game.phase == P.FINISHED:
        state['podium'] = [_row(p, people) for p in _by_score(people)[:3]]
    return state


def _by_score(people):
    return sorted(people, key=lambda p: -p.score)


def _row(p, people):
    return {'place': _place(people, p.score), 'name': p.name, 'score': p.score}


def _table(people):
    """Пять лучших; рост отмечен у тех, кто поднялся выше всех."""
    places = {p.pk: _place(people, p.score) for p in people}
    growth = {p.pk: _place(people, p.prev_score, 'prev_score') - places[p.pk] for p in people}
    # До первого раунда мест не было, значит и расти было неоткуда
    best = max(growth.values(), default=0) if any(p.prev_score for p in people) else 0
    return [{**_row(p, people), 'up': best if best > 0 and growth[p.pk] == best else 0} for p in _by_score(people)[:5]]


def _review(rnd, people):
    """Ответы всех участников на разборе — у каждого типа свой вид."""
    q, names = rnd.snapshot, {p.pk: p.name for p in people}
    given = [a for a in rnd.answers.order_by('received_at', 'pk') if a.participant_id in names]
    kind, shown = q['kind'], {'total': len(people)}
    if kind in kinds.CHOICE:
        tally = Counter(a.value for a in given)
        shown['counts'] = [tally[i] for i in range(len(kinds.options(q)))]
    elif kind in (Kind.NUMBER, Kind.WORD, Kind.LIST, Kind.MASK):
        shown['right'] = sum(a.correct is True for a in given)
    elif kind in (Kind.NEAREST, Kind.ESTIMATE):
        best = sorted(given, key=lambda a: kinds.deviation(q, a.value))
        shown['best'] = [{'name': names[a.participant_id], 'value': float(Fraction(a.value)), 'points': a.points}
                         for a in best[:8 if kind == Kind.ESTIMATE else 5]]
        if kind == Kind.ESTIMATE:
            shown['all'] = [float(Fraction(a.value)) for a in given]
    elif kind == Kind.COUNTER:
        found = {}
        for a in given:
            if a.correct:
                found.setdefault(a.value, []).append(names[a.participant_id])
        shown['found'] = [{'value': value, 'names': who}
                          for value, who in sorted(found.items(), key=lambda item: -len(item[1]))[:5]]
    elif kind == Kind.HINTS:
        shown['hints'] = [{'price': kinds.price(q, i) * (2 if q['double'] else 1), 'names': []}
                          for i in range(1, len(q['data']['hints']) + 1)]
        for a in given:
            if a.correct:
                shown['hints'][scoring.open_hints(q, a.elapsed_ms) - 1]['names'].append(names[a.participant_id])
    return shown


# --- Пульт ---

def host(game, now):
    state, rnd, _ = _common(game, now)
    people = _people(game)
    given = {a.participant_id: a for a in rnd.answers.all()} if game.phase in (P.QUESTION, P.REVIEW) else {}
    signals = _signals(game)
    state.update(entry_open=game.entry_open, can_start=len(people) >= engine.MIN_PLAYERS, people=[
        {'id': p.pk, 'name': p.name, 'online': p.is_online(now), 'answered': p.pk in given,
         'locked': watch.is_locked(game, p), 'signals': signals.get(p.pk, []),
         **({'value': kinds.display(rnd.snapshot, given[p.pk].value), 'correct': given[p.pk].correct, 'points': given[p.pk].points}
            if p.pk in given else {})} for p in people])
    if game.phase == P.QUESTION:
        # Ведущий видит ответ сразу, поэтому пульт участникам не показывают
        state['answer'] = _answer(rnd.snapshot)
    elif game.phase == P.FINISHED:
        state['shares'] = _shares(game, len(people))
    if following := engine.upcoming(game):
        q = following.snapshot
        # Ответ и решение следующего вопроса ведущий читает заранее
        state['next'] = {'no': following.no, 'question': _question(following, 0), 'answer': _answer(q),
                         'label': Kind(q['kind']).label, 'seconds': q['seconds'], 'double': q['double']}
    return state


def _signals(game):
    """Что заметил контроль, по участникам (S145–S162)."""
    found = {}
    for s in Signal.objects.filter(participant__game=game).select_related('round').only(
            'participant_id', 'kind', 'text', 'swapped', 'round__no'):
        found.setdefault(s.participant_id, []).append(
            {'kind': s.kind, 'round_no': s.round.no, 'text': s.text, 'swapped': s.swapped})
    return found


def _shares(game, total):
    """Доля верных ответов по вопросам, сначала самые трудные."""
    right = Counter(Answer.objects.filter(round__game=game, correct=True).values_list('round_id', flat=True))
    rows = [{'text': r.snapshot['text'], 'share': round(100 * right[r.pk] / total) if total else 0}
            for r in Round.objects.filter(pk__in=_played(game)) if r.snapshot['kind'] in kinds.EXACT]
    return sorted(rows, key=lambda row: row['share'])
