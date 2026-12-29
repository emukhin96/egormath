"""Что видит каждый экран (explanation.md, «Кто что видит»), и адреса игры."""
import json
from datetime import timedelta

from django.utils import timezone

from . import answers, engine, payload, players
from .models import Game, Participant, Round
from .samples import SAMPLES, sample
from .test_engine import GameCase, P, at
from .test_sets import GAME, QuizCase

WRONG = {'tf': 0, 'one': 0, 'num': '7', 'near': '5', 'est': 0.1, 'err': 0, 'ctr': '1', 'hint': '7', 'word': {'a_s1': 'Евклид'}, 'list': {'a_s1': 'острый'}, 'mask': {'a_s1': '3'}, 'poll': 0}
RIGHT = {'tf': 1, 'one': 1, 'num': '12.5', 'near': '604800', 'est': 0.375, 'err': 2, 'ctr': '40', 'hint': '36', 'word': {'a_s1': 'пифагор'}, 'list': {'a_s1': 'тупой'}, 'mask': {'a_s1': '1;-2'}, 'poll': 1}
# Чего во время вопроса на телефоне и общем экране быть не должно
SECRETS = {'num': ['12,5', '12.5'], 'near': ['604'], 'est': ['3/8', '0.375'], 'ctr': ['простое(', '40'],
           'word': ['Пифагор', 'пифагор', 'Евклид'], 'list': ['*'], 'mask': ['-2; 1', '1;-2', '{{'],
           'hint': ['квадрат', 'Сумма', 'чётное', '36']}


class HostTaskTests(GameCase):
    def test_host_reads_answer_and_solution_in_advance(self):
        """Во время вопроса и перед ним; телефон и общий экран решения не получают."""
        for kind in SAMPLES:
            self.start(sample('tf'), {**sample(kind), 'explanation': 'Секретное решение'}, names=('Аня', 'Лев'))
            self.do('close', 4)
            for name, second in (('next', 5), ('next', 6)):
                self.do(name, second)
                now = at(second + 4)
                host = payload.host(self.game, now)
                with self.subTest(kind=kind, phase=self.game.phase):
                    shown = host.get('next') or host
                    self.assertEqual(shown['question']['kind'], kind)
                    self.assertEqual(shown['answer']['explanation'], 'Секретное решение')
                    for state in (payload.player(self.game, self.people[0], now), payload.screen(self.game, now)):
                        self.assertNotIn('Секретное', json.dumps(state, ensure_ascii=False))


