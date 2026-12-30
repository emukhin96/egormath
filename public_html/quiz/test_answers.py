"""Приём ответа: S94–S101, S103–S105, S131, S132."""
from datetime import timedelta

from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from . import answers, engine, players, sets
from .models import Answer, Game, Round
from .samples import sample
from .test_engine import GameCase, P, at
from .test_sets import teacher


class SubmitTests(GameCase):
    # S96, S98: ответ оценивает только закрытие приёма; S101, S103, S132: после
    # отправки поле закрыто, а повтор возвращает «принят»; S105: приём закрывается один раз
    STATES = ('S96', 'S98', 'S101', 'S103', 'S105', 'S132')

    def send(self, value, seconds, who=0, no=1):
        return answers.submit(self.people[who], no, value, at(seconds))

    def test_s94_accepted(self):
        self.start()
        self.assertEqual(self.send(1, 5), 'accepted')
        answer = Answer.objects.get()
        self.assertEqual((answer.value, answer.elapsed_ms, answer.points), (1, 3000, 0))
        self.assertPhase(P.QUESTION, 1)

    def test_time_from_the_phone(self):
        """Время считает телефон, но не больше серверного и не меньше его на пять секунд."""
        for spent, saved in ((6200, 6200), (0, 5000), (-5, 5000), (90000, 10000), ('1', 10000), (True, 10000), (1.5, 10000), (None, 10000)):
            with self.subTest(spent=spent):
                Game.objects.all().delete()
                self.setUp()
                self.start()
                self.assertEqual(answers.submit(self.people[0], 1, 1, at(12), spent), 'accepted')
                self.assertEqual(Answer.objects.get().elapsed_ms, saved)

    def test_s95_second_answer_changes_nothing(self):
        self.start()
        self.send(1, 5)
        for value in (0, 'текст', 99):
            self.assertEqual(self.send(value, 6), 'accepted')
        self.assertEqual((Answer.objects.get().value, Answer.objects.get().elapsed_ms), (1, 3000))

    def test_s97_late(self):
        self.start()
        self.assertEqual(self.send(1, 24), 'late')
        self.assertFalse(Answer.objects.exists())

    def test_phone_does_not_set_the_price_of_hints(self):
        self.start(sample('hint'))
        self.assertEqual(answers.submit(self.people[0], 1, '36', at(17), 0), 'accepted')
        self.assertEqual(Answer.objects.get().elapsed_ms, 15000)

    def test_delivery_after_the_time_is_up(self):
        """Ответ нажали вовремя, связь задержала его: сервер ждёт ещё две секунды."""
        self.start()
        self.assertEqual(engine.tick(self.game.pk, at(23.9)).phase, P.QUESTION)
        self.assertEqual(answers.submit(self.people[0], 1, 1, at(23.9), 19500), 'accepted')
        self.assertEqual(Answer.objects.get().elapsed_ms, 19500)
        self.assertEqual(answers.submit(self.people[1], 1, 1, at(23.95), 19000), 'accepted')
        self.assertPhase(P.REVIEW, 1)  # ответили все: дальше не ждём

    def test_last_millisecond(self):
        self.start()
        self.assertEqual(self.send(1, 21.999), 'accepted')

    def test_before_opening(self):
        self.start()
        self.assertEqual(self.send(1, 1.9), 'early')
        self.assertEqual(self.send(1, 2), 'accepted')

    def test_s99_repeat_after_close(self):
        self.start()
        self.send(1, 5)
        self.do('close', 6)
        self.assertEqual(self.send(0, 7), 'accepted')
        self.assertEqual((Answer.objects.get().value, Answer.objects.get().points), (1, 1000))

    def test_s100_text_instead_of_number(self):
        self.start(sample('num'))
        for value in ('тридцать', '', None, True, [], {}):
            with self.subTest(value):
                self.assertEqual(self.send(value, 5), 'not_number')
        self.assertEqual(self.send('12,5', 6), 'accepted')

    def test_s131_other_domain(self):
        self.start(sample('ctr'))
        self.assertEqual(self.send('-3', 5), 'wrong_domain')
        self.assertEqual(self.send('2000000', 5), 'too_big')
        self.assertEqual(self.send('40', 5), 'accepted')
        self.assertIs(Answer.objects.get().correct, True)

    def test_s104_answers_are_scored_on_close(self):
        self.start(sample('one'), scoring='speed', names=('Аня', 'Лев', 'Юля'))
        self.send(1, 3)
        self.send(1, 12, who=1)
        self.do('close', 13)
        self.assertEqual([(a.points, a.speed_place) for a in Answer.objects.order_by('pk')], [(1000, 1), (833, 2)])

    def test_last_answer_closes(self):
        self.start()
        self.send(1, 5)
        self.send(0, 6, who=1)
        self.assertPhase(P.REVIEW, 1)

    def test_wrong_round(self):
        self.start()
        for no in (0, 2, 3, None, '1', True):
            with self.subTest(no):
                self.assertEqual(self.send(1, 5, no=no), 'late')

    def test_removed_participant(self):
        self.start(names=('Аня', 'Лев', 'Юля'))
        players.remove(self.people[0], at(3))
        self.assertEqual(self.send(1, 5), 'late')


@skipUnlessDBFeature('has_select_for_update')
class RaceTests(TransactionTestCase):
    """Только MySQL: SQLite параллельной записи не умеет."""

    def test_answers_against_close(self):
        from concurrent.futures import ThreadPoolExecutor
        quiz_set = sets.create(teacher())
        sets.save(quiz_set, 1, {'title': 'Гонка', 'questions': [sample('one'), sample('num')]})
        game = engine.create_game(quiz_set, 'shared', 'speed')
        people = [players.join(game.code, f'Имя {i}', f'tab{i}') for i in range(30)]
        now = timezone.now()
        engine.command(game.pk, 'start', 'lobby', 0, now - timedelta(seconds=5))

        def act(i):
            try:
                if i == 30:
                    return engine.command(game.pk, 'close', 'question', 1) and None
                return answers.submit(people[i], 1, 1, timezone.now())
            finally:
                connection.close()

        with ThreadPoolExecutor(16) as pool:
            results = list(pool.map(act, [*range(15), 30, *range(15, 30)]))
        self.assertEqual(Game.objects.get().phase, Game.Phase.REVIEW)
        self.assertEqual(Answer.objects.count(), results.count('accepted'))
        self.assertLessEqual(set(results), {'accepted', 'late', None})
        self.assertFalse(Answer.objects.filter(points=0).exists())
        self.assertTrue(Round.objects.get(no=1).closed_at)
