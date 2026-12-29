"""Свой набор адресов для хоста викторин (game.egor.am).

Сайт и викторины живут в одном процессе Django; какой ``urls.py`` отвечает,
решает имя хоста. Middleware стоит первым: ``request.urlconf`` читают и
CommonMiddleware, и разбор адреса.
"""
from django.conf import settings
from django.http import HttpResponseNotFound

URLCONF = 'quiz.urls'


class GameHostMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().rsplit(':', 1)[0].rstrip('.').lower()
        if host in settings.QUIZ_HOSTS:
            # /healthz отвечает и при выключенном разделе: проверка контейнера
            # ходит на первое имя из ALLOWED_HOSTS.
            if not settings.QUIZ_ENABLED and request.path_info != '/healthz':
                return HttpResponseNotFound()
            request.urlconf = URLCONF
        return self.get_response(request)