class SecretTests(GameCase):
    def test_no_answer_before_review(self):
        for kind in SAMPLES:
            self.start(sample(kind, seconds=30), sample('num'), names=('Аня', 'Лев', 'Юля'))
            answers.submit(self.people[0], 1, WRONG[kind], at(3))
            answers.submit(self.people[1], 1, RIGHT[kind], at(4))
            before = json.dumps(payload.player(self.game, self.people[2], at(5)), ensure_ascii=False)
            for state in (payload.player(self.game, self.people[2], at(5)), payload.screen(self.game, at(5))):
                with self.subTest(kind):
                    question = state.pop('question')
                    text = json.dumps(question, ensure_ascii=False).replace(SAMPLES[kind]['text'].replace('\\', '\\\\'), '')
                    for secret in SECRETS.get(kind, []):
                        self.assertNotIn(secret, text)
                    self.assertFalse({'answer', 'explanation', 'label', 'condition'} & set(question))
                    self.assertFalse({'answer', 'review', 'people', 'result', 'answered'} & set(state))
            # Чужие ответы ничего на телефоне не меняют
            Participant.objects.get(pk=self.people[1].pk).answers.all().delete()
            self.assertEqual(json.dumps(payload.player(self.game, self.people[2], at(5)), ensure_ascii=False), before)

    def test_host_sees_answers_at_once(self):
        for kind in SAMPLES:
            self.start(sample(kind), sample('num'), names=('Аня', 'Лев', 'Юля'))
            answers.submit(self.people[0], 1, WRONG[kind], at(3))
            answers.submit(self.people[1], 1, RIGHT[kind], at(4))
            state = payload.host(self.game, at(5))
            marks = [person.get('correct', 'нет') for person in state['people']]
            with self.subTest(kind):
                self.assertEqual(marks, [None, None, 'нет'] if kind in ('near', 'est', 'poll') else [False, True, 'нет'])
                self.assertIn('answer', state['answer'])

    def test_review_of_every_kind(self):
        for kind in SAMPLES:
            self.start(sample(kind), sample('num'), names=('Аня', 'Лев', 'Юля'))
            answers.submit(self.people[0], 1, WRONG[kind], at(3))
            answers.submit(self.people[1], 1, RIGHT[kind], at(4))
            game = self.do('close', 6)
            state = payload.screen(game, at(7))
            json.dumps([state, payload.host(game, at(7)), payload.player(game, self.people[0], at(7))])
            with self.subTest(kind):
                self.assertEqual(state['review']['total'], 3)
                self.assertEqual(state['answer']['explanation'], 'Пояснение к ответу')

    def test_review_details(self):
        self.start(sample('hint', seconds=40), names=('Аня', 'Лев'))
        answers.submit(self.people[0], 1, '36', at(13))
        self.do('close', 14)
        hints = payload.screen(self.game, at(15))['review']['hints']
        self.assertEqual([(h['price'], h['names']) for h in hints], [(1000, []), (800, ['Аня']), (600, []), (400, [])])
        self.start(sample('one'), names=('Аня', 'Лев'))
        answers.submit(self.people[0], 1, 0, at(3))
        self.do('close', 14)
        self.assertEqual(payload.screen(self.game, at(15))['review']['counts'], [1, 0, 0])

    def test_hint_time_for_screens(self):
        self.start(sample('hint', seconds=40))
        state = payload.screen(self.game, at(5))
        self.assertEqual(state['hint_at'] - state['opens_at'], 10_000)
        self.assertEqual(len(payload.screen(self.game, at(12))['question']['hints']), 2)


class PlayerTests(GameCase):
    def test_result_place_and_ahead(self):
        self.start(names=('Аня', 'Лев', 'Мариам'))
        answers.submit(self.people[2], 1, 1, at(3))
        answers.submit(self.people[0], 1, 1, at(4))
        self.do('close', 5)
        Participant.objects.filter(pk=self.people[2].pk).update(score=1200)
        state = payload.player(self.game, self.people[0], at(6))
        self.assertEqual(state['me'], {'name': 'Аня', 'score': 1000, 'streak': 1, 'place': 2,
                                       'ahead': {'name': 'Мариам', 'score': 1200}})
        self.assertEqual((state['result']['speed_place'], state['result']['only'], state['result']['points']), (2, False, 1000))
        self.assertIsNone(payload.player(self.game, self.people[1], at(6))['result'])

    def test_only_right_answer(self):
        self.start()
        answers.submit(self.people[0], 1, 1, at(3))
        self.do('close', 5)
        result = payload.player(self.game, self.people[0], at(6))['result']
        self.assertEqual((result['only'], result['speed_place']), (True, None))

    def test_equal_scores_share_place(self):
        self.start()
        self.do('close', 5)
        for who in self.people:
            me = payload.player(self.game, who, at(6))['me']
            self.assertEqual((me['place'], me['ahead']), (1, None))

    def test_summary(self):
        self.start(sample('one'), sample('poll'), sample('num'))
        answers.submit(self.people[0], 1, 0, at(3))
        self.do('close', 5)
        self.do('next', 6)
        self.do('next', 7)
        self.do('close', 12)
        self.do('next', 13)
        self.do('finish', 16)
        summary = payload.player(self.game, self.people[0], at(20))['summary']
        self.assertEqual((summary['right'], summary['total'], summary['voided']), (0, 1, 3))
        self.assertEqual((summary['mistakes'][0]['value'], summary['mistakes'][0]['answer']['answer']), (0, 1))

    def test_s46_s47_s48_s49_s50_host_offline(self):
        self.start(begin=False)

        def offline(seconds):
            self.game.refresh_from_db()
            return payload.player(self.game, self.people[0], at(seconds))['host_offline']

        Game.objects.filter(pk=self.game.pk).update(host_seen_at=at(0))
        self.assertFalse(offline(100))
        self.do('start', 100)
        self.assertFalse(offline(110))
        self.do('close', 110)
        self.assertTrue(offline(111))
        Game.objects.filter(pk=self.game.pk).update(host_seen_at=at(111))
        self.assertFalse(offline(136))
        self.do('next', 137)
        self.assertTrue(offline(138))
        self.do('finish', 139)
        self.assertFalse(offline(200))


