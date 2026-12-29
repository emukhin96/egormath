# Портал викторин: план разработки

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** на game.egor.am ведущий собирает набор вопросов и проводит живую викторину на 2–30 участников, которые отвечают с телефонов без регистрации.

**Architecture:** новое приложение `quiz` внутри egormath, тот же контейнер и та же база. Хост game.egor.am получает свой набор адресов (`request.urlconf`), свои шаблоны и свой CSS. Живую связь держит готовый механизм `livefile`: экраны раз в секунду спрашивают крошечный файл-версию у Caddy и идут в Django, только когда он изменился. Таймер не требует отдельного процесса: срок хранится в базе, просроченный переход выполняет первый запрос после срока (`engine.tick`).

**Tech Stack:** Django 5.2, MySQL 8 (локально SQLite), Pillow, sympy (`isprime`), segno (новая зависимость, QR-код), KaTeX 0.16.11 и MathLive 0.110.0 из `static/vendor`, JS без сборки, `node --test`, Playwright для сквозной проверки.

**Spec:** `docs/system/game/` — `explanation.md` (правила), `glossary.md` (названия), `links.md` (L1–L17), `states.md` (S1–S132), `mockups.html` (вид экранов), `prototype.html` (готовые функции JS и CSS).

## Почему так

| Вариант | Плюс | Минус | Решение |
|---|---|---|---|
| Файл-версия раз в секунду (`livefile`) | Уже работает на сайте, ожидание не занимает потоки gunicorn, новых процессов нет | Экран узнаёт об изменении с задержкой до 1 с | **Берём.** Задержку убирает общий момент открытия вопроса |
| WebSocket и отдельный ASGI-процесс | Мгновенная доставка | Новый контейнер и общая шина на сервере с 4 ГБ, второй способ связи в проекте | Запасной путь, если задача 16 не уложится в пороги |
| Server-Sent Events через gunicorn | Простой протокол | 30 соединений займут все 8 потоков и остановят весь сайт | Не подходит |

Общий момент открытия: команда «Дальше» ставит `opens_at = now + 2 с`. За это время все экраны получают вопрос и показывают его одновременно. Время ответа считается от `opens_at`, поэтому задержка опроса не портит место по скорости.

## Global Constraints

- Числа из спецификации: 2–30 участников; 1–50 вопросов; имя до 20 знаков; 2–4 варианта, 2–6 строк, 2–5 подсказок; картинка PNG, JPG или WebP до 10 МБ, копия до 2000 точек; сбор живёт 7 дней, разбор и таблица 3 часа без команд.
- Очки: `explanation.md`, раздел «Очки». Других источников нет.
- Названия в интерфейсе и в коде берутся из `glossary.md`. Тексты экранов берутся из `mockups.html`, они не зависят от пола и не повторяют очевидное.
- Верный ответ и закрытые подсказки не попадают в ответы сервера для телефона и общего экрана до разбора. Число ответивших не попадает туда никогда.
- Поведение меняется сначала в карте, затем в коде. Тест на строку состояний содержит её ID: `test_s27_…`.
- Ведущий — любой учитель egormath (`teacher_required`), вход по тем же логину и паролю.
- Внешних хостов нет: шрифты Geologica и Golos Text лежат в `static/vendor`.
- Стили только в `static/css/quiz.css` (обычный CSS, без Tailwind), скрипты только в `static/js/quiz/`. `base.html` и `app.css` не используются.
- На проде раздел закрыт, пока `QUIZ_ENABLED` не равен `1`.
- Комментарии, docstring и коммиты на русском. Перед коммитом `make check`. Один этап — один PR от свежего `main`.

## Review Focus

1. Ведущий нажал «Дальше» дважды или с двух окон: игра переходит на один шаг (задача 7).
2. Ответ пришёл одновременно с закрытием приёма: он либо оценён, либо отклонён, но не остаётся принятым без очков (задача 9).
3. Часы телефона отстают на 10 минут: таймер на экране верный (задача 10).
4. Условие вроде `n^n^n` или `(((…` на 5000 знаков: редактор отвечает ошибкой, сервер не зависает (задача 2).
5. Имя из пробелов, эмодзи, `<b>` или двойник «Аня» и «аня »: имя видно как текст, двойник отклонён (задача 8).

