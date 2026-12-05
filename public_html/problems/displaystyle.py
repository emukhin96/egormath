"""Крупные дроби в формулах задач: \\displaystyle и \\dfrac.

Правило 01.11.2026 (техдолг № 2, второй круг 05.12.2026): строчные формулы
с массивными дробями и вложенными степенями показываются в выносном стиле,
иначе на карточке, в листке и в PDF они мелкие и плохо читаются.

A. Строчная формула ($…$, \\(…\\)), где ещё нет \\displaystyle, получает
   «\\displaystyle » в начало, если в ней:
   - дробь или вложенная степень в показателе (дробь в показателе ещё
     и обёрнута в \\textstyle — в выносном стиле показатель тот же мелкий);
   - дробь \\frac, у которой числитель или знаменатель — не просто число
     и/или один символ (\\frac{3a-6b+4}{6a-3b+4}, \\frac{1}{x-5},
     \\frac{121!-120!}{120!}); \\frac{1}{2}, \\frac{9}{x}, \\frac{3\\pi}{4}
     остаются строчными.
B. В ячейках систем и матриц (array, cases, matrix…) всегда мелкий стиль,
   \\displaystyle снаружи не помогает: там каждая \\frac не в показателе
   или индексе и не внутри другой дроби становится \\dfrac — и в строчных,
   и в выносных формулах.

Преобразование идемпотентно: повторный прогон ничего не меняет.
"""
import re

from .relations import slant_relations, unslant_candidates

TEX_FIELDS = ('text_latex', 'answer_latex', 'solution_latex',
              'author_answer_latex', 'author_solution_latex')
# В ответах дробь в показателе не оборачивается в \textstyle: ответ — эталон
# сверки и черновика маски, как у парсера Ященко.
ANSWER_FIELDS = ('answer_latex', 'author_answer_latex')

# Разделитель формулы — только после чётного числа обратных слешей
# (группа 1): «\\$» и «\\(» — перенос строки и обычный символ, «\\\(» —
# перенос строки и начало формулы. Содержимое — группы 2–5, строчные — 4, 5.
_MATH = re.compile(
    r'(?<!\\)((?:\\\\)*)(?:\$\$(.+?)\$\$|\\\[(.+?)\\\]'
    r'|\$(?!\$)((?:\\.|[^$\\])+?)\$(?!\$)|\\\((.+?)\\\))', re.S)
_ANY_FRAC = re.compile(r'\\(d|t|c)?frac(?![a-zA-Z])\s*')
_ENV = re.compile(
    r'\\begin\{(array|cases|rcases|dcases|matrix|pmatrix|bmatrix|vmatrix'
    r'|smallmatrix|gathered|split)\}(.*?)\\end\{\1\}', re.S)
_ATOM = re.compile(
    r"^[-+]?(?:\d+(?:[.,]\d+)?)?(?:\\[a-zA-Z]+|[a-zA-Z])?'*"
    r"(?:_(?:\{\w+\}|\w))?$")
_HEAVY_IN = re.compile(
    r'\\[dt]?frac|\\sqrt|\^|\\sum|\\int|\\log|\\lg|\\ln|\\sin|\\cos|\\tg'
    r'|\\ctg|\\operatorname')


def _group_end(s, i):
    """Индекс закрывающей скобки группы, открытой в s[i], или -1."""
    depth = 0
    for j in range(i, len(s)):
        c = s[j]
        if c == '\\':
            continue
        if c == '{' and (j == 0 or s[j - 1] != '\\'):
            depth += 1
        elif c == '}' and s[j - 1] != '\\':
            depth -= 1
            if depth == 0:
                return j
    return -1


def _arg(s, i):
    """Аргумент команды с позиции i: (начало, конец, содержимое)."""
    while i < len(s) and s[i] == ' ':
        i += 1
    if i >= len(s):
        return i, i, ''
    if s[i] == '{':
        j = _group_end(s, i)
        return (i, j + 1, s[i + 1:j]) if j > 0 else (i, len(s), s[i + 1:])
    if s[i] == '\\':
        m = re.match(r'\\[a-zA-Z]+', s[i:])
        if m:
            return i, i + m.end(), m.group(0)
    return i, i + 1, s[i]


