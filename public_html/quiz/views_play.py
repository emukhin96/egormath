"""Телефон участника и общий экран: страницы и их JSON.

Телефон входит без учётной записи. Его узнают по ключу в cookie, у каждой игры
своём; cookie ``SameSite=Lax`` чужой сайт с POST не пришлёт, поэтому токен CSRF
здесь не нужен (а ``sendBeacon`` не умеет его передать).
"""
import json

import segno
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from livefile import files as livefiles

from . import answers, engine, kinds, payload, players, watch
from .models import Game, Participant

COOKIE = 'quiz-player'
COOKIE_AGE = 365 * 24 * 3600


def _game_id(code):
    found = Game.objects.filter(code=code.upper()).values_list('pk', flat=True).first()
    if found is None:
        raise Http404
    return found


def _body(request):
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _device(request, game):
    token = request.COOKIES.get(COOKIE)
    found = game.participants.filter(device_token=token).first() if token else None
    if found:
        found.game = game
    return found


@never_cache
@require_GET
def play(request, code):
    game = Game.objects.filter(code=code.upper()).first()
    if game is None:
        return render(request, 'quiz/no_game.html', status=404)
    return render(request, 'quiz/play.html', {'game': game, 'has_masks': any(
        kinds.mask_text(r.snapshot) for r in game.rounds.all()), 'config': {
        'code': game.code, 'live': livefiles.url('quiz', game.pk), 'base': f'/g/{game.code}/',
        'lock': game.lock_on_leave, 'swap': game.swap_numbers}})


@never_cache
@require_GET
def play_state(request, code):
    now = timezone.now()
    game = engine.tick(_game_id(code), now)
    participant = _device(request, game)
    if participant is None:
        return JsonResponse(payload.visitor(game, players.entry_refusal(game), now))
    if participant.status == Participant.Status.REMOVED:
        return JsonResponse({'status': 'removed'})
    if participant.tab != request.GET.get('tab', ''):
        return JsonResponse({'status': 'replaced'})
    return JsonResponse(payload.player(game, participant, now))


@csrf_exempt
@require_POST
def join(request, code):
    data = _body(request)
    _game_id(code)
    try:
        participant = players.join(code.upper(), data.get('name'), data.get('tab'))
    except players.JoinError as error:
        return JsonResponse({'error': error.code}, status=409)
    response = JsonResponse({'ok': True})
    response.set_cookie(COOKIE, participant.device_token, max_age=COOKIE_AGE, path=f'/g/{code.upper()}/',
                        httponly=True, samesite='Lax', secure=settings.SESSION_COOKIE_SECURE)
    return response


@csrf_exempt
@require_POST
def answer(request, code):
    now = timezone.now()
    game = engine.tick(_game_id(code), now)
    data, participant = _body(request), _device(request, game)
    if participant is None or participant.status != Participant.Status.JOINED:
        return JsonResponse({'result': 'removed'})
    if participant.tab != data.get('tab'):
        return JsonResponse({'result': 'replaced'})
    return JsonResponse({'result': answers.submit(participant, data.get('round_no'), data.get('value'), now,
                                                  data.get('spent'))})


@csrf_exempt
@require_POST
def signal(request, code):
    """Телефон заметил копирование или уход со страницы (S145–S162)."""
    now = timezone.now()
    game = engine.tick(_game_id(code), now)
    participant = _device(request, game)
    data = _body(request)
    # Прежняя вкладка скрыта, потому что игру открыли в новой: это не уход
    if participant is None or participant.tab != data.get('tab'):
        return JsonResponse({'locked': False})
    try:
        return JsonResponse({'locked': watch.record(participant, data, now)})
    except ValueError:
        return JsonResponse({'error': 'неизвестный сигнал'}, status=400)


@csrf_exempt
@require_POST
def beat(request, code):
    """Раз в 10 секунд; ``enter`` — страницу только что открыли."""
    now = timezone.now()
    game = engine.tick(_game_id(code), now)
    data = _body(request)
    tab = players.clean_tab(data.get('tab'))
    if data.get('enter') is True:
        players.enter(game, request.COOKIES.get(COOKIE), tab, now)
    participant = _device(request, game)
    status = 'join' if participant is None else players.heartbeat(participant, tab, now)
    return JsonResponse({'status': status, 'host_offline': payload.host_offline(game, now)})


@csrf_exempt
@require_POST
def leave(request, code):
    game = engine.tick(_game_id(code))
    if participant := _device(request, game):
        players.leave(participant, players.clean_tab(_body(request).get('tab')), timezone.now())
    return JsonResponse({'ok': True})


# --- Общий экран ---

@never_cache
@require_GET
def screen(request, token):
    game = get_object_or_404(Game, screen_token=token)
    link = request.build_absolute_uri(f'/{game.code}')
    return render(request, 'quiz/screen.html', {
        'game': game, 'link': link.split('://', 1)[1], 'qr': _qr(link),
        'config': {'live': livefiles.url('quiz-screen', game.pk), 'state': f'/screen/{token}/state/'}})


def _qr(link):
    return segno.make(link, error='m', micro=False).svg_inline(border=2, dark='#22303a', light='#fff', omitsize=True)


@never_cache
@require_GET
def screen_state(request, token):
    now = timezone.now()
    game_id = get_object_or_404(Game.objects.only('pk'), screen_token=token).pk
    return JsonResponse(payload.screen(engine.tick(game_id, now), now))