## Файлы

```
public_html/quiz/
  models.py       QuizSet, Question, QuizImage, Game, Round, Participant, Answer
  middleware.py   GameHostMiddleware: хост → quiz.urls
  urls.py         адреса game.egor.am
  condition.py    условие контрпримера: разбор, проверка, подбор
  kinds.py        девять типов: проверка вопроса, проверка ответа, что видно до разбора
  scoring.py      очки, серия, место по скорости (чистые функции)
  sets.py         сохранение, копия, удаление набора
  images.py       приём, копия, отдача и уборка картинок
  engine.py       игра: создание, переходы, сроки
  players.py      вход, личные ссылки, связь, удаление
  answers.py      приём ответа
  payload.py      состояние для телефона, общего экрана и пульта
  views_host.py   вход ведущего, наборы, пульт, итоги
  views_play.py   телефон, общий экран, их JSON
  test_*.py
public_html/templates/quiz/   base, login, sets, set_edit, host, screen, play, results
public_html/static/css/quiz.css
public_html/static/js/quiz/   text.js draw.js clock.js net.js play.js screen.js host.js editor.js
tools/test_quiz.js            node --test для чистых функций JS
tools/quiz_e2e.js             сквозная игра в браузере
tools/quiz_load.py            нагрузка: 30 телефонов
```

---

# Этап 1. Правила игры без экранов

### Task 1: Приложение, модели и хост

**Files:** Create `quiz/{apps,models,middleware,urls,views_play}.py`, `quiz/migrations/0001_initial.py`, `quiz/test_host.py`, `quiz/test_map.py`. Modify `core/settings.py`, `core/views.py`.

**Interfaces — Produces:**
- `QuizSet(owner, title, version:int=1, is_ready:bool, updated_at)`
- `Question(quiz_set, order, kind, text, seconds, double:bool, explanation, data:JSON, image:FK|null)`; `kind` ∈ `tf one num near est err ctr hint poll`
- `QuizImage(owner, token, original, copy, width, height, created_at)`
- `Game(host, source:FK SET_NULL, title, code, invite:'shared'|'personal', scoring:'speed'|'exact', phase, round_no:int, entry_open:bool, phase_at, command_at, host_seen_at)`; `phase` ∈ `lobby question review table finished cancelled`
- `Round(game, no, snapshot:JSON, image:FK|null, opens_at, closes_at, closed_at, voided:bool)`
- `Participant(game, name, name_key:null, link_token, device_token, tab, status:'invited'|'joined'|'removed', seen_at, score, prev_score, streak)`; уникальность `(game, name_key)`, у удалённого `name_key = NULL`
- `Answer(round, participant, value:JSON, received_at, elapsed_ms, correct:null|bool, base, bonus, points, speed_place)`; уникальность `(round, participant)`
- Настройки `QUIZ_ENABLED`, `QUIZ_HOSTS` (по умолчанию `game.localhost` при `DEBUG`, `game.egor.am` на проде)

`data` по типам: `tf {answer:0|1}`, `one/err {options:[…], answer:int}`, `num/near {answer}`, `est {answer, label, from, to, parts, view:'line'|'glass'}`, `ctr {condition, domain:'n'|'z'}`, `hint {hints:[…], answer}`, `poll {options:[…]}`.

- [ ] **Тест:** `test_host.py`
  - `test_game_host_uses_quiz_urls`: `GET / HTTP_HOST=game.localhost` → 302 на `/accounts/login/`; тот же `GET /` на `localhost` отдаёт прежнюю главную; `GET /problems/` на `game.localhost` → 404.
  - `test_disabled_returns_404`: при `QUIZ_ENABLED=False` любой адрес игрового хоста → 404, `/healthz` → 200.
