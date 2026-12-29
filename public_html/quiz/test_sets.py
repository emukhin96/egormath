"""Вход ведущего и хранение наборов: S1–S18, S20, S21."""
import json
import time
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Profile

from . import sets
from .kinds import errors
from .models import Game, Kind, Question, QuizImage, QuizSet, Round
from .samples import SAMPLES, sample

GAME = 'game.localhost'


def teacher(name='egor', password=None):
    user = User.objects.create_user(name, password=password)
    Profile.objects.update_or_create(user=user, defaults={'role': Profile.ROLE_TEACHER})
    return user


def broken():
    return {**sample('one'), 'data': {'options': ['1', '2'], 'answer': None}}


@override_settings(QUIZ_ENABLED=True, QUIZ_HOSTS=[GAME], ALLOWED_HOSTS=['localhost', GAME])
class QuizCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = teacher(password='secret-pass')

    def setUp(self):
        self.client.force_login(self.user)

    def get(self, path, **extra):
        return self.client.get(path, HTTP_HOST=GAME, **extra)

    def post(self, path, data=None, **extra):
        return self.client.post(path, data or {}, HTTP_HOST=GAME, **extra)

    def send(self, path, payload):
        return self.client.post(path, json.dumps(payload), content_type='application/json', HTTP_HOST=GAME)

    def make(self, *questions, title='Счёт с ловушками', owner=None):
        quiz_set = sets.create(owner or self.user)
        sets.save(quiz_set, 1, {'title': title, 'questions': list(questions)})
        quiz_set.refresh_from_db()
        return quiz_set


class HostLoginTests(QuizCase):
    LOGIN = '/accounts/login/'

    def test_s1_s2_account_opens_sets(self):
        self.client.logout()
        response = self.post(self.LOGIN, {'username': 'egor', 'password': 'secret-pass'})
        self.assertRedirects(response, '/', fetch_redirect_response=False)
        self.assertContains(self.get('/'), 'Наборы')

    def test_login_ignores_foreign_next(self):
        self.client.logout()
        for target, expected in (('//evil.example/', '/'), ('/sets/7/', '/sets/7/')):
            self.client.logout()
            response = self.post(self.LOGIN, {'username': 'egor', 'password': 'secret-pass', 'next': target})
            self.assertRedirects(response, expected, fetch_redirect_response=False)

    def test_s3_s5_logged_in_never_sees_form(self):
        self.assertRedirects(self.get(self.LOGIN), '/', fetch_redirect_response=False)

    def test_s4_wrong_password_keeps_login(self):
        self.client.logout()
        response = self.post(self.LOGIN, {'username': 'egor', 'password': 'nope'})
        self.assertContains(response, 'Неверный логин или пароль')
        self.assertContains(response, 'value="egor"')

    def test_s6_s7_logout(self):
        self.assertRedirects(self.post('/accounts/logout/'), self.LOGIN, fetch_redirect_response=False)
        self.assertRedirects(self.get('/'), self.LOGIN + '?next=/', fetch_redirect_response=False)

    def test_student_is_refused_and_can_leave(self):
        user = User.objects.create_user('pupil')
        Profile.objects.update_or_create(user=user, defaults={'role': Profile.ROLE_STUDENT})
        self.client.force_login(user)
        response = self.get('/')
        self.assertContains(response, 'только учителям', status_code=403)
        self.assertContains(response, '/accounts/logout/', status_code=403)


