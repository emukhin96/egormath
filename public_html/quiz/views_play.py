"""Страницы хоста викторин, которым не нужен вход, и главная."""
from django.http import HttpResponse

from accounts.decorators import teacher_required


@teacher_required
def index(request):
    # Список наборов появится на втором этапе плана
    return HttpResponse('Портал викторин')