class ScreenTests(GameCase):
    def test_table_marks_biggest_growth(self):
        self.start(names=('Аня', 'Лев', 'Мариам'))
        for who, (prev, score) in zip(self.people, ((100, 900), (500, 600), (300, 1000)), strict=True):
            Participant.objects.filter(pk=who.pk).update(prev_score=prev, score=score)
        Game.objects.filter(pk=self.game.pk).update(phase=P.TABLE, command_at=at(0))
        self.game.refresh_from_db()
        rows = payload.screen(self.game, at(5))['table']
        self.assertEqual([(r['place'], r['name'], r['up']) for r in rows], [(1, 'Мариам', 1), (2, 'Аня', 1), (3, 'Лев', 0)])

    def test_podium(self):
        self.start(names=('Аня', 'Лев'))
        answers.submit(self.people[1], 1, 1, at(3))
        self.do('close', 5)
        self.do('finish', 6)
        self.assertEqual([r['name'] for r in payload.screen(self.game, at(7))['podium']], ['Лев', 'Аня'])

    def test_query_budget(self):
        self.start(names=[f'Имя {i}' for i in range(30)])
        for who in self.people[:29]:
            answers.submit(who, 1, 1, at(4))
        for step in ('question', 'close', 'next', 'finish'):
            if step != 'question':
                self.do(step, 6)
            for limit, build in ((6, lambda: payload.player(self.game, self.people[0], at(7))),
                                 (8, lambda: payload.screen(self.game, at(7))), (8, lambda: payload.host(self.game, at(7)))):
                with self.subTest(step), self.assertNumQueriesLessThan(limit + 1):
                    build()

    def assertNumQueriesLessThan(self, limit):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        case = self

        class Budget(CaptureQueriesContext):
            def __exit__(self, *error):
                super().__exit__(*error)
                case.assertLess(len(self), limit)

        return Budget(connection)


