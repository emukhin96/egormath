"""Сверка с картой: у каждой строки docs/system/game/states.md есть тест.

Тест называет строку в имени (``test_s27_…``, ``test_s9_s10_…``), табличный
тест — кортежем ``STATES = ('S24', …)``, тесты JS — заголовком
``test('S102: …')``. Строки, до которых разработка ещё не дошла, перечислены
в ``PENDING``; к концу пятого этапа плана множество пусто.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.SITE_ROOT)
DONE = (*range(1, 46), *range(51, 61), *range(64, 71), *range(73, 78), *range(86, 94), *range(106, 109), *range(111, 118), 119, 121, 123, 128, 129, 130)
PENDING = {f'S{n}' for n in range(1, 133)} - {f'S{n}' for n in DONE}


def map_states():
    text = (ROOT / 'docs/system/game/states.md').read_text(encoding='utf-8')
    return set(re.findall(r'^\| (S\d+) \|', text, re.M))


def tested_states():
    found = set()
    for path in (Path(settings.BASE_DIR) / 'quiz').glob('test_*.py'):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding='utf-8')
        for name in re.findall(r'def test_(\w+)', text):
            found |= {f'S{n}' for n in re.findall(r'(?:^|_)s(\d+)(?=_|$)', name)}
        for body in re.findall(r'^\s*STATES = \(([^)]*)\)', text, re.M):
            found |= set(re.findall(r'S\d+', body))
    for name in ('test_quiz.js', 'quiz_e2e.js'):
        path = ROOT / 'tools' / name
        if path.exists():
            for title in re.findall(r"""test\((['"`])(.*?)\1""", path.read_text(encoding='utf-8')):
                found |= set(re.findall(r'\bS\d+\b', title[1]))
    return found


class StateMapTests(SimpleTestCase):
    def test_every_state_has_a_test(self):
        states, tested = map_states(), tested_states()
        self.assertEqual(len(states), 132)
        self.assertEqual(tested - states, set(), 'в карте нет таких строк')
        self.assertEqual(states - tested - PENDING, set(), 'строки без теста')
        self.assertEqual(PENDING & tested, set(), 'тест уже есть, уберите из PENDING')
