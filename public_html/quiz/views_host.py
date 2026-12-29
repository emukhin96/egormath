"""Страницы ведущего: вход, наборы, редактор."""
import json

from django.contrib.auth import views as auth_views
from django.db.models import Prefetch
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import teacher_required

from . import images, kinds, sets
from .condition import find
from .models import Kind, Question, QuizImage, QuizSet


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
    return render(request, 'quiz/sets.html', {'quiz_sets': quiz_sets})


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
    return render(request, 'quiz/set_edit.html', {'quiz_set': quiz_set, 'state': {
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
