"""Хост викторин: свой набор адресов и выключатель."""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

GAME = 'game.localhost'


@override_settings(QUIZ_ENABLED=True, QUIZ_HOSTS=[GAME], ALLOWED_HOSTS=['localhost', GAME])
class GameHostTests(TestCase):
    def test_game_host_uses_quiz_urls(self):
        response = self.client.get('/', HTTP_HOST=GAME)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('/accounts/login/'))
        self.assertEqual(self.client.get('/problems/', HTTP_HOST=GAME).status_code, 404)

    def test_host_case_and_port_do_not_matter(self):
        for host in ('Game.localhost:8000', 'game.localhost.', 'game.localhost.:8000'):
            with self.subTest(host):
                self.assertEqual(self.client.get('/problems/', HTTP_HOST=host).status_code, 404)

    def test_main_host_keeps_its_urls(self):
        self.client.force_login(User.objects.create_superuser('boss'))
        self.assertEqual(self.client.get('/problems/', HTTP_HOST='localhost').status_code, 200)

    def test_healthz_on_game_host(self):
        self.assertEqual(self.client.get('/healthz', HTTP_HOST=GAME).status_code, 200)

    @override_settings(QUIZ_ENABLED=False)
    def test_disabled_returns_404(self):
        for path in ('/', '/accounts/login/', '/sets/new/'):
            with self.subTest(path):
                self.assertEqual(self.client.get(path, HTTP_HOST=GAME).status_code, 404)
        self.assertEqual(self.client.get('/healthz', HTTP_HOST=GAME).status_code, 200)
        self.assertNotEqual(self.client.get('/', HTTP_HOST='localhost').status_code, 404)