- [ ] **Тест:** `test_map.py::test_every_state_has_a_test` читает `docs/system/game/states.md`, собирает ID `S\d+` и ищет в `quiz/test_*.py`, `tools/test_quiz.js` и `tools/quiz_e2e.js` имена с `s<номер>_` или список `STATES = (…)` у табличного теста. Непокрытые ID сравнивает с множеством `PENDING`; лишний ID в `PENDING` тоже ошибка. Сейчас в `PENDING` все 132.
- [ ] Запустить `cd public_html && python manage.py test quiz` → FAIL.
- [ ] Написать модели, middleware (первым в списке, ставит `request.urlconf = 'quiz.urls'`), настройки и миграцию. Добавить `game.localhost` в `ALLOWED_HOSTS` по умолчанию.
- [ ] Тесты → OK, `make check` → OK. Коммит «Викторина: приложение, модели и свой хост».

### Task 2: Условие контрпримера

**Files:** Create `quiz/condition.py`, `quiz/test_condition.py`.

**Interfaces — Produces:**
- `class ConditionError(ValueError)`
- `compile_condition(text: str) -> Callable[[int], bool]`
- `matches(text: str, n: int) -> bool` — с `lru_cache` на разбор
- `find(text: str, domain: str, limit: int = 5) -> list[int]` — перебор `1..2000`, для `'z'` после каждого `n` идёт `-n`; список чисел через `;` возвращается как есть

Грамматика повторяет `cond` из `prototype.html`: `или` < `и` < `не` < сравнение < `+ -` < `* /` и умножение без знака < унарный минус < `^` (правоассоциативна). Считать в `Fraction`, без `eval`. Простоту проверяет `sympy.isprime`.

- [ ] **Тест:**

```python
def test_find(self):
    self.assertEqual(find('не простое(n^2+n+41)', 'n'), [40, 41, 44, 49, 56])
    self.assertEqual(find('n делится на 6 и n > 10', 'n', 3), [12, 18, 24])
    self.assertEqual(find('n^2 < n', 'z'), [])
    self.assertEqual(find('n^3 < n', 'z', 2), [-2, -3])
    self.assertEqual(find('4; 9; 25', 'n'), [4, 9, 25])
def test_accepts_answer_the_author_did_not_expect(self):
    self.assertTrue(matches('не простое(n^2+n+41)', 81))
def test_bad_text(self):
    for text in ('', 'n+1', 'простое(', 'n > 1)', 'импорт(n)', 'n^n^n > 1 и', '(' * 5000):
        with self.subTest(text[:20]), self.assertRaises(ConditionError):
            compile_condition(text)
def test_huge_power_is_quick(self):
    self.assertFalse(matches('n^n^n > 1', 1_000_000))   # < 0,1 с
def test_division_by_zero_does_not_match(self):
    self.assertFalse(matches('1/(n-1) > 0', 1))
```

- [ ] FAIL → написать → OK. Пределы: 300 знаков, вложенность 30, значение по модулю до 10^300. Если значение вышло за предел, подбор пропускает число, а `matches` бросает `TooBig`: телефон просит число поменьше. Работа подбора ограничена, слишком сложное условие даёт `ConditionTooHard`. Коммит.

### Task 3: Типы вопросов и очки

**Files:** Create `quiz/kinds.py`, `quiz/scoring.py`, `quiz/test_kinds.py`, `quiz/test_scoring.py`.

**Interfaces — Produces:**
- `kinds.errors(q: dict) -> list[str]` — тексты ошибок из `check` прототипа; пустой список означает готовый вопрос. `q` — поля `Question` словарём
- `kinds.parse_number(text) -> Fraction | None` — `12,5`, `1/2`, `604 800`, `-3`
- `kinds.clean_answer(snapshot: dict, raw) -> value`; бросает `AnswerError(code)` с кодом `not_number`, `wrong_domain`, `too_big` или `bad_choice`
- `kinds.is_correct(snapshot, value) -> bool | None` — `None` у `near`, `est`, `poll`
- `kinds.public(snapshot, open_hints: int) -> dict` — без `answer`, `condition`, `explanation` и закрытых подсказок
- `kinds.reveal(snapshot) -> dict` — верный ответ, пояснение, все подсказки
- `scoring.open_hints(snapshot, elapsed_ms) -> int`, `scoring.price(snapshot, open_hints) -> int`
- `scoring.score_round(snapshot, mode, players: list[Entry]) -> list[Result]`; `Entry(pk, value, elapsed_ms, streak)`, у пропуска `value=None`; `Result(pk, correct, base, bonus, points, streak, speed_place, only)`

