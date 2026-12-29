"""Очки: каждая строка таблицы docs/system/game/explanation.md, раздел «Очки»."""
from django.test import SimpleTestCase

from .kinds import clean_answer
from .samples import sample
from .scoring import Entry, open_hints, price, score_round, speed


def play(q, *answers, mode='speed', streaks=None):
    """answers — пары (ответ, мс) или None; возвращает результаты по порядку."""
    entries = []
    for i, given in enumerate(answers):
        value, ms = (clean_answer(q, given[0]), given[1]) if given else (None, None)
        entries.append(Entry(pk=i, value=value, elapsed_ms=ms, streak=(streaks or {}).get(i, 0)))
    return score_round(q, mode, entries)


class ScoringTests(SimpleTestCase):
    def points(self, *args, **kwargs):
        return [r.points for r in play(*args, **kwargs)]

    def test_speed(self):
        for ms, expected in ((0, 1000), (4_000, 1000), (5_000, 1000), (12_500, 750), (20_000, 500), (25_000, 500)):
            with self.subTest(ms):
                self.assertEqual(speed(ms, 20), expected)

    def test_right_wrong_and_missing(self):
        q = sample('one')
        self.assertEqual(self.points(q, (1, 12_500), (0, 100), None), [750, 0, 0])
        self.assertEqual(self.points(q, (1, 12_500), (0, 100), None, mode='exact'), [1000, 0, 0])
        self.assertEqual([r.correct for r in play(q, (1, 1), (0, 1), None)], [True, False, False])

    def test_nearest(self):
        q = sample('near', answer='100')
        self.assertEqual(self.points(q, ('100', 1), ('110', 1), ('80', 1), ('130', 1)), [1000, 800, 400, 0])
        self.assertEqual(self.points(q, ('150', 1)), [800])
        self.assertEqual(self.points(q, ('90', 1), ('110', 19_000)), [800, 800])
        self.assertEqual(self.points(q, ('100', 1), ('100', 9), None), [1000, 1000, 0])
        self.assertEqual({r.correct for r in play(q, ('100', 1), None)}, {None})

    def test_estimate(self):
        q = sample('est')
        self.assertEqual(self.points(q, (0.42, 1), (0.625, 1), (0.375, 1), (1, 1)), [820, 0, 1000, 0])
        line = sample('est', answer='-5', **{'from': '-10', 'to': '10'})
        self.assertEqual(self.points(line, (-4, 1), (0, 1)), [800, 0])

    def test_hints(self):
        q = sample('hint', seconds=40)
        times = (0, 10_000, 29_900, 39_000, 40_000)
        self.assertEqual([open_hints(q, ms) for ms in times], [1, 2, 3, 4, 4])
        self.assertEqual([price(q, k) for k in (1, 2, 3, 4)], [1000, 800, 600, 400])
        for mode in ('speed', 'exact'):
            with self.subTest(mode):
                self.assertEqual(self.points(q, *(('36', ms) for ms in times), mode=mode), [1000, 800, 600, 400, 400])
        self.assertEqual([price(sample('hint', hints=['а', 'б']), k) for k in (1, 2)], [1000, 400])

    def test_streak(self):
        q = sample('one')
        third, second, broken, missed = play(q, (1, 0), (1, 0), (0, 0), None, streaks={0: 2, 1: 1, 2: 5, 3: 5})
        self.assertEqual((third.points, third.base, third.bonus, third.streak), (1100, 1000, 100, 3))
        self.assertEqual((second.points, second.streak), (1000, 2))
        self.assertEqual((broken.streak, missed.streak), (0, 0))
        for kind, raw in (('near', '5'), ('est', 0.5), ('poll', 0)):
            with self.subTest(kind):
                self.assertEqual([r.streak for r in play(sample(kind), (raw, 1), None, streaks={0: 4, 1: 4})], [4, 4])
                self.assertEqual(play(sample(kind), (raw, 1), streaks={0: 4})[0].bonus, 0)

    def test_double_does_not_double_the_bonus(self):
        result, = play(sample('one', double=True), (1, 0), streaks={0: 2})
        self.assertEqual((result.base, result.bonus, result.points), (2000, 100, 2100))
        self.assertEqual(self.points(sample('hint', seconds=40, double=True), ('36', 39_000)), [800])

    def test_poll_gives_nothing(self):
        result, = play(sample('poll', double=True), (0, 1))
        self.assertEqual((result.points, result.correct), (0, None))

    def test_speed_place(self):
        results = play(sample('one'), (1, 900), (0, 100), (1, 500), (1, 900), mode='exact')
        self.assertEqual([r.speed_place for r in results], [2, None, 1, 2])
        self.assertEqual({r.only for r in results}, {False})
        alone = play(sample('one'), (1, 900), (0, 100))
        self.assertEqual([(r.speed_place, r.only) for r in alone], [(None, True), (None, False)])
        self.assertIsNone(play(sample('near'), ('5', 1), ('6', 2))[0].speed_place)