def _is_atom(part):
    return bool(_ATOM.match(
        re.sub(r'\s|\\[,;!: ]', '', part.replace('{,}', ','))))


def _nested_ranges(m):
    """Аргументы дробей и группы показателей/индексов."""
    ranges = []
    for mo in _ANY_FRAC.finditer(m):
        a0, a1, _ = _arg(m, mo.end())
        _, b1, _ = _arg(m, a1)
        ranges.append((a0, b1))
    for mo in re.finditer(r'(?<!\\)[\^_]\s*\{', m):
        a0, a1, _ = _arg(m, mo.end() - 1)
        ranges.append((a0, a1))
    return ranges


def _top_fracs(m):
    """\\frac верхнего уровня (не \\dfrac/\\tfrac, не в показателе и не
    внутри другой дроби): (начало, числитель, знаменатель)."""
    ranges = _nested_ranges(m)
    out = []
    for mo in _ANY_FRAC.finditer(m):
        if mo.group(1) or any(a <= mo.start() < b for a, b in ranges):
            continue
        _, a1, num = _arg(m, mo.end())
        _, _, den = _arg(m, a1)
        out.append((mo.start(), num, den))
    return out


def _heavy_frac_01_11(m):
    """Критерий 01.11: дробь с дробью/корнем/степенью/функцией внутри
    или длиннее 9 символов."""
    for mo in _ANY_FRAC.finditer(m):
        if mo.group(1) == 'd':
            continue
        _, a1, num = _arg(m, mo.end())
        _, _, den = _arg(m, a1)
        for part in (num, den):
            if (_HEAVY_IN.search(part)
                    or len(re.sub(r'\s|\\[,;!]', '', part)) > 9):
                return True
    return False


def _exponents(m, textstyle=True):
    """Дробь в показателе → \\textstyle; есть ли тяжёлый показатель."""
    out, i, heavy = [], 0, False
    while i < len(m):
        c = m[i]
        if c == '^' and (i == 0 or m[i - 1] != '\\'):
            s0, s1, content = _arg(m, i + 1)
            if m[s0:s0 + 1] == '{':
                has_frac = bool(re.search(r'\\[dt]?frac', content))
                if has_frac or '^' in content:
                    heavy = True
                if textstyle and has_frac and not re.match(
                        r'\s*\\(textstyle|displaystyle)', content):
                    out.append('^{\\textstyle ' + content + '}')
                    i = s1
                    continue
            out.append(m[i:s1])
            i = s1
            continue
        out.append(c)
        i += 1
    return ''.join(out), heavy


def _with_displaystyle(m):
    """«\\displaystyle » в начало формулы; ведущий пробел остаётся на месте,
    чтобы правку можно было снять обратно (unstyle_candidates)."""
    body = m.lstrip()
    return m[:len(m) - len(body)] + '\\displaystyle ' + body


def _inline(m, textstyle=True):
    """Правило A для строчной формулы."""
    if '\\displaystyle' in m:
        return m
    if '\\begin{' in m:
        # Ячейки окружений правит _environments; здесь — дроби вне них.
        outside = _ENV.sub('', m)
        if any(not (_is_atom(n) and _is_atom(d))
               for _, n, d in _top_fracs(outside)):
            return _with_displaystyle(m)
        return m
    new, heavy = _exponents(m, textstyle)
    if (heavy or _heavy_frac_01_11(m)
            or any(not (_is_atom(n) and _is_atom(d))
                   for _, n, d in _top_fracs(m))):
        return _with_displaystyle(new)
    return m