- [ ] **Тест `test_scoring.py`** — каждая строка таблицы «Очки»:

```python
speed(4_000, 20) == 1000; speed(5_000, 20) == 1000; speed(12_500, 20) == 750; speed(20_000, 20) == 500
near: отклонения 0, 10, 20, 30 -> 1000, 800, 400, 0;  одно неточное -> 800;  равные отклонения -> равные очки
est: 3/8 на 0..1, ответ 0.42 -> 820;  отклонение 1/4 шкалы -> 0;  точно -> 1000
hint: 4 подсказки за 40 с, ответ на 0, 10, 29.9, 39 с -> 1000, 800, 600, 400 при mode 'speed' и 'exact'
серия: третий верный подряд -> bonus 100;  double -> base*2, bonus остаётся 100
пропуск и неверный -> streak 0;  near, est, poll серию не меняют
speed_place только у верных; один верный -> only=True, speed_place=None
```

- [ ] **Тест `test_kinds.py`:** у каждого типа один готовый вопрос и все его ошибки; `public()` ни одного типа не содержит верного ответа (проверка по всем девяти); `clean_answer`: `ctr` с `domain='n'` и `-3` → `wrong_domain`, `2 000 000` → `too_big`, `num` и `abc` → `not_number`.
- [ ] FAIL → написать → OK. Округление: половина вверх, как `Math.round` в прототипе. Коммит. **PR этапа 1.**

# Этап 2. Наборы

### Task 4: Вход ведущего и хранение наборов

**Files:** Create `quiz/sets.py`, `quiz/views_host.py`, `templates/quiz/{base,login,sets}.html`, `static/css/quiz.css`, `static/vendor/{geologica,golos}/`, `quiz/test_sets.py`. Modify `quiz/urls.py`, `static/vendor/README.md`.

**Interfaces — Consumes:** `kinds.errors`. **Produces:**
- `sets.save(quiz_set, version: int, payload: dict) -> SaveResult(ok, version, errors: dict[int, list[str]], conflict: bool)`; `payload = {title, questions: [{id|null, kind, text, seconds, double, explanation, data, image_token|null}], bad_formulas: [номер…]}`
- `sets.copy(quiz_set) -> QuizSet`, `sets.delete(quiz_set)`
- Адреса: `/accounts/login/`, `/accounts/logout/`, `/` (список), `/sets/new/`, `/sets/<id>/`, `/sets/<id>/save/`, `/sets/<id>/copy/`, `/sets/<id>/delete/`

**Состояния:** S1–S18, S20, S21.

- [ ] **Тест:** по одному на строку, ключевые проверки: S4 логин остаётся в поле; S9 и S10 название кончается на «копия»; S13 текст с ошибками сохранён, `is_ready=False`, `errors={0: [...]}`; S14 готовый набор стал неполным; S17 `version` старше → `conflict=True`, база не изменилась; S21 игра прошлого запуска осталась со своими вопросами. Плюс: чужой набор → 404, ученик → 403, 51 вопрос → ошибка, `bad_formulas=[2]` делает набор неполным.
- [ ] FAIL → написать → OK. Сохранение идёт в `transaction.atomic` с `select_for_update` на набор. Шрифты взять из npm `@fontsource-variable/geologica` и `@fontsource-variable/golos-text` (woff2, latin и cyrillic, с лицензиями). Цвета и размеры `quiz.css` взять из `:root` прототипа.
- [ ] Убрать ID из `PENDING`. Коммит.

### Task 5: Картинки

**Files:** Create `quiz/images.py`, `quiz/management/commands/cleanup_quiz.py`, `quiz/test_images.py`. Modify `quiz/urls.py`.

