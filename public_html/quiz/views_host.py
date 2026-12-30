"""Страницы ведущего: вход, наборы, редактор, пульт."""
import json
from datetime import timedelta

from django.contrib.auth import views as auth_views
from django.db.models import Prefetch
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import teacher_required
from livefile import files as livefiles

from . import engine, images, kinds, masks, payload, players, sets, watch
from .condition import find
from .models import ONLINE_FOR, Game, Kind, Participant, Question, QuizImage, QuizSet


class LoginView(auth_views.LoginView):
    """Логин и пароль те же, что на основном сайте."""

    template_name = 'quiz/login.html'
    redirect_authenticated_user = True
    next_page = 'index'


def denied(request, exception=None):
    """403: вошёл не учитель. Без кнопки «Выйти» отсюда было бы не уйти."""
    return render(request, 'quiz/denied.html', status=403)


def _own_set(request, pk):
    return get_object_or_404(QuizSet, pk=pk, owner=request.user)


def _json(request):
    try:
        return json.loads(request.body)
    except (ValueError, RecursionError):
        raise sets.BadPayload('не JSON') from None


@teacher_required
@never_cache
@require_GET
def index(request):
    questions = Prefetch('questions', Question.objects.only('quiz_set_id', 'problems'))
    quiz_sets = list(QuizSet.objects.filter(owner=request.user).prefetch_related(questions))
    for quiz_set in quiz_sets:
        problems = [question.problems for question in quiz_set.questions.all()]
        quiz_set.total, quiz_set.broken = len(problems), sum(map(bool, problems))
    return render(request, 'quiz/sets.html', {'quiz_sets': quiz_sets, 'games': _open_games(request.user)})


def _open_games(user):
    """Незаконченные игры: закрытый пульт нужно чем-то открыть снова."""
    rows = Game.objects.filter(host=user).exclude(phase__in=engine.ENDED).values_list('pk', flat=True)
    return [game for game in map(engine.tick, rows) if game.phase not in engine.ENDED]


@teacher_required
@require_POST
def set_new(request):
    """Пустой набор (S8) или, если прислан JSON, правки окна копией (S17)."""
    if request.content_type != 'application/json':
        return redirect('set_edit', sets.create(request.user).pk)
    try:
        quiz_set = sets.create_from(request.user, _json(request))
    except sets.BadPayload as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse({'url': f'/sets/{quiz_set.pk}/'})


@teacher_required
@never_cache
@require_GET
def set_edit(request, pk):
    quiz_set = _own_set(request, pk)
    questions = [{**sets.as_dict(question), 'problems': question.problems,
                  'image': question.image and images.public(question.image)}
                 for question in quiz_set.questions.select_related('image')]
    # Набор, который ещё не сохраняли, пуст законно: замечания появятся после сохранения
    untouched = quiz_set.version == 1 and not questions
    return render(request, 'quiz/set_edit.html', {'quiz_set': quiz_set, 'mask_help': masks.HELP, 'state': {
        'id': quiz_set.pk, 'title': quiz_set.title, 'version': quiz_set.version, 'ready': quiz_set.is_ready,
        'saved_at': quiz_set.updated_at, 'questions': questions,
        'set_errors': [] if untouched else sets.set_errors(quiz_set.title, len(questions)),
    }})


@teacher_required
@require_POST
def condition_check(request):
    """Числа, которые подходят под условие контрпримера, — под полем ввода."""
    try:
        payload = _json(request)
        if not isinstance(payload, dict):
            raise sets.BadPayload('нужен объект')
        data = kinds.clean_data(Kind.COUNTER, payload, sets.clean_text)
    except sets.BadPayload as error:
        return JsonResponse({'error': str(error)}, status=400)
    problems = kinds.check_counter(data)
    if problems:
        return JsonResponse({'error': problems[0]})
    numbers = find(data['condition'], data['domain'], 6)
    return JsonResponse({'numbers': numbers[:5], 'more': len(numbers) > 5})


def _mask_request(request):
    """Поля запроса редактора масок; текст чистится так же, как при сохранении."""
    payload = _json(request)
    if not isinstance(payload, dict):
        raise sets.BadPayload('нужен объект')
    return payload, {name: sets.clean_text(payload.get(name)) for name in ('mask', 'answer', 'text')}


@teacher_required
@require_POST
def mask_view(request):
    """Предпросмотр маски: ошибки, поля телефона, вид на общем экране и верный ответ."""
    try:
        _, sent = _mask_request(request)
    except sets.BadPayload as error:
        return JsonResponse({'error': str(error)}, status=400)
    problems = masks.problems(sent['mask'])
    shown = {} if problems else {'fields': masks.fields(sent['mask']), 'blank': masks.filled(sent['mask']),
                                       'right': masks.right(sent['mask'])}
    return JsonResponse({'problems': problems, **shown})


@teacher_required
@require_POST
def mask_draft(request):
    """Маска, созданная по верному ответу."""
    try:
        _, sent = _mask_request(request)
    except sets.BadPayload as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse({'mask': masks.draft(sent['answer'], sent['text'])})


