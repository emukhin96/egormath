"""Участники: S73–S77, S86–S93, S108."""
from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature

from . import engine, players
from .models import Answer, Game, Participant
from .samples import sample
from .test_engine import GameCase, P, at
from .test_sets import teacher

Status = Participant.Status


class JoinTests(GameCase):
    def join(self, name, seconds=1, tab='t1'):
        return players.join(self.game.code, name, tab, at(seconds))

    def refused(self, name, seconds=1):
        with self.assertRaises(players.JoinError) as caught:
            self.join(name, seconds)
        return caught.exception.code

    def test_s73_join_in_lobby_and_in_the_middle(self):
        self.start()
        who = self.join('Юля', 5)
        self.assertTrue(who.is_online(at(6)))
        self.assertEqual((who.name, who.score, who.status), ('Юля', 0, Status.JOINED))
        self.assertGreater(len(who.device_token), 20)

    def test_s74_thirty_first_is_refused(self):
        self.start(names=[f'Имя {i}' for i in range(30)], begin=False)
        self.assertEqual(self.refused('Лишний'), 'full')
        players.remove(self.people[0], at(2))
        self.join('Лишний', 3)

    def test_s75_same_name(self):
        self.start(names=(), begin=False)
        self.join('Аня')
        for name in ('Аня', 'аня ', ' АНЯ', 'А\u200bня', 'Аня\ufe0f', 'А\u200dня'):
            with self.subTest(name):
                self.assertEqual(self.refused_from_other_tab(name), 'name_taken')
        self.join('Анна', tab='t2')

    def refused_from_other_tab(self, name):
        with self.assertRaises(players.JoinError) as caught:
            self.join(name, tab='t2')
        return caught.exception.code

    def test_yo_and_e_are_the_same_name(self):
        self.start(names=(), begin=False)
        self.join('Алёна')
        self.assertEqual(self.refused_from_other_tab('Алена'), 'name_taken')

    def test_repeat_from_same_tab_returns_same_participant(self):
        self.start(names=(), begin=False)
        self.assertEqual(self.join('Аня'), self.join('Аня'))
        self.assertEqual(self.game.participants.count(), 1)

    def test_s76_entry_closed(self):
        self.start(begin=False)
        self.do('close_entry', 1)
        self.assertEqual(self.refused('Юля', 2), 'closed')

    def test_s77_game_ended(self):
        self.start()
        self.do('finish', 5)
        self.assertEqual(self.refused('Юля', 6), 'finished')
        self.start(begin=False)
        self.do('cancel', 1)
        self.assertEqual(self.refused('Юля', 2), 'cancelled')

    def test_bad_names(self):
        self.start(names=(), begin=False)
        for name in ('', '   ', '\u200b\u202e', '\u3164', '\u2800 \u115f', '\u0301', None, 5):
            with self.subTest(name):
                self.assertEqual(self.refused(name), 'empty_name')
        self.assertEqual(self.refused('я' * 21), 'long_name')
        self.assertEqual(self.join('  Аня \n  К. ').name, 'Аня К.')
        self.assertEqual(self.join('<b>Я</b>', tab='t3').name, '<b>Я</b>')
        self.assertEqual(self.join('👨‍👩‍👧', tab='t4').name, '👨‍👩‍👧')
        self.join('🙂', tab='t5')

    def test_personal_game_has_no_shared_entry(self):
        self.start(begin=False)
        Game.objects.update(invite='personal')
        self.assertEqual(self.refused('Юля'), 'closed')


class ConnectionTests(GameCase):
    def setUp(self):
        self.start(names=('Аня', 'Лев', 'Юля'))
        self.who = self.people[0]

    def fresh(self):
        self.who.refresh_from_db()
        return self.who

    def test_s86_return_from_same_phone(self):
        Participant.objects.filter(pk=self.who.pk).update(score=700, seen_at=at(-100))
        who = players.enter(self.game, self.who.device_token, 'new', at(5))
        self.assertEqual((who.pk, who.score, who.tab, who.is_online(at(5))), (self.who.pk, 700, 'new', True))

    def test_s87_new_tab_replaces_old(self):
        players.enter(self.game, self.who.device_token, 'new', at(5))
        self.assertEqual(players.heartbeat(self.fresh(), 'tab', at(6)), 'replaced')
        self.assertEqual(players.heartbeat(self.fresh(), 'new', at(6)), 'ok')

    def test_s88_removed_returns(self):
        players.remove(self.who, at(4))
        who = players.enter(self.game, self.who.device_token, 'new', at(5))
        self.assertEqual(who.status, Status.REMOVED)
        self.assertFalse(who.is_online(at(5)))
        self.assertEqual(players.heartbeat(who, 'new', at(6)), 'removed')

    def test_unknown_phone(self):
        for token in ('', None, 'nobody'):
            self.assertIsNone(players.enter(self.game, token, 'new', at(5)))
        # Телефон из другой игры здесь неизвестен
        token, old = self.who.device_token, self.game
        self.start()
        self.assertNotEqual(old.pk, self.game.pk)
        self.assertIsNone(players.enter(self.game, token, 'new', at(5)))

    def test_s90_silent_phone_is_offline(self):
        self.assertTrue(self.who.is_online(at(25)))
        self.assertFalse(self.who.is_online(at(26)))
        players.heartbeat(self.who, 'tab', at(20))
        self.assertTrue(self.fresh().is_online(at(45)))

    def test_leave(self):
        players.leave(self.who, 'old', at(5))
        self.assertTrue(self.fresh().is_online(at(5)))
        players.leave(self.who, 'tab', at(5))
        self.assertTrue(self.fresh().is_online(at(10)))
        self.assertFalse(self.fresh().is_online(at(11)))

    def test_question_waits_for_page_reload_only(self):
        for who in self.people[1:]:
            self.reply(who, 1, 4)
        players.leave(self.who, 'tab', at(5))
        neighbour = Participant.objects.get(pk=self.people[1].pk)
        players.heartbeat(neighbour, 'tab', at(9))
        self.assertPhase(P.QUESTION, 1)
        players.heartbeat(neighbour, 'tab', at(11))
        self.assertPhase(P.REVIEW, 1)

    def test_question_does_not_wait_for_silent_phone(self):
        for who in self.people[1:]:
            self.reply(who, 1, 4)
        Participant.objects.filter(pk=self.who.pk).update(seen_at=at(-20))
        neighbour = Participant.objects.get(pk=self.people[1].pk)
        players.heartbeat(neighbour, 'tab', at(4))
        self.assertPhase(P.QUESTION, 1)
        players.heartbeat(neighbour, 'tab', at(6))
        self.assertPhase(P.REVIEW, 1)