**Interfaces — Produces:**
- `images.accept(owner, uploaded) -> QuizImage`; `ImageError` с текстом «Подходят PNG, JPG и WebP до 10 МБ»
- `images.url(image) -> str` — `/img/<token>`, `Cache-Control: public, max-age=31536000, immutable`
- `images.cleanup(now) -> int` — удаляет файлы без вопросов и раундов старше суток

**Состояния:** серверная часть S111, S114, S117, S121, S128.

- [ ] **Тест:** PNG 3000×1500 → копия 2000×1000, исходник цел; JPG с EXIF-поворотом стоит правильно; PNG остаётся PNG; `.png` с текстом внутри, SVG и файл 11 МБ → `ImageError`; замена картинки в наборе не меняет раунд (L16); картинка раунда переживает удаление вопроса, а после удаления игры `cleanup` стирает файл.
- [ ] FAIL → написать → OK (Pillow: `verify()`, `exif_transpose`, предел 50 млн точек). `QuizImage.owner` не даёт удалить ведущего (L1), поэтому `cleanup` с параметром `--owner` стирает его ненужные картинки сразу. Коммит.

### Task 6: Редактор набора

**Files:** Create `templates/quiz/set_edit.html`, `static/js/quiz/{text,draw,editor}.js`, `tools/test_quiz.js`, `tools/quiz_e2e.js`. Modify `quiz/views_host.py`, `quiz/urls.py`, `.github/workflows/ci.yml` (`node --test tools/test_canvas.js tools/test_quiz.js`).

**Interfaces — Produces:**
- `QuizText.render(text) -> html`, `QuizText.badFormulas(text) -> string[]`, `QuizText.fit(root)` — `tx`, `badTex`, `fit` прототипа
- `QuizDraw.glass/ruler/lines/options/hints/picture` — рисунки прототипа. Их используют редактор, телефон и общий экран
- `POST /sets/condition/ {condition, domain} -> {numbers: […], more: bool} | {error}` — подбор чисел считает сервер, второго разборщика в JS нет

**Состояния:** клиентская часть S15–S18, S111–S121.

- [ ] **Тест `test_quiz.js`:** `render('$\\frac{3}{8}$')` содержит `katex`; `render('<b>')` экранирован; `render('5\\$')` → `5$`; `badFormulas('$\\frac{1$')` → одна; десятичная запятая `$1,5$` без пробела.
- [ ] **Тест `quiz_e2e.js --part editor`:** собрать набор из девяти типов, вставить картинку из буфера, исправить формулу в окне MathLive, увидеть предпросмотр телефона и общего экрана, сохранить без связи (S15), сохранить из второго окна (S17).
- [ ] FAIL → написать → OK. Коммит. **PR этапа 2.** Egor проверяет: удобно ли собрать свой набор.

# Этап 3. Первая живая игра

### Task 7: Ход игры

**Files:** Create `quiz/engine.py`, `quiz/test_engine.py`. Modify `docs/system/game/explanation.md` (две секунды до открытия вопроса, вопрос появляется у всех одновременно).

**Interfaces — Consumes:** `scoring.score_round`, `kinds.*`. **Produces:**
- `create_game(quiz_set, invite, scoring) -> Game` — раунды создаются сразу, `code` из 4 знаков без похожих (`0O1IL`)
- `command(game_id, name, seen_phase, seen_round, now=None) -> Game`; `name` ∈ `start next close finish cancel open_entry close_entry`. Команда с устаревшими `seen_*` не меняет игру
- `tick(game_id, now=None) -> Game` — просроченные переходы: конец времени, 7 дней, 3 часа
- `close_round(round, now)` — внутри блокировки: ставит `closed_at`, вызывает `score_round`, пишет ответы и очки участников
- `touch(game, *who)` — `livefiles.touch('quiz'|'quiz-screen'|'quiz-host', game.pk)`
- `OPEN_LEAD = 2 с`

**Состояния:** S19, S22–S45, S51–S60, S64–S70, S129, S130.