class GameUrlTests(QuizCase):
    """Игра целиком через адреса: телефоны, общий экран, пульт."""

    def setUp(self):
        super().setUp()
        self.quiz_set = self.make(sample('one'), sample('num'))
        response = self.post(f'/sets/{self.quiz_set.pk}/launch/', {'scoring': 'exact'})
        self.game = Game.objects.get()
        self.assertRedirects(response, f'/host/{self.game.pk}/', fetch_redirect_response=False)
        self.phones = [self.client_class(), self.client_class()]
        self.base = f'/g/{self.game.code}/'

    def phone(self, i, action, **data):
        return self.phones[i].post(self.base + action + '/', json.dumps({'tab': f't{i}', **data}),
                                   content_type='application/json', HTTP_HOST=GAME).json()

    def state(self, i, tab=None):
        return self.phones[i].get(f'{self.base}state/?tab={tab or f"t{i}"}', HTTP_HOST=GAME).json()

    def command(self, name, **data):
        self.game.refresh_from_db()
        return self.send(f'/host/{self.game.pk}/command/',
                         {'name': name, 'phase': self.game.phase, 'round_no': self.game.round_no, **data})

    def test_watch_settings_and_signals(self):
        self.assertEqual((self.game.lock_on_leave, self.game.swap_numbers), (False, False))
        self.post(f'/sets/{self.quiz_set.pk}/launch/', {'lock_on_leave': 'on', 'swap_numbers': 'on'})
        self.game = Game.objects.latest('pk')
        self.base = f'/g/{self.game.code}/'
        self.assertContains(self.phones[0].get(f'/{self.game.code}', HTTP_HOST=GAME), '"lock": true')
        self.assertContains(self.get(f'/host/{self.game.pk}/'), 'name="lock_on_leave"')
        for i, name in enumerate(('Аня', 'Лев')):
            self.phone(i, 'join', name=name)
        self.command('start')
        Round.objects.filter(game=self.game, no=1).update(opens_at=timezone.now() - timedelta(seconds=3))
        leave = {'kind': 'leave', 'key': 'k', 'round_no': 1}
        # Прежняя вкладка скрыта, потому что открыли новую
        self.assertEqual(self.phone(0, 'signal', **{**leave, 'tab': 'old'}), {'locked': False})
        self.assertEqual(self.phone(0, 'signal', **leave), {'locked': True})
        self.assertIn('error', self.phone(0, 'signal', kind='x'))
        anna, lev = self.command('open_entry').json()['people']
        self.assertEqual((anna['locked'], lev['locked']), (True, False))
        self.assertFalse(self.command('unlock', participant=anna['id']).json()['people'][0]['locked'])
        self.phone(0, 'signal', **{**leave, 'key': 'k2'})
        self.assertFalse(self.command('unlock').json()['people'][0]['locked'])
        self.assertEqual(self.command('unlock', participant='x').status_code, 400)

    def test_whole_game(self):
        for path in (f'/{self.game.code}', f'/{self.game.code.lower()}/', f'/screen/{self.game.screen_token}/', f'/host/{self.game.pk}/'):
            self.assertEqual(self.phones[0].get(path, HTTP_HOST=GAME).status_code, 302 if 'host' in path else 200, path)
        self.assertEqual(self.get(f'/host/{self.game.pk}/').status_code, 200)
        self.assertEqual(self.state(0)['status'], 'join')
        self.assertEqual(self.phone(0, 'join', name='<b>Я</b>'), {'ok': True})
        self.assertEqual(self.phone(1, 'join', name='<b>я</b>'), {'error': 'name_taken'})
        self.assertEqual(self.phone(1, 'join', name='Лев'), {'ok': True})
        self.assertEqual(self.state(0)['me']['name'], '<b>Я</b>')
        self.assertEqual(self.command('start').json()['phase'], 'question')
        self.assertEqual(self.phone(0, 'answer', round_no=1, value=1), {'result': 'early'})
        self.game.rounds.filter(no=1).update(opens_at=self.game.created_at)
        self.assertEqual(self.phone(0, 'answer', round_no=1, value=1), {'result': 'accepted'})
        self.assertEqual(self.phone(1, 'answer', round_no=1, value=0), {'result': 'accepted'})
        self.assertEqual(self.state(0)['result']['points'], 1000)
        self.assertEqual(self.command('next').json()['next']['label'], 'Число')
        self.assertEqual(self.command('finish').json()['phase'], 'finished')
        self.assertEqual(self.state(1)['summary']['total'], 1)
        screen = self.phones[0].get(f'/screen/{self.game.screen_token}/state/', HTTP_HOST=GAME).json()
        self.assertEqual(len(screen['podium']), 2)

    def test_new_tab_and_removal(self):
        self.phone(0, 'join', name='Аня')
        self.assertEqual(self.phone(0, 'beat', tab='new', enter=True)['status'], 'ok')
        self.assertEqual(self.state(0)['status'], 'replaced')
        self.assertEqual(self.phone(0, 'answer', round_no=1, value=1), {'result': 'replaced'})
        self.assertEqual(self.phone(0, 'beat')['status'], 'replaced')
        self.assertEqual(self.state(0, 'new')['status'], 'in')
        self.assertEqual(self.command('remove', participant=Participant.objects.get().pk).json()['people'], [])
        self.assertEqual(self.state(0, 'new')['status'], 'removed')
        self.assertEqual(self.phone(0, 'answer', round_no=1, value=1), {'result': 'removed'})

    def test_s140_s144_rename_command(self):
        self.phone(0, 'join', name='Аня')
        self.phone(1, 'join', name='Лев')
        anna = Participant.objects.get(name='Аня').pk
        self.assertEqual(self.command('rename', participant=anna, to='Лев').json()['refusal'], 'name_taken')
        shown = self.command('rename', participant=anna, to='Анна').json()
        self.assertNotIn('refusal', shown)
        self.assertEqual({p['name'] for p in shown['people']}, {'Анна', 'Лев'})
        self.assertEqual(self.state(0)['me']['name'], 'Анна')
        self.assertEqual(self.command('rename', participant=anna).json()['refusal'], 'empty_name')
        self.assertEqual(self.command('rename', participant=10 ** 6, to='Я').status_code, 404)

    def test_leave(self):
        self.phone(0, 'join', name='Аня')
        before = Participant.objects.get().seen_at
        self.phone(0, 'leave')
        self.assertLess(Participant.objects.get().seen_at, before)

    def test_foreign_host(self):
        from .test_sets import teacher
        self.client.force_login(teacher('other'))
        for path in ('', 'state/'):
            self.assertEqual(self.get(f'/host/{self.game.pk}/{path}').status_code, 404)
        self.assertEqual(self.command('cancel').status_code, 404)
        self.assertEqual(self.post(f'/sets/{self.quiz_set.pk}/launch/').status_code, 404)

    def test_bad_requests(self):
        self.assertEqual(self.command('drop').status_code, 400)
        for payload_ in ([], 5, {'name': 'remove'}, {'name': ['x']}, {'name': 'remove', 'participant': 'x'}):
            self.assertEqual(self.send(f'/host/{self.game.pk}/command/', payload_).status_code, 400)
        self.assertEqual(self.command('remove', participant=10 ** 6).status_code, 404)
        for body in ('', '[]', '{"name": 5}', 'x'):
            response = self.phones[0].post(self.base + 'join/', body, content_type='application/json', HTTP_HOST=GAME)
            self.assertEqual((response.status_code, response.json()), (409, {'error': 'empty_name'}))
        self.assertEqual(self.get('/ZZZZ').status_code, 404)
        self.assertEqual(self.get('/g/ZZZZ/state/').status_code, 404)
        self.assertEqual(self.get('/screen/nobody/').status_code, 404)

    def test_incomplete_set_is_not_launched(self):
        quiz_set = self.make()
        self.assertRedirects(self.post(f'/sets/{quiz_set.pk}/launch/'), f'/sets/{quiz_set.pk}/', fetch_redirect_response=False)

    def test_qr_leads_to_game(self):
        html = self.phones[0].get(f'/screen/{self.game.screen_token}/', HTTP_HOST=GAME, secure=True).content.decode()
        self.assertIn(f'{GAME}/{self.game.code}', html)
        self.assertIn('<svg', html)
        import segno

        from .views_play import _qr
        self.assertEqual(_qr('https://game.egor.am/K7MA'), segno.make(
            'https://game.egor.am/K7MA', error='m', micro=False).svg_inline(border=2, dark='#22303a', light='#fff', omitsize=True))

    def test_unfinished_game_is_listed(self):
        self.assertContains(self.get('/'), f'/host/{self.game.pk}/')
        self.command('cancel')
        self.assertNotContains(self.get('/'), f'/host/{self.game.pk}/')

    def test_host_presence(self):
        self.get(f'/host/{self.game.pk}/state/')
        self.game.refresh_from_db()
        self.assertIsNotNone(self.game.host_seen_at)

    def test_engine_and_players_agree_on_code(self):
        self.assertEqual(engine.tick(self.game.pk).code, self.game.code)
        self.assertEqual(players.entry_refusal(self.game), None)
