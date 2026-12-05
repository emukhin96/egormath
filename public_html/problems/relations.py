"""Знаки нестрогих неравенств в русской записи: \\leqslant и \\geqslant.

В русскоязычных изданиях принято «⩽» и «⩾» с наклонной чертой, а не
«≤» и «≥»: сохранение задачи переводит \\le и \\leq в \\leqslant, \\ge и
\\geq — в \\geqslant (во всех LaTeX-полях, вместе с правилом крупных дробей).
Проверка ответов и маски читают все варианты одинаково (check_answer).

Преобразование идемпотентно.
"""
import re

# Команда — только после чётного числа обратных слешей: «\\le…» — перенос
# строки и текст, а не команда.
_RELATION = re.compile(r'(?<!\\)((?:\\\\)*)\\(le|leq|ge|geq)(?![A-Za-z])')
_SLANT = {'le': 'leqslant', 'leq': 'leqslant', 'ge': 'geqslant',
          'geq': 'geqslant'}


def slant_relations(text):
    """\\le, \\leq → \\leqslant; \\ge, \\geq → \\geqslant."""
    if not text or '\\le' not in text and '\\ge' not in text:
        return text
    return _RELATION.sub(
        lambda mo: mo.group(1) + '\\' + _SLANT[mo.group(2)], text)


def unslant_candidates(text):
    """Возможные исходники до замены (для старых отпечатков): сам текст,
    \\leqslant → \\le и \\leqslant → \\leq (и то же для \\geqslant).
    Исходник, где варианты были вперемешку, так не восстановить."""
    text = text or ''
    out = [text]
    for short in ('', 'q'):
        out.append(re.sub(r'\\(le|ge)qslant(?![A-Za-z])',
                          lambda mo: '\\' + mo.group(1) + short, text))
    return list(dict.fromkeys(out))