- [ ] **Тест:** по строке на состояние, время передаётся через `now`. Строки «невозможно» проверяет один табличный тест: команда в каждом чужом состоянии оставляет `phase` и `round_no` прежними. Отдельно: `next` дважды с одним `seen_round` → один шаг; запрос через час после срока закрывает приём временем `closes_at`, а не временем запроса; S36 после опроса нет таблицы; S52 открытый раунд `voided=True` и очков не даёт; правка набора после запуска не меняет раунд (L7).
- [ ] FAIL → написать → OK. Любой переход начинается с `Game.objects.select_for_update()`. `tick` вызывают все чтения состояния; без просрочки он делает один SELECT без блокировки. Коммит.

### Task 8: Участники

**Files:** Create `quiz/players.py`, `quiz/test_players.py`.

**Interfaces — Produces:**
- `join(code, name, now) -> Participant`; `JoinError(code)`: `full name_taken closed finished cancelled empty_name`
- `enter(device_token, tab, now) -> Participant | None` — новая вкладка вытесняет прежнюю
- `heartbeat(participant, tab, now) -> 'ok' | 'replaced' | 'removed'` — телефон шлёт раз в 10 с
- `leave(participant, tab, now)` — `sendBeacon` при закрытии страницы
- `is_online(participant, now) -> bool` — `seen_at` не старше 25 с
- `remove(participant, now)`

**Состояния:** S73–S77, S86–S93, S108.

- [ ] **Тест:** по строке на состояние; 31-й участник → `full`; «Аня», «аня » и «АНЯ» — одно имя; пустое имя и 21 знак отклонены; `<b>Я</b>` приходит в JSON как текст; одновременный вход с одним именем → один участник; удалённый освобождает место и имя, его ответы исчезают из разбора, очки остальных прежние; после удаления последнего не ответившего приём закрывается.
- [ ] FAIL → написать → OK. `device_token` хранится в cookie на год (`HttpOnly`, `SameSite=Lax`). Коммит.

### Task 9: Ответ и состояние экранов

**Files:** Create `quiz/answers.py`, `quiz/payload.py`, `quiz/views_play.py` (JSON), `quiz/test_answers.py`, `quiz/test_payload.py`.

**Interfaces — Produces:**
- `answers.submit(participant, round_no, raw, now) -> 'accepted' | 'late' | код AnswerError`
- `payload.player(participant, now)`, `payload.screen(game, now)`, `payload.host(game, now) -> dict`; общие поля: `server_now` (мс), `phase`, `round_no`, `rounds`, `opens_at`, `closes_at`, `question` (`kinds.public`), `next_image`; `null` вместо поля, которого экрану знать нельзя
- Адреса: `GET /g/<code>/state/`, `POST /g/<code>/{join,answer,beat,leave}/`, `GET /screen/<token>/state/`, `GET /host/<id>/state/`, `POST /host/<id>/command/`

**Состояния:** S94–S101, S103–S107, S131, S132.

- [ ] **Тест `test_answers.py`:** по строке на состояние; ответ за 1 мс до `closes_at` принят, в `closes_at` отклонён; ответ до `opens_at` отклонён; второй ответ возвращает `accepted` и не меняет первый; ответ последнего на связи закрывает приём (S29); `TransactionTestCase`, который пропускается на SQLite и запускается с `DB_ENGINE=mysql` (стенд `tools/stage.sh`): 30 параллельных ответов и закрытие → у каждого ответа есть оценка либо отказ `late`.
- [ ] **Тест `test_payload.py`:** во время вопроса JSON телефона и общего экрана всех девяти типов не содержит верного ответа, закрытой подсказки и числа ответивших; пульт содержит ответ участника и `correct` сразу; у `near`, `est`, `poll` поле `correct` равно `null`; `ahead` — участник на место выше и его очки; `player` делает не больше 6 запросов к базе, `screen` и `host` не больше 8 при 30 участниках.
- [ ] FAIL → написать → OK. Ответ трогает только `quiz-host`; закрытие приёма трогает все три файла; вход трогает `quiz-screen` и `quiz-host`. Верное число экраны получают и в записи автора (`1/3`), и десятичной дробью. Коммит.

