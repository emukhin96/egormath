"""По одному готовому вопросу каждого типа — для тестов и проверки руками."""

SAMPLES = {
    'tf': {'text': 'Число 1 простое', 'data': {'answer': 1}},
    'one': {'text': 'Чему равно $\\frac{1}{2}+\\frac{1}{3}$?',
            'data': {'options': ['$\\frac{2}{5}$', '$\\frac{5}{6}$', '$\\frac{1}{6}$'], 'answer': 1}},
    'num': {'text': 'Сколько стоит мяч?', 'data': {'answer': '12,5'}},
    'near': {'text': 'Сколько секунд в неделе?', 'data': {'answer': '604 800'}},
    'est': {'text': 'Налейте $\\frac{3}{8}$ стакана',
            'data': {'answer': '3/8', 'label': '$\\frac{3}{8}$', 'from': '0', 'to': '1', 'parts': 4, 'view': 'glass'}},
    'err': {'text': 'В какой строке первая ошибка?',
            'data': {'options': ['$a=b$', '$a^2=ab$', '$a+b=b$', '$2=1$'], 'answer': 2}},
    'ctr': {'text': 'При любом $n$ число $n^2+n+41$ простое',
            'data': {'condition': 'не простое(n^2+n+41)', 'domain': 'n'}},
    'hint': {'text': 'Какое число задумано?',
             'data': {'hints': ['Оно двузначное', 'Это точный квадрат', 'Сумма цифр 9', 'Оно чётное'], 'answer': '36'}},
    'word': {'text': 'Чья теорема связывает стороны прямоугольного треугольника?', 'data': {'answer': 'Пифагор|теорема Пифагора'}},
    'list': {'text': 'Какой угол больше прямого?', 'data': {'options': ['острый', 'тупой', 'нулевой'], 'answer': 1}},
    'mask': {'text': 'Решите уравнение $x^2+x-2=0$', 'data': {'answer': '$-2; 1$', 'mask': '$x\\in$ {{set: -2; 1}}'}},
    'poll': {'text': 'Какую тему повторить?', 'data': {'options': ['Проценты', 'Площади']}},
}


def sample(kind, seconds=20, double=False, **data):
    base = SAMPLES[kind]
    return {'kind': kind, 'text': base['text'], 'seconds': seconds, 'double': double,
            'explanation': 'Пояснение к ответу', 'data': {**base['data'], **data}}