class RemoveTests(GameCase):
    # S89 и S91: приглашённых без входа и удалённых со связью не бывает,
    # S92: второе удаление ничего не меняет
    STATES = ('S89', 'S91', 'S92')

    def setUp(self):
        self.start(names=('Аня', 'Лев', 'Юля'))

    def test_s93_s108_remove(self):
        self.reply(self.people[0], 1, 4)
        self.reply(self.people[1], 1, 5)
        self.do('close', 6)
        players.remove(self.people[0], at(7))
        self.assertEqual(Answer.objects.get().participant, self.people[1])
        self.assertEqual(Participant.objects.get(pk=self.people[1].pk).score, 1000)
        players.join(self.game.code, 'Аня', 'other', at(8))

    def test_remove_twice(self):
        players.remove(self.people[0], at(4))
        before = Participant.objects.values().get(pk=self.people[0].pk)
        players.remove(self.people[0], at(5))
        self.assertEqual(Participant.objects.values().get(pk=self.people[0].pk), before)

    def test_s139_s140_s141_rename(self):
        self.reply(self.people[0], 1, 4)
        for status, name in ((Status.JOINED, 'Анна'), (Status.INVITED, '  Аня   П. '), (Status.JOINED, 'АННА')):
            Participant.objects.filter(pk=self.people[0].pk).update(status=status)
            players.rename(self.people[0], name, at(60))
            person = Participant.objects.get(pk=self.people[0].pk)
            self.assertEqual((person.name, person.status), (' '.join(name.split()), status))
        self.assertEqual(Answer.objects.get().participant, person)
        players.join(self.game.code, 'Аня', 'other', at(61))

    def test_s142_s143_s144_refused_names(self):
        players.join(self.game.code, 'Давид', 'other', at(4))
        for name, code in (('Давид', 'name_taken'), ('давид', 'name_taken'), ('', 'empty_name'), (None, 'empty_name'), ('я' * 21, 'long_name')):
            with self.subTest(name), self.assertRaises(players.JoinError) as caught:
                players.rename(self.people[0], name, at(4))
            self.assertEqual(caught.exception.code, code)
        players.rename(self.people[0], 'Аня', at(4))  # то же имя не мешает само себе
        players.remove(self.people[0], at(5))
        players.rename(self.people[0], 'Другое', at(6))
        self.assertEqual(Participant.objects.get(pk=self.people[0].pk).name, 'Аня')

    def test_removed_and_invited_are_never_online(self):
        for status in (Status.REMOVED, Status.INVITED):
            self.people[0].status = status
            self.assertFalse(self.people[0].is_online(at(0)))

    def test_removing_last_silent_closes_question(self):
        self.reply(self.people[0], 1, 4)
        self.reply(self.people[1], 1, 5)
        players.remove(self.people[2], at(6))
        self.assertPhase(P.REVIEW, 1)

    def test_removing_only_answer_does_not_close(self):
        self.reply(self.people[0], 1, 4)
        players.remove(self.people[0], at(6))
        self.assertPhase(P.QUESTION, 1)


@skipUnlessDBFeature('has_select_for_update')
class RaceTests(TransactionTestCase):
    """Только MySQL: SQLite параллельной записи не умеет."""

    def test_same_name_at_once(self):
        from concurrent.futures import ThreadPoolExecutor

        from . import sets
        quiz_set = sets.create(teacher())
        sets.save(quiz_set, 1, {'title': 'Гонка', 'questions': [sample('one')]})
        game = engine.create_game(quiz_set, 'shared', 'speed')

        def join(i):
            try:
                return bool(players.join(game.code, 'Аня', f'tab{i}'))
            except players.JoinError:
                return False
            finally:
                connection.close()

        with ThreadPoolExecutor(10) as pool:
            self.assertEqual(sum(pool.map(join, range(10))), 1)