### Task 10: Телефон

**Files:** Create `templates/quiz/play.html`, `static/js/quiz/{clock,net,play}.js`. Modify `quiz/views_play.py`, `tools/test_quiz.js`, `tools/quiz_e2e.js`.

**Interfaces — Produces:**
- `QuizClock.sync(serverNow, sentAt, receivedAt)`, `QuizClock.now()` — поправка часов по ответу с наименьшей задержкой
- `QuizNet.start({liveUrl, stateUrl, onState, onOffline})` — файл-версия раз в 1 с через `EgorLiveFile.watch`; в `opens_at`, `closes_at` и при открытии подсказки запрашивает состояние сам, со случайной задержкой до 300 мс; нет связи после двух неудач подряд
- `QuizNet.send(url, body, {until})` — повторяет отправку до срока

Типы на этом шаге: `tf`, `one`, `num`, `near`, `poll`. **Состояния:** S102, клиентская часть S90, S94, S97, S100, S104.

- [ ] **Тест `test_quiz.js`:** часы телефона −600 с → `QuizClock.now()` отличается от серверных меньше чем на 50 мс при задержке 100 мс; `send` повторяет после обрыва и прекращает в `until`; вопрос не рисуется раньше `opens_at`.
- [ ] **Тест `quiz_e2e.js --part play`** на ширине 360 и 390: вход, имя занято, ответ, повтор без связи, возвращение после перезагрузки. Горизонтальной прокрутки нет.
- [ ] FAIL → написать → OK. Коммит.

### Task 11: Общий экран и пульт

**Files:** Create `templates/quiz/{host,screen}.html`, `static/js/quiz/{host,screen}.js`. Modify `requirements.txt` (`segno>=1.6,<2`), `quiz/views_host.py`, `tools/quiz_e2e.js`.

**Состояния:** S46–S50, экраны S22, S23, S25, S27, S33, S38, S48, S51, S52, S65.

- [ ] **Тест (Django):** страница пульта чужого ведущего → 404; общий экран открывается по своему токену без входа; QR-код ведёт на `https://<хост>/<code>`; `host_seen_at` старше 25 с → телефон получает `host_offline: true` только в разборе и таблице (S46–S50).
- [ ] **Тест `quiz_e2e.js --part game`:** три телефона, экран и пульт проходят пять вопросов до пьедестала; пульт показывает ответ и ✓ или ✕ сразу; на телефоне верная строка «Впереди Мариам, … очков», место по скорости и «Верный ответ только у вас».
- [ ] FAIL → написать → OK. Коммит. **PR этапа 3.** Egor проводит на localhost первую игру с двух-трёх телефонов в своей сети.

# Этап 4. Все типы, картинки и формулы

### Task 12: Прикидка, ошибка, контрпример, подсказки, картинки

**Files:** Modify `static/js/quiz/{play,screen,host,draw}.js`, `static/css/quiz.css`, `tools/quiz_e2e.js`, `quiz/test_payload.py`.

**Состояния:** S109, S110, S122–S127, экраны S129, S131.

- [ ] **Тест `quiz_e2e.js --part kinds`** — все девять типов на экране 1280×720 и телефонах 360×640 и 390×844: отметка двигается пальцем и клавишами, число под ней не видно; подсказка появляется у всех в пределах 1,5 с, в ответах сервера её раньше нет; картинка сохраняет пропорции (отношение сторон ±1%), фон белый, таймер полосой; картинка открывается на весь экран; при ошибке загрузки телефон предлагает загрузить снова и принимает ответ; шесть строк с формулами помещаются на 360×640.
- [ ] FAIL → написать → OK. Следующую картинку телефон загружает во время таблицы, со случайной задержкой до 2 с. Сравнить экраны с `mockups.html`. Коммит. **PR этапа 4.**

# Этап 5. Личные ссылки, перерывы, итоги

### Task 13: Личные ссылки

**Files:** Modify `quiz/{players,views_host,views_play,urls}.py`, `templates/quiz/host.html`, `static/js/quiz/host.js`; Test `quiz/test_links.py`.

