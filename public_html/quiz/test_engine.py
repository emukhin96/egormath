"""Ход игры: S19, S22–S45, S51–S60, S64–S70, S129, S130."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from livefile import files as livefiles

from . import engine, kinds, sets
from .models import Answer, Game, Participant, Round
from .samples import sample
from .test_sets import teacher

T0 = timezone.now().replace(microsecond=0)
P = Game.Phase
LIVE = ('quiz', 'quiz-screen', 'quiz-host')


def at(seconds):
    return T0 + timedelta(seconds=seconds)


class GameCase(TestCase):
    """Игра с двумя участниками; время тесты передают сами."""

    @classmethod
    def setUpTestData(cls):
        cls.host = teacher()

    def new_set(self, *questions):
        quiz_set = sets.create(self.host)
        sets.save(quiz_set, 1, {'title': 'Счёт с ловушками', 'questions': list(questions)})
        quiz_set.refresh_from_db()
        return quiz_set

    def start(self, *questions, scoring='exact', names=('Аня', 'Лев'), begin=True):
        self.quiz_set = self.new_set(*(questions or (sample('one'), sample('num'))))
        self.game = engine.create_game(self.quiz_set, 'shared', scoring)
        Game.objects.filter(pk=self.game.pk).update(created_at=T0, phase_at=T0)
        self.people = [self.add(name) for name in names]
        if begin:
            self.do('start', 0)
        self.game.refresh_from_db()
        return self.game

    def add(self, name, seen=T0):
        return Participant.objects.create(game=self.game, name=name, name_key=name, device_token=f'device-{self.game.pk}-{name}',
                                          tab='tab', seen_at=seen)

    def do(self, name, seconds, phase=None, round_no=None):
        self.game.refresh_from_db()
        self.game = engine.command(self.game.pk, name, phase or self.game.phase,
                                   self.game.round_no if round_no is None else round_no, at(seconds))
        return self.game

    def tick(self, seconds):
        self.game = engine.tick(self.game.pk, at(seconds))
        return self.game

    def round(self, no=None):
        return Round.objects.get(game=self.game, no=no or self.game.round_no)

    def reply(self, who, value, seconds, no=None):
        rnd = self.round(no)
        return Answer.objects.create(
            round=rnd, participant=who, value=value, received_at=at(seconds),
            elapsed_ms=int((at(seconds) - rnd.opens_at).total_seconds() * 1000),
            correct=kinds.is_correct(rnd.snapshot, value))

    def assertPhase(self, phase, round_no):
        self.game.refresh_from_db()
        self.assertEqual((self.game.phase, self.game.round_no), (phase, round_no))

    def stamps(self):
        return [livefiles.path(kind, self.game.pk).read_text() for kind in LIVE]


class LaunchTests(GameCase):
    def test_s19_s22_s64_launch_copies_questions(self):
        game = self.start(sample('one', double=True), sample('num'), begin=False)
        self.assertPhase(P.LOBBY, 0)
        self.assertRegex(game.code, r'^[A-HJKMNP-Z2-9]{4}$')
        self.assertTrue(game.entry_open)
        self.assertTrue(game.screen_token)
        rounds = list(game.rounds.all())
        self.assertEqual([r.no for r in rounds], [1, 2])
        self.assertEqual(rounds[0].snapshot, sample('one', double=True))
        self.quiz_set.refresh_from_db()
        self.assertTrue(self.quiz_set.is_ready)

    def test_edit_after_launch_does_not_change_round(self):
        self.start(begin=False)
        sets.save(self.quiz_set, self.quiz_set.version, {'title': 'Другое', 'questions': [sample('tf')]})
        self.assertEqual(self.round(1).snapshot['text'], sample('one')['text'])
        self.assertEqual(self.game.title, 'Счёт с ловушками')

    def test_incomplete_set_is_not_launched(self):
        quiz_set = self.new_set()
        with self.assertRaises(engine.NotReady):
            engine.create_game(quiz_set, 'shared', 'speed')
        self.assertFalse(Game.objects.exists())


class StepTests(GameCase):
    def test_s23_start_opens_question_after_lead(self):
        self.start()
        self.assertPhase(P.QUESTION, 1)
        rnd = self.round()
        self.assertEqual((rnd.opens_at, rnd.closes_at), (at(2), at(22)))

    def test_s25_start_needs_two(self):
        self.start(names=('Аня',))
        self.assertPhase(P.LOBBY, 0)

    def test_removed_and_invited_do_not_count_for_start(self):
        self.start(names=('Аня', 'Лев', 'Юля'), begin=False)
        self.people[1].status = Participant.Status.REMOVED
        self.people[2].status = Participant.Status.INVITED
        Participant.objects.bulk_update(self.people, ['status'])
        self.do('start', 0)
        self.assertPhase(P.LOBBY, 0)

    def test_s27_time_is_up(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        self.tick(21)
        self.assertPhase(P.QUESTION, 1)
        # Экран спросил через час: приём всё равно закрыт в свой срок, через 2 секунды после конца времени
        self.tick(3600)
        self.assertPhase(P.REVIEW, 1)
        self.assertEqual(self.round().closed_at, at(24))
        self.people[0].refresh_from_db()
        self.assertEqual((self.people[0].score, self.people[0].streak), (1000, 1))
        self.assertEqual(Answer.objects.get().points, 1000)

    def test_s29_everyone_online_answered(self):
        self.start(names=('Аня', 'Лев', 'Юля'))
        self.reply(self.people[0], 1, 4)
        self.assertFalse(engine.close_if_answered(self.game.pk, at(5)))
        self.reply(self.people[1], 0, 5)
        # Юля молчит дольше 25 секунд: ждать её не нужно
        Participant.objects.filter(pk__in=[p.pk for p in self.people[:2]]).update(seen_at=at(5))
        Participant.objects.filter(pk=self.people[2].pk).update(seen_at=at(-21))
        self.assertTrue(engine.close_if_answered(self.game.pk, at(5)))
        self.assertPhase(P.REVIEW, 1)
        self.assertEqual(self.round().closed_at, at(5))

    def test_nobody_online_does_not_close_empty_question(self):
        self.start()
        Participant.objects.update(seen_at=None)
        self.assertFalse(engine.close_if_answered(self.game.pk, at(5)))

    def test_s31_host_closes(self):
        self.start()
        self.reply(self.people[1], 1, 4)
        self.do('close', 6)
        self.assertPhase(P.REVIEW, 1)
        self.assertEqual([p.score for p in Participant.objects.all()], [0, 1000])

    def test_s33_s34_table_then_next_question(self):
        self.start()
        self.do('close', 5)
        self.do('next', 8)
        self.assertPhase(P.TABLE, 1)
        self.do('next', 10)
        self.assertPhase(P.QUESTION, 2)
        self.assertEqual(self.round().opens_at, at(12))

    def test_s36_no_table_after_poll(self):
        self.start(sample('poll'), sample('num'))
        self.do('close', 5)
        self.do('next', 8)
        self.assertPhase(P.QUESTION, 2)

    def test_s38_last_question_leads_to_results(self):
        self.start(sample('one'))
        self.do('close', 5)
        self.do('next', 8)
        self.assertPhase(P.FINISHED, 1)

    def test_growth_is_counted_from_previous_round(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        self.do('close', 5)
        self.do('next', 6)
        self.do('next', 7)
        self.reply(self.people[0], '25/2', 10)
        self.do('close', 11)
        self.people[0].refresh_from_db()
        self.assertEqual((self.people[0].prev_score, self.people[0].score, self.people[0].streak), (1000, 2000, 2))

    def test_s51_s70_cancel_in_lobby(self):
        self.start(begin=False)
        self.do('cancel', 5)
        self.assertPhase(P.CANCELLED, 0)

    def test_s52_finish_voids_open_round(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        self.do('finish', 5)
        self.assertPhase(P.FINISHED, 1)
        self.assertTrue(self.round().voided)
        self.assertEqual(self.round().closed_at, at(5))
        self.people[0].refresh_from_db()
        self.assertEqual(self.people[0].score, 0)

    def test_s106_answer_of_voided_round_disappears(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        self.do('finish', 5)
        self.assertFalse(Answer.objects.exists())

    def test_finish_after_time_is_up_keeps_round(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        # Экраны ещё не спросили сервер, а срок уже прошёл: раунд сыгран
        self.do('finish', 30)
        self.assertPhase(P.REVIEW, 1)
        self.assertFalse(self.round().voided)

    def test_s53_s107_finish_in_review_keeps_scores(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        self.do('close', 5)
        self.do('finish', 6)
        self.assertPhase(P.FINISHED, 1)
        self.assertEqual(Answer.objects.get().points, 1000)
        self.assertFalse(self.round().voided)

    def test_s54_finish_in_table(self):
        self.start()
        self.do('close', 5)
        self.do('next', 6)
        self.do('finish', 7)
        self.assertPhase(P.FINISHED, 1)

    def test_next_twice_makes_one_step(self):
        self.start()
        self.do('close', 5)
        self.do('next', 6, P.REVIEW, 1)
        self.do('next', 6, P.REVIEW, 1)
        self.assertPhase(P.TABLE, 1)

    def test_s129_hint_opens_by_time(self):
        self.start(sample('hint', seconds=40), sample('num'))
        rnd = self.round()
        opened = [engine.hints_opened(rnd, at(s)) for s in (0, 2, 11.9, 12, 41.9, 60)]
        self.assertEqual(opened, [1, 1, 1, 2, 4, 4])
        self.assertEqual(engine.next_hint_at(rnd, at(0)), at(12))
        self.assertEqual(engine.next_hint_at(rnd, at(12)), at(22))
        self.assertIsNone(engine.next_hint_at(rnd, at(35)))


class DeadlineTests(GameCase):
    WEEK, HOURS = 7 * 86400, 3 * 3600

    def test_s56_week_in_lobby(self):
        self.start(begin=False)
        self.tick(self.WEEK - 1)
        self.assertPhase(P.LOBBY, 0)
        self.tick(self.WEEK)
        self.assertPhase(P.CANCELLED, 0)

    def test_s58_review_without_commands(self):
        self.start()
        self.do('close', 5)
        self.tick(5 + self.HOURS - 1)
        self.assertPhase(P.REVIEW, 1)
        self.tick(5 + self.HOURS)
        self.assertPhase(P.FINISHED, 1)

    def test_s59_table_without_commands(self):
        self.start()
        self.do('close', 5)
        self.do('next', 60)
        self.tick(60 + self.HOURS)
        self.assertPhase(P.FINISHED, 1)

    def test_abandoned_question_goes_all_the_way(self):
        self.start()
        self.tick(self.WEEK)
        self.assertPhase(P.FINISHED, 1)
        self.assertEqual(self.round().closed_at, at(24))
        self.assertFalse(self.round().voided)

    def test_tick_without_deadline_is_one_query(self):
        self.start()
        with self.assertNumQueries(1):
            self.tick(5)


class EntryTests(GameCase):
    def test_s65_s67_close_and_open_entry(self):
        self.start(begin=False)
        self.assertFalse(self.do('close_entry', 1).entry_open)
        self.assertTrue(self.do('open_entry', 2).entry_open)
        self.do('start', 3)
        self.assertFalse(self.do('close_entry', 4).entry_open)

    def test_entry_of_ended_game_does_not_change(self):
        self.start()
        self.do('finish', 5)
        self.assertTrue(self.do('close_entry', 6).entry_open)


class ImpossibleTests(GameCase):
    """Команда не в своём состоянии и повторная команда ничего не меняют."""

    STATES = ('S24', 'S26', 'S28', 'S30', 'S32', 'S35', 'S37', 'S39', 'S40', 'S41', 'S42', 'S43', 'S44', 'S45',
              'S55', 'S57', 'S60', 'S66', 'S68', 'S69', 'S130')
    ALLOWED = {
        P.LOBBY: {'start', 'cancel'}, P.QUESTION: {'close', 'finish'}, P.REVIEW: {'next', 'finish'},
        P.TABLE: {'next', 'finish'}, P.FINISHED: set(), P.CANCELLED: set(),
    }

    def arrange(self, phase):
        self.start(begin=False)
        steps = {P.LOBBY: [], P.QUESTION: ['start'], P.REVIEW: ['start', 'close'], P.TABLE: ['start', 'close', 'next'],
                 P.FINISHED: ['start', 'finish'], P.CANCELLED: ['cancel']}[phase]
        for i, name in enumerate(steps):
            self.do(name, i)
        self.assertPhase(phase, self.game.round_no)

    def test_foreign_commands_change_nothing(self):
        for phase, allowed in self.ALLOWED.items():
            self.arrange(phase)
            before = Game.objects.values().get(pk=self.game.pk)
            for name in {'start', 'next', 'close', 'finish', 'cancel'} - allowed:
                with self.subTest(phase=phase, name=name):
                    self.do(name, 5)
                    self.assertEqual(Game.objects.values().get(pk=self.game.pk), before)

    def test_stale_commands_change_nothing(self):
        for phase in self.ALLOWED:
            self.arrange(phase)
            before = Game.objects.values().get(pk=self.game.pk)
            for name in engine.COMMANDS:
                for seen in ((phase, self.game.round_no + 1), ('question' if phase != P.QUESTION else 'review', self.game.round_no)):
                    with self.subTest(phase=phase, name=name, seen=seen):
                        self.do(name, 5, *seen)
                        self.assertEqual(Game.objects.values().get(pk=self.game.pk), before)

    def test_answers_and_time_do_not_move_other_phases(self):
        for phase in (P.LOBBY, P.REVIEW, P.TABLE, P.FINISHED, P.CANCELLED):
            self.arrange(phase)
            with self.subTest(phase):
                self.assertFalse(engine.close_if_answered(self.game.pk, at(5)))
                self.tick(3600)
                self.assertPhase(phase, self.game.round_no)

    def test_unknown_command(self):
        self.start()
        with self.assertRaises(ValueError):
            self.do('delete', 5)


class TouchTests(GameCase):
    def test_step_updates_all_screens(self):
        self.start(begin=False)
        for kind in LIVE:
            livefiles.url(kind, self.game.pk)
        before = self.stamps()
        with self.captureOnCommitCallbacks(execute=True):
            self.do('start', 1)
        self.assertTrue(all(a != b for a, b in zip(before, self.stamps(), strict=True)))
        before = self.stamps()
        with self.captureOnCommitCallbacks(execute=True):
            self.do('start', 2)
        self.assertEqual(before, self.stamps())


class NextQuestionTests(GameCase):
    """Время и пропуск следующего вопроса: S163–S176."""

    STATES = ('S166', 'S171', 'S176')

    def time(self, seconds, now=5):
        self.game.refresh_from_db()
        engine.set_time(self.game.pk, seconds, self.game.phase, self.game.round_no, at(now))

    def seconds(self, no):
        return self.round(no).snapshot['seconds']

    def test_s163_s165_time_changes_only_this_game(self):
        self.start(begin=False)
        self.time(90, 0)
        self.do('start', 1)
        self.assertEqual((self.round(1).closes_at - self.round(1).opens_at).total_seconds(), 90)
        self.do('close', 4)
        self.do('next', 5)
        self.time(5, 6)
        self.assertEqual(self.seconds(2), 5)
        self.assertNotIn(90, self.quiz_set.questions.values_list('seconds', flat=True))

    def test_s164_s169_after_poll(self):
        self.start(sample('poll'), sample('num'), sample('one'))
        self.do('close', 4)
        self.time(120)
        self.assertEqual(self.seconds(2), 120)
        self.do('skip', 6)
        self.assertPhase(P.TABLE, 2)
        self.do('next', 7)
        self.assertPhase(P.QUESTION, 3)

    def test_bad_time(self):
        self.start(begin=False)
        for wrong in (4, 301, '20', None, True, 20.5):
            with self.subTest(wrong), self.assertRaises(ValueError):
                self.time(wrong)

    def test_time_and_skip_do_nothing_elsewhere(self):
        self.start()
        self.time(200)
        self.assertNotIn(200, (self.seconds(1), self.seconds(2)))
        self.do('close', 6)
        self.time(200, 7)
        self.do('skip', 8)
        self.assertPhase(P.REVIEW, 1)
        self.do('finish', 9)
        self.do('skip', 10)
        self.time(200, 11)
        self.assertPhase(P.FINISHED, 1)

    def test_repeat_of_old_command_does_not_skip_twice(self):
        self.start(sample('one'), sample('num'), sample('tf'), begin=False)
        self.do('skip', 1)
        self.do('skip', 2, P.LOBBY, 0)
        engine.set_time(self.game.pk, 200, P.LOBBY, 0, at(3))
        self.assertPhase(P.LOBBY, 1)
        self.assertNotEqual(self.seconds(2), 200)

    def test_s167_s172_skip_in_lobby(self):
        self.start(begin=False)
        self.do('skip', 1)
        self.assertPhase(P.LOBBY, 1)
        self.do('skip', 2)
        self.assertPhase(P.LOBBY, 1)
        self.do('start', 3)
        self.assertPhase(P.QUESTION, 2)

    def test_s168_skip_open_question(self):
        self.start()
        self.reply(self.people[0], 1, 4)
        self.do('skip', 5)
        self.assertPhase(P.TABLE, 1)
        self.assertFalse(Answer.objects.exists())
        self.assertTrue(self.round(1).skipped)
        self.people[0].refresh_from_db()
        self.assertEqual((self.people[0].score, self.people[0].streak), (0, 0))

    def test_s170_s175_skip_in_table_up_to_the_end(self):
        self.start(sample('one'), sample('num'), sample('tf'))
        self.do('close', 4)
        self.do('next', 5)
        self.do('skip', 6)
        self.assertPhase(P.TABLE, 2)
        self.do('skip', 7)
        self.assertPhase(P.FINISHED, 3)

    def test_s173_skip_last_open_question(self):
        self.start(sample('one'))
        self.do('skip', 4)
        self.assertPhase(P.FINISHED, 1)

    def test_s174_skip_last_after_poll(self):
        self.start(sample('poll'), sample('one'))
        self.do('close', 4)
        self.do('skip', 5)
        self.assertPhase(P.FINISHED, 2)

    def test_skipped_question_is_not_in_results(self):
        from . import payload
        self.start()
        self.do('skip', 4)
        self.do('next', 5)
        self.do('close', 9)
        game = self.do('next', 10)
        summary = payload.player(game, self.people[0], at(11))['summary']
        self.assertEqual((summary['total'], summary['voided']), (1, None))
        self.assertEqual(len(payload.host(game, at(11))['shares']), 1)
