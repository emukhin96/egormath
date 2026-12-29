"""Ограничения базы, на которые опираются правила игры."""
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from .models import Answer, Game, Participant, QuizSet, Round


class ModelTests(TestCase):
    def setUp(self):
        self.host = User.objects.create(username='host')
        self.set = QuizSet.objects.create(owner=self.host, title='Счёт')
        self.game = Game.objects.create(host=self.host, source=self.set, title='Счёт', code='K7MA')

    def join(self, name):
        return Participant.objects.create(game=self.game, name=name, name_key=name.lower())

    def test_name_is_unique_until_participant_is_removed(self):
        first = self.join('Аня')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.join('Аня')
        first.name_key = None
        first.save()
        self.join('Аня')
        # Второй удалённый с тем же именем тоже допустим
        Participant.objects.filter(name_key='аня').update(name_key=None)
        self.join('Аня')

    def test_one_answer_per_round(self):
        rnd = Round.objects.create(game=self.game, no=1, snapshot={})
        who = self.join('Лев')
        Answer.objects.create(round=rnd, participant=who, value=1, received_at=timezone.now(), elapsed_ms=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Answer.objects.create(round=rnd, participant=who, value=2, received_at=timezone.now(), elapsed_ms=2)

    def test_game_survives_deletion_of_set(self):
        self.set.delete()
        self.game.refresh_from_db()
        self.assertIsNone(self.game.source)
        self.assertEqual(self.game.title, 'Счёт')

    def test_host_with_sets_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.host.delete()
