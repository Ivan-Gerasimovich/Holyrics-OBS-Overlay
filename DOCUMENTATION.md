# Holyrics Studio — техническая документация

Актуально для версии **2.1**. Быстрый старт и инструкция оператора — в [README.md](README.md).

## 1. Назначение и границы

Локальный сервис читает текущий слайд из веб-окна **Holyrics**, очищает и
структурирует текст (песни и библейские стихи), применяет оформление и отдаёт
результат в **OBS Browser Source** через WebSocket. Панель оператора
(**Cockpit**) показывает тот же `overlay.html` в режиме `preview` и переводит
подготовленный слайд в эфир только по явному действию.

Ограничения развёртывания:
- На продакшн-ПК Holyrics, сервер и OBS работают на одной машине (`127.0.0.1`).
- Для тестирования на ноутбуке без Holyrics используется `run_local_test.py` +
  `mock_holyrics.py` в изолированной песочнице `.local-test/`.

## 2. Архитектура и структура проекта

```text
Holyrics DOM (#visible .music_slide | .bible_slide)
    │  Playwright-воркер (polling 350 мс, блокировка image/media/font)
    ▼
source_parser.py  ──►  Source (kind, lines, header, text, version, raw_html)
    │
    ▼
engine.build_view(source, config)
    ├── live_view    ──► WebSocket ──► templates/overlay.html (OBS)
    └── preview_view ──► WebSocket ──► templates/overlay.html?channel=preview (Cockpit iframe)
```

| Файл / папка | Ответственность |
|---|---|
| `app.py` | FastAPI, REST API, WebSocket, единый heartbeat (4 с), проверка Origin, `lifespan` |
| `engine.py` | Состояние `live`/`preview`/`holyrics`, `hold`, пересборка view при смене настроек |
| `config.py` | Единые defaults, валидация, частичный merge, атомарное сохранение (`.bak`), CRUD пресетов |
| `models.py` | Dataclass `Source` (включая `version` для Библии) и `empty_view()` |
| `source_parser.py` | HTML-парсинг (`html.parser`), скрытые элементы, `<script>`/`<style>`, Библия (`.bible-header`, `<b>`, ссылка в конце, перевод `(RST95)`) |
| `parser_engine.py` | Заголовки, повторы, многоточия, сервисные строки, точная DP-балансировка строк |
| `holyrics_worker.py` | Playwright-воркер с блокировкой тяжёлых ресурсов, reconnect и статусом источника |
| `templates/overlay.html` | Единственный рендерер: стиль, обводка `-webkit-text-stroke`, `text-wrap: balance`, `auto_fit`, watchdog 15 с |
| `templates/cockpit.html` | Панель оператора: iframe-preview, эфир/hold, ручной ввод, частичные патчи конфига, пресеты, диагностика |
| `presets_data.py` | Встроенные пресеты для `setup_project.py` (синхронизированы с `presets/*.json`) |
| `presets/` | JSON-пресеты (встроенные и пользовательские) |
| `mock_holyrics.py` | Локальная имитация Holyrics (`/view/text` + панель управления и сбой DOM) |
| `run_local_test.py` | Запуск стенда на ноутбуке с песочницей `.local-test/` |
| `screenshot_gallery.py` | Визуальная галерея всех пресетов и режимов (не тест) |
| `setup_project.py` / `setup.py` | Создание отсутствующих `config.json` и встроенных пресетов без перезаписи |
| `tests/` | Автотесты `pytest` |
| `docs/examples/` | Эталонные скриншоты проблемных кейсов (`Bad_Example.jpeg`, `lots-of-text.jpeg`) |

## 3. Модель состояния и эфира

`Engine` разделяет три источника:
- `holyrics_source` — последний слайд, прочитанный из Holyrics;
- `live_source` / `live_view` — то, что отображается в OBS (`?channel=live`);
- `preview_source` / `preview_view` — то, что отображается в Cockpit (`?channel=preview`).

Правила переходов:
1. `set_holyrics_source()` всегда обновляет `holyrics_source`; `live` обновляется только при `hold == false`.
2. `set_preview_source()` (тестовые кнопки, ручной текст, ручная Библия) меняет только `preview`.
3. `take_preview_to_live()` копирует `preview` → `live` и включает `hold`.
4. `resume_live()` / `release_hold()` снимают `hold` и возвращают `live` к `holyrics_source`.
5. `clear_air()` очищает `live` и включает `hold`.
6. `update_config()` и `apply_preset()` пересобирают **оба** view из сохранённых `Source` — смена `header_mode`, `merge_mode`, `repeat_mode`, `dots_mode` и `bible_version_mode` видна мгновенно.