@teacher_required
@require_POST
def mask_check(request):
    """Пробный ответ автора: проверка та же, что в игре."""
    try:
        payload, sent = _mask_request(request)
    except sets.BadPayload as error:
        return JsonResponse({'error': str(error)}, status=400)
    if masks.problems(sent['mask']):
        return JsonResponse({'result': 'broken'})
    try:
        right = masks.is_correct(sent['mask'], masks.clean(sent['mask'], payload.get('value')))
    except masks.MaskAnswerError as error:
        return JsonResponse({'result': error.code})
    return JsonResponse({'result': 'right' if right else 'wrong'})


@teacher_required
@require_POST
def set_save(request, pk):
    quiz_set = _own_set(request, pk)
    try:
        payload = _json(request)
        version = payload.get('version') if isinstance(payload, dict) else None
        if type(version) is not int:
            raise sets.BadPayload('нет версии')
        result = sets.save(quiz_set, version, payload)
    except sets.BadPayload as error:
        return JsonResponse({'error': str(error)}, status=400)
    if result.conflict:
        return JsonResponse({'conflict': True}, status=409)
    return JsonResponse({'version': result.version, 'ready': result.ready, 'errors': result.errors,
                         'set_errors': result.set_errors, 'saved_at': result.saved_at})


@teacher_required
@require_POST
def set_copy(request, pk):
    return redirect('set_edit', sets.copy(_own_set(request, pk)).pk)


@teacher_required
@require_POST
def set_delete(request, pk):
    sets.delete(_own_set(request, pk))
    return redirect('index')


@teacher_required
@require_POST
def image_upload(request):
    try:
        image = images.accept(request.user, request.FILES.get('file'))
    except images.ImageError as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse(images.public(image))


@require_GET
def image(request, token):
    """Копия картинки для экранов: без входа, файл по этому адресу не меняется."""
    found = get_object_or_404(QuizImage, token=token)
    response = FileResponse(found.copy.open('rb'), content_type=images.content_type(found))
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


# --- Игра ---

def _own_game(request, pk, now):
    get_object_or_404(Game.objects.only('pk'), pk=pk, host=request.user)
    return engine.tick(pk, now)


@teacher_required
@require_POST
def launch(request, pk):
    """Новая игра с копией вопросов (S19)."""
    quiz_set = _own_set(request, pk)
    mode = request.POST.get('scoring')
    try:
        game = engine.create_game(quiz_set, Game.Invite.SHARED,
                                  mode if mode in Game.Scoring.values else Game.Scoring.SPEED,
                                  lock_on_leave='lock_on_leave' in request.POST, swap_numbers='swap_numbers' in request.POST)
    except engine.NotReady:
        return redirect('set_edit', pk)
    return redirect('host', game.pk)


@teacher_required
@never_cache
@require_GET
def host(request, pk):
    game = _own_game(request, pk, timezone.now())
    return render(request, 'quiz/host.html', {'game': game, 'config': {
        'live': livefiles.url('quiz-host', game.pk), 'base': f'/host/{game.pk}/',
        'screen': f'/screen/{game.screen_token}/', 'link': request.build_absolute_uri(f'/{game.code}'),
        'set': game.source_id and f'/sets/{game.source_id}/launch/', 'scoring': game.scoring}})


@teacher_required
@never_cache
@require_GET
def host_state(request, pk):
    """Пульт спрашивает состояние не реже раза в 10 секунд — это и есть его связь."""
    now = timezone.now()
    game = _own_game(request, pk, now)
    if game.host_seen_at is None or now - game.host_seen_at > timedelta(seconds=5):
        lost = game.host_seen_at is None or now - game.host_seen_at > ONLINE_FOR
        Game.objects.filter(pk=pk).update(host_seen_at=now)
        if lost:
            engine.touch(game, 'quiz')
    return JsonResponse(payload.host(game, now))


@teacher_required
@require_POST
def host_command(request, pk):
    now = timezone.now()
    game = _own_game(request, pk, now)
    try:
        data = _json(request)
        if not isinstance(data, dict):
            raise sets.BadPayload('нужен объект')
        if data.get('name') == 'remove':
            participant = get_object_or_404(Participant, game=game, pk=_pk(data.get('participant')))
            players.remove(participant, now)
        elif data.get('name') == 'rename':
            participant = get_object_or_404(Participant, game=game, pk=_pk(data.get('participant')))
            try:
                players.rename(participant, data.get('to'), now)
            except players.JoinError as error:
                return JsonResponse({**payload.host(game, now), 'refusal': error.code})
        elif data.get('name') == 'time':
            engine.set_time(pk, data.get('seconds'), data.get('phase'), data.get('round_no'), now)
        elif data.get('name') == 'unlock':
            # Без номера — всем сразу
            watch.unlock(pk, None if data.get('participant') is None else _pk(data['participant']))
        else:
            engine.command(pk, data.get('name'), data.get('phase'), data.get('round_no'), now)
    except ValueError:
        return JsonResponse({'error': 'неизвестная команда'}, status=400)
    return JsonResponse(payload.host(engine.tick(pk, now), now))


def _pk(value):
    if type(value) is not int or not 0 < value < 2 ** 63:
        raise sets.BadPayload('нужен номер участника')
    return value
