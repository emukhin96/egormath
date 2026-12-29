"""Уборка викторин: файлы картинок, которые больше никто не показывает."""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from quiz import images


class Command(BaseCommand):
    help = 'Удаляет картинки викторин без вопросов и раундов старше суток'

    def add_arguments(self, parser):
        parser.add_argument('--owner', help='логин: удалить его ненужные картинки сразу')

    def handle(self, *args, owner=None, **options):
        user = None
        if owner:
            user = User.objects.filter(username=owner).first()
            if user is None:
                raise CommandError(f'Нет учётной записи {owner}')
        self.stdout.write(f'Удалено картинок: {images.cleanup(timezone.now(), user)}')