## 4. Парсер песен (`parser_engine.py`)

### Заголовки
Заголовком считается только точное совпадение с грамматикой секций:
- `Припев`, `Припев:`, `[Припев]`, `припев`;
- `Куплет IV`, `1 куплет`, `2-й куплет`, `II Припев:`;
- `Bridge`, `Запев`, `Pre-chorus`, `Часть 1`, `1.`.

Обычные строки вроде «Припев звучит в сердце» или «Он сказал:» заголовком **не** считаются.
Проверка заголовка выполняется **до** `apply_repeat_mode`, поэтому «Припев (2 раза)» распознаётся корректно, а одиночный маркер `(х2)` не приклеивается к заголовку.

### Повторы
Поддерживаются `(x2)`, `[x2]`, `x2`, `х2`, `×2`, `2 раза`, `2 р.` с проверкой границ слова («стих2», «box2», «Люблю Тебя 2 раза» остаются нетронутыми). Пробелы перед знаками препинания после вырезания схлопываются.
Режимы `repeat_mode`: `text` (`(x2)`), `badge` (`×2`), `hide`.

### Склейка и балансировка
- `smart_2` — до 2 сбалансированных строк (две короткие ≤ 60 симв. сливаются в одну; при 9+ строках переход на 4).
- `smart_4` — до 4 сбалансированных строк.
- `pair` — попарно (1+2, 3+4, …).
- `none` — без склейки, но с очисткой.

`best_partition()` использует точное динамическое программирование `O(n²·k)` с учётом пробелов между склеенными строками и штрафом за превышение 80 символов.

## 5. Парсер HTML и Библии (`source_parser.py`)

Общий `_VisibleTextParser` (stdlib `html.parser`):
- вырезает `display: none`, `visibility: hidden`, `hidden`, `aria-hidden="true"`, классы `hidden`/`hide`/`sr-only`;
- полностью пропускает `<script>`, `<style>`, `<noscript>`, `<template>`;
- корректно раскручивает стек при битых вложенных тегах внутри скрытых элементов;
- сохраняет `<br>` и блочные границы как `\n`, нормализует `&nbsp;` (`\xa0`).

Извлечение метаданных Библии (`extract_bible_meta`):
1. Заголовок берётся из `.bible-header` (поддерживаются вложенные `<span>`).
2. Fallback — первый видимый `<b>`/`<strong>` (в т.ч. внутри обёртки `<div>`), только если похож на ссылку (`\d+:\d+`).
3. Если заголовок пуст, ищется **ссылка в конце текста** (напр. `Ис 9:6`, `(Ин. 3:16)`, `1 Кор 13:4-7`, `Псалом 22:1`). Требуется заглавная буква книги или порядковый номер, чтобы не трогать время вроде «в 18:30».
4. **Версия перевода** (`(RST95)`, `(RST)`, `[SYNO]`, `(NRT)`, `(НРП)`, `(NIV)` и т.д.) отделяется из заголовка и конца текста (даже если перенеслась на отдельную строку) и сохраняется в `Source.version`. В `build_view()`:
   - `bible_version_mode = "hide"` (по умолчанию) — полностью скрывается;
   - `bible_version_mode = "keep"` — аккуратно выводится в заголовке рядом со ссылкой (`Ис 9:6 (RST95)`).

## 6. Рендеринг и типографика (`templates/overlay.html`)

- **Единый рендерер:** Cockpit встраивает настоящий `overlay.html?channel=preview` в iframe 1920×1080 и масштабирует через `ResizeObserver`.
- **Чистая обводка:** `-webkit-text-stroke` + `paint-order: stroke fill`; у `.badge-pill` и `.repeat-tag` обводка и тень сброшены, чтобы бейджи всегда оставались читаемыми.
- **Типографика для длинных текстов:**
  - `text-wrap: balance` на строках песен, заголовках и теле стиха — убирает «висячие» одиночные слова.
  - **`auto_fit`** (включён по умолчанию отдельно для `music` и `bible`): при `height_mode: "auto"` измеряет `offsetHeight` в 1920×1080 и бинарным поиском плавно уменьшает `font-size`, `line-height`, `letter-spacing`, `padding-y` и заголовок, если текст превышает комфортную высоту нижней трети (`255px` для песен, `285px` для Библии).