def _environments(m):
    """Правило B: \\frac → \\dfrac в ячейках окружений."""
    def env(mo):
        body = mo.group(2)
        fracs = _top_fracs(body)
        if not fracs:
            return mo.group(0)
        parts, pos = [], 0
        for start, _, _ in fracs:
            parts.append(body[pos:start])
            parts.append('\\dfrac')
            pos = start + len('\\frac')
        parts.append(body[pos:])
        start = mo.start(2) - mo.start()
        return mo.group(0)[:start] + ''.join(parts) + mo.group(0)[
            mo.end(2) - mo.start():]
    return _ENV.sub(env, m)


def enlarge_fractions(text, textstyle=True):
    """Текст задачи с крупными дробями по правилам A и B.

    ``textstyle=False`` — для ответов: без \\textstyle в показателях.
    """
    if not text or '\\frac' not in text and '^' not in text:
        return text

    def rep(mo):
        g = mo.lastindex
        body = mo.group(g)
        new = _environments(body)
        if g in (4, 5):
            new = _inline(new, textstyle)
        if new == body:
            return mo.group(0)
        whole = mo.group(0)
        return (whole[:mo.start(g) - mo.start()] + new
                + whole[mo.end(g) - mo.start():])

    return _MATH.sub(rep, text)


def enlarge_fields(obj, update_fields=None):
    """Применяет правило к LaTeX-полям объекта перед сохранением; заодно
    \\le/\\ge → \\leqslant/\\geqslant (relations.py)."""
    fields = TEX_FIELDS if update_fields is None else [
        f for f in TEX_FIELDS if f in update_fields]
    for field in fields:
        value = getattr(obj, field, None)
        if value:
            setattr(obj, field, enlarge_fractions(
                slant_relations(value),
                textstyle=field not in ANSWER_FIELDS))


_STYLE = re.compile(r'\\(?:display|text)style(?![A-Za-z])\s*')


def _unstyle(text):
    text = slant_relations(_STYLE.sub('', text or ''))
    return re.sub(r'\\dfrac(?![A-Za-z])', r'\\frac', text)


def style_key(text):
    """Ключ дедупликации: текст без стиля дробей и со склеенными пробелами.

    Сохранение задачи добавляет \\displaystyle, \\textstyle и \\dfrac и
    меняет \\le на \\leqslant, а в исходнике (.tex, черновик задачника)
    этого может не быть. Переводы строк
    тоже склеиваются — только для поиска «та же задача», не для решения,
    изменился ли текст (для этого same_tex).
    """
    return re.sub(r'\s+', ' ', _unstyle(text)).strip()


def _canon(text):
    """Текст для same_tex: правило применено, стиль снят, пробелы внутри
    строк и по краям не считаются, переводы строк и пустые строки (абзацы
    в LaTeX) — считаются."""
    text = _unstyle(enlarge_fractions(text or ''))
    lines = [re.sub(r'[ \t]+', ' ', line).strip()
             for line in text.split('\n')]
    return '\n'.join(lines).strip()


def same_tex(a, b):
    """Совпадают ли тексты с точностью до стиля дробей и пробелов внутри
    строки — для решения «правка или тот же текст» (повторный импорт,
    массовые ответы). Разбивка на строки и абзацы — правка."""
    return _canon(a) == _canon(b)


def unstyle_candidates(text):
    """Возможные исходники текста до автоматической правки (для старых
    отпечатков): сам текст; без «\\displaystyle » в начале строчных формул
    и «\\textstyle » в показателях; то же плюс \\dfrac → \\frac; каждый —
    ещё и с \\le/\\leq вместо \\leqslant (unslant_candidates)."""
    text = text or ''
    plain = re.sub(r'(?<!\$)(\$|\\\()(\s*)\\displaystyle ', r'\1\2', text)
    plain = plain.replace('^{\\textstyle ', '^{')
    styled = [text, plain, re.sub(r'\\dfrac(?![A-Za-z])', r'\\frac', plain)]
    return list(dict.fromkeys(
        c for t in styled for c in unslant_candidates(t)))