**Interfaces — Produces:** `invite(game, names: list[str]) -> list[Participant]`, `enter_link(link_token, tab, now) -> Participant`; адрес `/p/<link_token>`, 22 знака из `secrets.token_urlsafe(16)`.

**Состояния:** S71, S72, S78–S85.

- [ ] **Тест:** по строке на состояние; список имён вставляется столбцом; второй телефон по той же ссылке получает игру, первый видит «Игра открыта на другом устройстве»; в игре с личными ссылками общего входа нет; предпросмотр ссылки в мессенджере (`GET` без JS) не переводит участника «на связь».
- [ ] FAIL → написать → OK. Кнопки «Скопировать ссылку» и «Скопировать все». Коммит.

### Task 14: Итоги, удаление и уборка

**Files:** Create `templates/quiz/results.html`, `quiz/test_results.py`. Modify `quiz/views_host.py`, `cleanup_quiz.py`, `deploy/vps/crontab.example`.

**Состояния:** S61–S63.

- [ ] **Тест:** S61 удаляет участников, ответы и имена; итоги показывают места, очки, долю верных и ошибки каждого; `voided` раунд не входит; `cleanup_quiz` вызывает `tick` у игр старше срока и `images.cleanup`; повторный запуск ничего не меняет.
- [ ] FAIL → написать → OK. Коммит.

### Task 15: Сверка с картой

**Files:** Modify `quiz/test_map.py`, `.github/workflows/ci.yml`, `docs/system/game/*.md` при расхождениях.

- [ ] `PENDING` пуст, `test_every_state_has_a_test` → OK. Скрипты links-first `check_map.py` и `check_text.py` → «нарушений нет».
- [ ] Добавить в CI отдельное задание `quiz-e2e`: `quiz_e2e.js` целиком в Chromium, Firefox и WebKit → OK. Коммит. **PR этапа 5.**

# Этап 6. Нагрузка и запуск

### Task 16: Нагрузка

**Files:** Create `tools/quiz_load.py`; Modify `docs/PERF_AUDIT_2026-11.md` (раздел с результатом).

- [ ] Поднять стек `deploy/vps/compose.local.yaml` (gunicorn 2×4, MySQL, пределы памяти как на проде). Скрипт играет 10 вопросов за 30 телефонов, экран и пульт и одновременно открывает каталог задач 2 раза в секунду.
- [ ] Пороги: ответ участника p95 < 300 мс; смена экрана у всех < 1,5 с; каталог замедлился не больше чем на 20%; 0 потерянных ответов; память web < 700 МБ.
- [ ] Порог не выполнен → сначала кэш общей части состояния на `(game, phase, round_no)`, затем `GUNICORN_THREADS=8`. Если и это не помогло, вернуться к разделу «Почему так» и решить с Egor. Коммит.

### Task 17: Запуск на game.egor.am

**Files:** Modify `deploy/VPS.md`, `deploy/vps/env.example`, `AGENTS.md`, `docs/USERS.md`.

- [ ] Описать в `VPS.md`: A-запись `game.egor.am`, `EGORMATH_HOSTS`, `ALLOWED_HOSTS`, `QUIZ_ENABLED`, строка cron, откат (`QUIZ_ENABLED=0` и перезапуск web). Коммит. **PR этапа 6.**
- [ ] **Egor:** добавить A-запись `game.egor.am` на адрес сервера, слить PR, выполнить `deploy.sh`. Выкладку агент не делает.
- [ ] Проверка после выкладки: `/healthz` отвечает на обоих хостах, сертификат выдан, пробная игра на iPhone (Safari) и Android (Chrome), одна по видеозвонку.

## Что проверяет Egor

| После этапа | Проверка |
|---|---|
| 2 | Собрать на localhost свой набор из 5–10 вопросов |
| 3 | Сыграть с двух-трёх телефонов в одной сети |
| 4 | Посмотреть все девять типов на проекторе |
| 5 | Пригласить двоих по личным ссылкам, прервать игру и вернуться в неё |
| 6 | Добавить DNS-запись, выложить, провести игру с участниками |
