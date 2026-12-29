"""Контроль: S145–S162."""
from . import answers, engine, payload, players, watch
from .models import Game, Participant, Signal
from .test_engine import GameCase, P, at

LEAVE = {'kind': 'leave', 'key': 'k1', 'round_no': 1}
COPY = {'kind': 'copy', 'key': 'c1', 'round_no': 1, 'text': 'Сколько будет $17+5$?', 'swapped': 'Сколько будет $19+8$?'}


class WatchTests(GameCase):
    def begin(self, **settings):
        self.start()
        Game.objects.filter(pk=self.game.pk).update(**settings)
        self.game.refresh_from_db()
        self.anna = self.people[0]

    def phone(self, seconds=4):
        return payload.player(engine.tick(self.game.pk, at(seconds)), Participant.objects.get(pk=self.anna.pk), at(seconds))

    def row(self, seconds=4):
        return next(p for p in payload.host(engine.tick(self.game.pk, at(seconds)), at(seconds))['people'] if p['id'] == self.anna.pk)

    def answer(self, seconds, value=1):
        return answers.submit(Participant.objects.get(pk=self.anna.pk), 1, value, at(seconds))

    def test_s145_s149_leave_closes_question_until_host_opens_it(self):
        self.begin()
        self.assertTrue(watch.record(self.anna, LEAVE, at(3)))
        state = self.phone()
        self.assertTrue(state['locked'])
        self.assertIsNone(state['question'])
        self.assertTrue(self.row()['locked'])
        self.assertEqual(self.row()['signals'], [{'kind': 'leave', 'round_no': 1, 'text': '', 'swapped': ''}])
        # Экран блокировки убрали из страницы вручную
        self.assertEqual(self.answer(5), 'locked')
        watch.unlock(self.game.pk, self.anna.pk)
        self.assertNotIn('locked', self.phone(6))
        self.assertIsNotNone(self.phone(6)['question'])
        self.assertEqual(self.answer(7), 'accepted')

    def test_s146_repeat_changes_nothing(self):
        self.begin()
        watch.record(self.anna, LEAVE, at(3))
        self.assertTrue(watch.record(self.anna, LEAVE, at(4)))
        self.assertEqual(Signal.objects.count(), 1)
        watch.unlock(self.game.pk)
        # Опоздавший повтор той же отправки не закрывает вопрос снова
        self.assertFalse(watch.record(self.anna, LEAVE, at(5)))

    def test_s150_unlock_all_and_unlock_nobody(self):
        self.begin()
        watch.unlock(self.game.pk)
        for person in self.people:
            watch.record(person, LEAVE, at(3))
        watch.unlock(self.game.pk)
        self.assertFalse(self.game.participants.filter(locked_round__gt=0).exists())

    def test_s151_s152_lock_ends_with_the_round(self):
        self.begin()
        watch.record(self.anna, LEAVE, at(3))
        engine.command(self.game.pk, 'close', P.QUESTION, 1, at(5))
        self.assertNotIn('locked', self.phone(6))
        self.assertIsNotNone(self.phone(6)['answer'])
        self.assertFalse(self.row(6)['locked'])
        engine.command(self.game.pk, 'next', P.REVIEW, 1, at(7))
        engine.command(self.game.pk, 'next', P.TABLE, 1, at(8))
        self.assertNotIn('locked', self.phone(11))

    def test_round_waits_for_locked_participant(self):
        self.begin()
        watch.record(self.anna, LEAVE, at(3))
        Participant.objects.filter(game=self.game).update(seen_at=at(3))
        for person in self.people[1:]:
            answers.submit(person, 1, 1, at(4))
        self.assertEqual(engine.tick(self.game.pk, at(4)).phase, P.QUESTION)

    def test_s155_s156_leave_after_answer_or_between_questions(self):
        self.begin()
        self.answer(3)
        self.assertFalse(watch.record(self.anna, LEAVE, at(4)))
        engine.command(self.game.pk, 'close', P.QUESTION, 1, at(5))
        self.assertFalse(watch.record(self.people[1], LEAVE, at(6)))
        self.assertEqual(Signal.objects.count(), 0)

    def test_s157_s158_without_lock_leave_is_only_recorded(self):
        self.begin(lock_on_leave=False)
        self.assertFalse(watch.record(self.anna, LEAVE, at(3)))
        self.assertIsNotNone(self.phone()['question'])
        self.assertEqual(len(self.row()['signals']), 1)

    def test_s159_s160_copy_is_recorded_with_both_texts(self):
        self.begin()
        self.assertFalse(watch.record(self.anna, {**COPY, 'text': COPY['text'] + 'я' * 1000}, at(3)))
        found = self.row()['signals'][0]
        self.assertTrue(found['text'].startswith(COPY['text']))
        self.assertEqual(len(found['text']), watch.TEXT_LIMIT)
        self.assertEqual(found['swapped'], COPY['swapped'])

    def test_participants_do_not_see_signals(self):
        self.begin()
        watch.record(self.anna, COPY, at(3))
        game = engine.tick(self.game.pk, at(4))
        for state in (payload.player(game, self.people[1], at(4)), payload.screen(game, at(4))):
            self.assertNotIn('$17+5$', str(state))
            self.assertNotIn('signals', str(state))

    def test_s161_s162_removal_deletes_signals(self):
        self.begin()
        watch.record(self.anna, COPY, at(3))
        players.remove(self.anna, at(4))
        self.assertFalse(watch.record(self.anna, {**COPY, 'key': 'c2'}, at(5)))
        self.assertEqual(Signal.objects.count(), 0)

    def test_number_of_signals_is_limited(self):
        self.begin()
        for i in range(watch.PER_PARTICIPANT + 3):
            watch.record(self.anna, {**COPY, 'key': str(i)}, at(3))
        self.assertEqual(Signal.objects.count(), watch.PER_PARTICIPANT)

    def test_bad_signals(self):
        self.begin()
        for wrong in ({}, {**LEAVE, 'kind': 'x'}, {**LEAVE, 'key': ''}, {**LEAVE, 'key': 'k' * 37},
                      {**LEAVE, 'round_no': '1'}, {**LEAVE, 'kind': []}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                watch.record(self.anna, wrong, at(3))
        self.assertFalse(watch.record(self.anna, {**LEAVE, 'round_no': 99}, at(3)))
