"""Страница редактора: что она получает от сервера и подбор контрпримеров."""
import json
import re

from . import sets
from .models import QuizImage
from .samples import sample
from .test_sets import QuizCase, broken


class EditorTests(QuizCase):
    def state(self, quiz_set):
        html = self.get(f'/sets/{quiz_set.pk}/').content.decode()
        return json.loads(re.search(r'<script id="state" type="application/json">(.*?)</script>', html, re.S)[1])

    def test_page_carries_set(self):
        image = QuizImage.objects.create(owner=self.user, token='tok', original='a.png', copy='b.png',
                                         width=30, height=20)
        quiz_set = sets.create(self.user)
        sets.save(quiz_set, 1, {'title': '</script><b>', 'questions': [
            broken(), sample('num') | {'image_token': image.token}]})
        state = self.state(quiz_set)
        self.assertEqual((state['id'], state['title'], state['version'], state['ready']),
                         (quiz_set.pk, '</script><b>', 2, False))
        first, second = state['questions']
        self.assertEqual((first['problems'], first['image'], first['data']),
                         (['Отметьте верный вариант'], None, broken()['data']))
        self.assertEqual(second['image'], {'token': 'tok', 'url': '/img/tok', 'width': 30, 'height': 20})

    def test_new_set_has_no_complaints(self):
        """Пустой набор только что создан: ругать автора ещё не за что (S8)."""
        state = self.state(sets.create(self.user))
        self.assertEqual((state['set_errors'], state['ready']), ([], False))

    def test_condition(self):
        def ask(condition, domain='n'):
            response = self.send('/sets/condition/', {'condition': condition, 'domain': domain})
            self.assertEqual(response.status_code, 200)
            return response.json()
        self.assertEqual(ask('n > 5'), {'numbers': [6, 7, 8, 9, 10], 'more': True})
        self.assertEqual(ask('n^2 = 4', 'z'), {'numbers': [2, -2], 'more': False})
        self.assertEqual(ask('n +'), {'error': 'Исправьте условие'})
        self.assertEqual(ask('n < 0'), {'error': 'До 2000 ничего не подошло'})
        self.assertEqual(ask(['n'], 5), {'error': 'Выберите натуральные или целые числа'})
        for payload in ([], {'condition': 'n' * 30_000, 'domain': 'n'}):
            self.assertEqual(self.send('/sets/condition/', payload).status_code, 400)
        self.client.logout()
        self.assertEqual(self.send('/sets/condition/', {}).status_code, 302)