- **Карточка и Библия:** мягкая тень и тонкая грань/верхняя линия (без дорогого `backdrop-filter: blur`); у заголовка Библии — декоративные тонкие направляющие линии цвета `header_color`.
- **Watchdog и производительность:** сервер шлёт один heartbeat раз в `4с`; overlay сбрасывает экран по watchdog только через `15с` молчания. Одинаковые payload'ы игнорируются по сигнатуре без пересоздания DOM.

## 7. Конфигурация (`config.py`)

Единый источник defaults — `DEFAULT_CONFIG` в `config.py`; `config.json` хранит только overrides.
- Корневые ключи: `merge_mode`, `header_mode`, `repeat_mode`, `dots_mode`, `bible_version_mode`.
- Секции `music` и `bible`: типографика, цвета (`#RGB`/`#RRGGBB`, `rgba(...)` для `shadow_color`), геометрия, обводка, тень, `auto_fit` (bool).
- Валидация диапазонов, типов, enum и шрифтов; сохранение атомарное (`temp` + `fsync` + `os.replace` + `.bak`).
- Cockpit отправляет **только изменённые поля** (partial patch), отменяет debounce при применении пресета и делает flush перед сохранением нового пресета.
- Пресеты применяются по секциям: music-пресет не сбрасывает Bible и parser-режимы.

## 8. API и WebSocket

| Метод | URL | Назначение |
|---|---|---|
| `GET` | `/` | OBS overlay (`?channel=live` или `?channel=preview`) |
| `GET` | `/cockpit` | Панель оператора |
| `GET` | `/api/state` | Полный payload (`live`, `preview`, `config`, `hold`, `source_status`, `clients`, `version`) |
| `GET` | `/api/health` | Статус источника, `hold`, число WS-клиентов |
| `POST` | `/api/config` | Частичное или полное обновление конфига (422 при ошибке валидации) |
| `GET` | `/api/presets` | Список пресетов |
| `POST` | `/api/presets` | Сохранить текущий стиль как пользовательский пресет |
| `POST` | `/api/presets/{id}/apply` | Применить пресет по секциям; возвращает полный payload |
| `DELETE` | `/api/presets/{id}` | Удалить пользовательский пресет (`is_custom: true`) |
| `POST` | `/api/test-slide` | `music`/`bible`/`empty` → `preview`; `take`/`resume_live`/`clear`/`hold`/`release` → `live` |
| `WS` | `/ws` | Broadcast payload; проверка `Origin` через `urlparse` (`localhost`, `127.0.0.1`, `testserver`) |

### Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `HOLYRICS_URL` | `http://localhost:8090/view/text` | URL страницы Holyrics |
| `HOLYRICS_POLL_INTERVAL` | `0.35` | Интервал опроса воркера, сек (минимум `0.1`) |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8080` | Адрес и порт сервера |
| `APP_CONFIG_FILE` | `config.json` | Альтернативный путь к конфигу |
| `APP_PRESETS_DIR` | `presets/` | Альтернативная папка с пресетами |
| `DISABLE_WORKER` | `0` | `1` — не запускать Playwright-воркер |

## 9. Тестирование

```bash
# Автотесты
uv run pytest

# Локальный ручной стенд на ноутбуке (изолированная песочница .local-test/)
uv run python run_local_test.py --open

# Сбросить песочницу к актуальным config.json и presets/
uv run python run_local_test.py --reset --open
```

`run_local_test.py` запускает `mock_holyrics.py` и `app.py` с реальным
Playwright-воркером и не трогает продакшн-файлы.

## 10. Известные ограничения

- DOM-контракт Holyrics (`#visible .music_slide` / `.bible_slide`) не версионирован; при изменениях в Holyrics воркер сообщит `error`, а оператор может использовать ручной ввод в Cockpit.
- Сервер слушает только `127.0.0.1`; удалённый доступ требует отдельного безопасного туннеля и авторизации.
- Google Fonts требуют интернета; для полностью офлайн-машины стоит локально разместить WOFF2-файлы.