class SetTests(QuizCase):
    def test_s8_new_set_is_empty(self):
        response = self.post('/sets/new/')
        quiz_set = QuizSet.objects.get()
        self.assertRedirects(response, f'/sets/{quiz_set.pk}/')
        self.assertEqual((quiz_set.owner, quiz_set.is_ready, quiz_set.questions.count()), (self.user, False, 0))
        self.assertEqual(self.get('/sets/new/').status_code, 405)

    def test_s9_s10_copy(self):
        for question, ready in ((sample('tf'), True), (broken(), False)):
            with self.subTest(ready=ready):
                source = self.make(question)
                response = self.post(f'/sets/{source.pk}/copy/')
                copied = QuizSet.objects.exclude(pk=source.pk).get()
                self.assertRedirects(response, f'/sets/{copied.pk}/')
                self.assertEqual((copied.title, copied.is_ready), ('Счёт с ловушками копия', ready))
                self.assertEqual(copied.questions.get().data, source.questions.get().data)
                self.assertEqual(copied.questions.get().problems, source.questions.get().problems)
                QuizSet.objects.all().delete()

    def test_copy_of_long_title_fits(self):
        copied = sets.copy(self.make(sample('tf'), title='я' * 120))
        self.assertEqual(len(copied.title), 120)
        self.assertTrue(copied.title.endswith('я копия'))

    def test_s11_ready_set_can_be_started(self):
        quiz_set = sets.create(self.user)
        response = self.send(f'/sets/{quiz_set.pk}/save/', {
            'version': 1, 'title': 'Набор', 'questions': [sample(kind) for kind in Kind.values]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json() | {'saved_at': ''}, {
            'version': 2, 'ready': True, 'errors': {}, 'set_errors': [], 'saved_at': ''})
        quiz_set.refresh_from_db()
        self.assertTrue(quiz_set.is_ready)
        self.assertEqual(list(quiz_set.questions.values_list('kind', flat=True)), Kind.values)
        self.assertEqual([errors(sets.as_dict(q)) for q in quiz_set.questions.all()], [[]] * len(SAMPLES))
        self.assertContains(self.get('/'), 'Запустить')

    def test_s12_ready_set_stays_ready_and_shows_time(self):
        quiz_set = self.make(sample('tf'))
        before = quiz_set.updated_at
        result = sets.save(quiz_set, 2, {'title': 'Набор', 'questions': [sample('num')]})
        self.assertTrue(result.ready)
        self.assertGreater(result.saved_at, before)

    def test_s13_errors_are_saved_with_text(self):
        quiz_set = sets.create(self.user)
        result = sets.save(quiz_set, 1, {'title': 'Набор', 'questions': [broken(), sample('tf')]})
        self.assertFalse(result.ready)
        self.assertEqual(result.errors, {0: ['Отметьте верный вариант']})
        first, second = quiz_set.questions.all()
        self.assertEqual((first.text, first.problems, second.problems),
                         (broken()['text'], ['Отметьте верный вариант'], []))
        self.assertContains(self.get('/'), '2 вопроса, 1 ошибка')

    def test_s14_ready_set_becomes_unfinished(self):
        quiz_set = self.make(sample('tf'))
        self.assertTrue(quiz_set.is_ready)
        sets.save(quiz_set, quiz_set.version, {'title': 'Набор', 'questions': [broken()]})
        quiz_set.refresh_from_db()
        self.assertFalse(quiz_set.is_ready)

    def test_s17_s18_older_version_changes_nothing(self):
        for question, ready in ((broken(), False), (sample('tf'), True)):
            with self.subTest(ready=ready):
                quiz_set = self.make(question)
                response = self.send(f'/sets/{quiz_set.pk}/save/', {
                    'version': 1, 'title': 'Чужое', 'questions': [], 'editor': 'second'})
                self.assertEqual((response.status_code, response.json()), (409, {'conflict': True}))
                quiz_set.refresh_from_db()
                self.assertEqual((quiz_set.title, quiz_set.is_ready, quiz_set.questions.count(), quiz_set.version),
                                 ('Счёт с ловушками', ready, 1, 2))

    def test_repeat_after_lost_response_is_not_a_conflict(self):
        """Набор сохранён, но ответ не дошёл: то же окно повторяет со старой версией."""
        quiz_set = sets.create(self.user)
        payload = {'title': 'Набор', 'questions': [sample('tf')], 'editor': 'window'}
        sets.save(quiz_set, 1, payload)
        again = sets.save(quiz_set, 1, payload | {'title': 'Новое имя'})
        self.assertEqual((again.conflict, again.version), (False, 3))
        self.assertTrue(sets.save(quiz_set, 1, payload | {'editor': 'other'}).conflict)

    def test_late_older_save_does_not_replace_newer(self):
        """Окно не дождалось ответа и сохранило ещё раз; первый запрос дошёл последним."""
        quiz_set = sets.create(self.user)
        payload = {'questions': [sample('tf')], 'editor': 'window'}
        self.assertTrue(sets.save(quiz_set, 1, payload | {'title': 'Новое', 'rev': 7}).ready)
        self.assertTrue(sets.save(quiz_set, 1, payload | {'title': 'Старое', 'rev': 5}).conflict)
        quiz_set.refresh_from_db()
        self.assertEqual((quiz_set.title, quiz_set.version), ('Новое', 2))

    def test_heavy_conditions_share_one_time_limit(self):
        questions = [sample('ctr', condition=f'простое(n^90+{i}) и n < 0') for i in range(50)]
        quiz_set = sets.create(self.user)
        with patch.object(sets, 'CHECK_SECONDS', 0.3):
            started = time.monotonic()
            result = sets.save(quiz_set, 1, {'title': 'Набор', 'questions': questions})
            self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(len(result.errors), 50)
        self.assertEqual(result.errors[49], ['Условие проверить не успели, сохраните ещё раз'])
        self.assertEqual(result.errors[0], ['Условие слишком сложное, упростите его'])

    def test_s17_own_edits_saved_as_copy(self):
        response = self.send('/sets/new/', {'title': 'Мои правки', 'questions': [sample('tf')]})
        quiz_set = QuizSet.objects.get()
        self.assertEqual(response.json(), {'url': f'/sets/{quiz_set.pk}/'})
        self.assertEqual((quiz_set.title, quiz_set.is_ready), ('Мои правки копия', True))
        for payload in ([], {'title': 'Набор', 'questions': 5}):
            self.assertEqual(self.send('/sets/new/', payload).status_code, 400)
        self.assertEqual(QuizSet.objects.count(), 1)

    def test_s20_unfinished_set_has_no_start(self):
        self.make(broken())
        response = self.get('/')
        self.assertNotContains(response, 'Запустить')
        self.assertContains(response, 'Исправить')

    def test_s21_delete_keeps_past_games(self):
        quiz_set = self.make(sample('tf'))
        game = Game.objects.create(host=self.user, source=quiz_set, title=quiz_set.title, code='K7MA')
        Round.objects.create(game=game, no=1, snapshot=sample('tf'))
        self.assertRedirects(self.post(f'/sets/{quiz_set.pk}/delete/'), '/')
        game.refresh_from_db()
        self.assertEqual((game.source, game.title, game.rounds.get().snapshot['text']),
                         (None, 'Счёт с ловушками', 'Число 1 простое'))
        self.assertFalse(Question.objects.exists())

    def test_foreign_set_is_hidden(self):
        quiz_set = self.make(sample('tf'), owner=teacher('other'))
        base = f'/sets/{quiz_set.pk}/'
        self.assertEqual(self.get(base).status_code, 404)
        self.assertEqual(self.send(base + 'save/', {'version': 2, 'title': '', 'questions': []}).status_code, 404)
        for action in ('copy/', 'delete/'):
            self.assertEqual(self.post(base + action).status_code, 404)
        self.assertNotContains(self.get('/'), 'Счёт с ловушками')
        self.assertTrue(QuizSet.objects.filter(pk=quiz_set.pk).exists())

    def test_set_level_errors(self):
        quiz_set = sets.create(self.user)
        self.assertEqual(sets.save(quiz_set, 1, {'title': ' ', 'questions': []}).set_errors,
                         ['Введите название', 'Добавьте вопрос'])
        result = sets.save(quiz_set, 2, {'title': 'Набор', 'questions': [sample('tf')] * 51})
        self.assertEqual((result.ready, result.set_errors), (False, ['Не больше 50 вопросов']))

    def test_bad_formula_makes_set_unfinished(self):
        quiz_set = sets.create(self.user)
        result = sets.save(quiz_set, 1, {
            'title': 'Набор', 'questions': [sample('tf')] * 3, 'bad_formulas': [2]})
        self.assertEqual((result.ready, result.errors), (False, {2: ['Исправьте формулу']}))

    def test_foreign_image_is_not_attached(self):
        def image(owner, token):
            return QuizImage.objects.create(owner=owner, token=token, original='a.png', copy='b.png',
                                            width=10, height=10)
        image(self.user, 'mine')
        image(teacher('other'), 'foreign')
        quiz_set = sets.create(self.user)
        result = sets.save(quiz_set, 1, {'title': 'Набор', 'questions': [
            sample('tf') | {'image_token': token} for token in ('mine', 'foreign')]})
        self.assertEqual(result.errors, {1: ['Картинка не нашлась, выберите её ещё раз']})
        self.assertEqual([q.image and q.image.token for q in quiz_set.questions.all()], ['mine', None])

    def test_strange_payload(self):
        """Чужой JSON не роняет сервер: либо 400, либо набор с ошибками."""
        quiz_set = sets.create(self.user)
        url = f'/sets/{quiz_set.pk}/save/'
        good = {'version': 1, 'title': 'Набор', 'questions': []}
        for payload in ([], 'текст', good | {'version': 'x'}, good | {'questions': {}}, good | {'questions': [1]},
                        good | {'questions': [sample('tf') | {'kind': 'zzz'}]},
                        good | {'questions': [sample('tf') | {'kind': ['tf']}]},
                        good | {'questions': [sample('tf') | {'text': 'я' * 20_001}]},
                        good | {'questions': [sample('tf')] * 201}, good | {'bad_formulas': 5}):
            with self.subTest(str(payload)[:80]):
                self.assertEqual(self.send(url, payload).status_code, 400)
        for body in (b'\xff{', b'[' * 100_000):
            response = self.client.post(url, body, content_type='application/json', HTTP_HOST=GAME)
            self.assertEqual(response.status_code, 400)
        odd = [sample('tf') | {'data': None}, sample('one', options='abc'), sample('num', answer={'a': 1}),
               sample('est', parts=10 ** 400), sample('tf') | {'seconds': 10 ** 9, 'text': 'a\ud800\x00b'},
               sample('tf') | {'image_token': 'a\ud800'}, sample('tf') | {'image_token': 5, 'explanation': None}]
        response = self.send(url, good | {'questions': odd})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(sorted(response.json()['errors']), ['0', '1', '2', '3', '4', '5'])

    def test_unknown_data_is_dropped(self):
        quiz_set = self.make(sample('tf', secret='x' * 100))
        self.assertEqual(quiz_set.questions.get().data, {'answer': 1})

    def test_urls_have_names(self):
        self.assertEqual(reverse('set_edit', args=[3], urlconf='quiz.urls'), '/sets/3/')
