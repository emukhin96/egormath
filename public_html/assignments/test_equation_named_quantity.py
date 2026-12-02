"""Ответ без левой части, когда слева в маске не буква, а имя величины.

Смирнов 42351 (листок 4411, 02.12.2026): маска
{{equation: \\sin\\varphi = \\frac{\\sqrt{6}}{3}}}, ученики вводили одно
значение — и верное $\\frac{\\sqrt6}{3}$, и неверные получали «не удалось
проверить»: голое значение читалось как «левая часть = значение», только
если слева одна буква. Так же ``AC=10`` и ``\\frac{V_1}{V_2}=\\frac{213}{67}``.
"""
from django.test import SimpleTestCase

from .checks import formulas
from .checks.mask import check_mask
from .checks.mask import check_slot
from .checks.mask import parse_mask


class EquationNamedQuantityTests(SimpleTestCase):
    def setUp(self):
        formulas._checked.cache_clear()
        with formulas._failed_lock:
            formulas._failed_inputs.clear()

    def slot(self, mask):
        spec = parse_mask(mask, validate_references=True)
        self.assertTrue(spec.is_valid, spec.errors)
        return spec.slots[0]

    def assertVerdicts(self, mask, ok=(), wrong=(), unknown=()):
        slot = self.slot(mask)
        for expected, values in (('ok', ok), ('wrong', wrong), ('unknown', unknown)):
            for value in values:
                with self.subTest(mask=mask, value=value):
                    self.assertEqual(check_slot(slot, value), expected)

    def test_value_of_angle_function(self):
        # Ответы учеников листка 4411: все были «не удалось проверить».
        self.assertVerdicts(
            r'{{equation: \sin\varphi = \frac{\sqrt{6}}{3}}}',
            ok=[r'\frac{\sqrt6}{3}', r'\sqrt{\frac23}', r'\sin\varphi=\frac{\sqrt6}{3}'],
            wrong=[r'\frac{2\sqrt2}{3}', r'\frac{2\cdot\sqrt2}{3}', r'\cos^{-1}(\frac13)',
                   r'\sin\alpha=\frac{\sqrt6}{3}'])
        self.assertVerdicts(r'{{equation: \mathrm{tg}\,\varphi = \frac{2\sqrt{3}}{3}}}',
                            ok=[r'\frac{2}{\sqrt3}'], wrong=[r'\sqrt3'])
        self.assertVerdicts(r'{{equation: \tan 2 \alpha=\frac{\sqrt{15}}{7}}}',
                            ok=[r'\frac{\sqrt{15}}{7}'], wrong=[r'\frac{\sqrt{15}}{8}'])

    def test_angle_itself_instead_of_function_value(self):
        # «Найдите угол между прямыми» с эталоном cos φ = 1/4 (Смирнов 41524):
        # сам угол — верный ответ, а не «неверное значение косинуса».
        self.assertVerdicts(
            r'{{equation: \cos\varphi = \frac{1}{4}}}',
            ok=['1/4', '0,25', r'\arccos\frac14', r'\arcsin\frac{\sqrt{15}}{4}'],
            wrong=[r'\arccos\frac13', '4'])
        self.assertVerdicts(r'{{equation: \operatorname{ctg}\alpha = 2}}',
                            ok=['2', r'\operatorname{arctg}\frac12'],
                            wrong=[r'\operatorname{arctg}2'])

    def test_unfilled_template_is_not_wrong(self):
        # Шаблон производной с пустыми ячейками из клавиатуры MathLive.
        self.assertVerdicts(
            r'{{equation: \sin\varphi = \frac{\sqrt{6}}{3}}}',
            unknown=[r'\dfrac{\mathrm{d}^{\placeholder{}}}{\mathrm{d}x^{\placeholder{}}}'
                     r'\placeholder{}\bigm|_{x=\placeholder{}}'])

    def test_segment_and_ratio(self):
        self.assertVerdicts(r'{{equation: A C=10}}',
                            ok=['10', '20/2', 'AC=10'], wrong=['11', 'BC=10'])
        self.assertVerdicts(r'{{equation: \frac{V_{1}}{V_{2}}=\frac{213}{67}}}',
                            ok=[r'\frac{213}{67}'], wrong=[r'\frac{67}{213}'])
        self.assertVerdicts(r'{{equation: \frac{CB_1}{B_1A} = 4}}', ok=['4'], wrong=['1/4'])

    def test_lines_surfaces_and_expressions_still_need_equation(self):
        # Координата слева — линия или поверхность; сумма, множитель и
        # степень — выражение, а не имя: голое число там другой ответ.
        for mask, value in ((r'{{equation: \frac{1}{2}y = 1}}', '1'),
                            (r'{{equation: 2x-4y+z+21=0}}', '0'),
                            (r'{{equation: x^2-6x+4=0}}', '0'),
                            (r'{{equation: \alpha+\beta=-5}}', '-5'),
                            (r'{{equation: a^2+b^2=1}}', '1'),
                            (r'{{equation: 2a=6}}', '6')):
            self.assertVerdicts(mask, unknown=[value])

    def test_whole_mask_verdict(self):
        spec = parse_mask(r'{{equation: \sin\varphi = \frac{\sqrt{6}}{3}}}')
        self.assertEqual(check_mask(spec, {'s1': r'\frac{\sqrt6}{3}'}),
                         ('ok', {'s1': 'ok'}))
        self.assertEqual(check_mask(spec, {'s1': r'\frac{2\sqrt2}{3}'}),
                         ('wrong', {'s1': 'wrong'}))
