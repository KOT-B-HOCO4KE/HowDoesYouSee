# Апертура — симулятор зрения с открытым API

Веб-приложение: пользователь загружает фотографию, настраивает рефракцию (близорукость, дальнозоркость, астигматизм, пресбиопию) и другие нарушения зрения — и видит, как эту сцену увидел бы человек с такими параметрами. То же самое доступно программно через HTTP API.

- **UI:** `http://127.0.0.1:8000/` — сравнение «оригинал / как видит глаз» шторкой, пресеты, живой пересчёт, скачивание PNG/JPEG.
- **API:** `POST /api/v1/simulate` (multipart) и `POST /api/v1/simulate/base64` (JSON), документация — `/docs` (Swagger UI), `/redoc`, `/openapi.json`.
- **Стек:** Python 3.14, FastAPI, NumPy, SciPy, Pillow; фронтенд — статические HTML/CSS/JS без сборщика и внешних CDN.

> Это образовательная и исследовательская модель. Она не является медицинским изделием, не ставит диагноз и не заменяет офтальмолога или оптометриста.

---

## Быстрый старт

### Windows (PowerShell)

```powershell
cd C:\Users\KOTBHOCO4KE\new\Website
.\run.ps1
```

Скрипт создаст `.venv`, установит зависимости и запустит сервер на `http://127.0.0.1:8000`.

Вручную:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Linux / macOS / Git Bash

```bash
cd Website
chmod +x run.sh && ./run.sh
```

### Тесты

```bash
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

75 автоматических тестов покрывают оптику, конвейер изображений, API, ошибки, лимиты, API-ключи, rate limiting и CORS.

---

## Что моделируется

| Группа | Параметры | Что происходит с изображением |
|---|---|---|
| Близорукость / дальнозоркость | `sphere_d` | Дефокус: кружок рассеяния растёт с диоптриями и диаметром зрачка |
| Астигматизм | `cylinder_d`, `axis_deg` | Разная рефракция в двух главных меридианах: эллиптический / линейный PSF, повёрнутый по оси |
| Пресбиопия и аккомодация | `age_years`, `viewing_distance_m`, `accommodation_amplitude_d` | Запас аккомодации по возрасту; глаз фокусируется на круг наименьшего рассеяния для текущей дистанции |
| Катаракта | `cataract`, `cataract_type` | Ядерная: желтизна, поглощение, дымка. Кортикальная: ореолы и блики. Субкапсулярная: центральная вуаль и яркие блики |
| Глаукома (поздняя) | `glaucoma` | Неровное сужение поля зрения, тёмный размытый «призрак» периферии, сохранённый центральный островок |
| Макулодистрофия (ВМД) | `amd` | Волнистое искажение вокруг центра (метаморфопсия) и центральная скотома |
| Плавающие помутнения | `floaters` | Полупрозрачные нити, кольца и точки перед сетчаткой |
| Цветовосприятие | `color_deficiency`, `color_deficiency_severity` | Протанопия / дейтеранопия / тританопия по матрицам Машаду и соавторов (2009) |

Дополнительно: диаметр зрачка `pupil_mm` (2–8 мм) и поле зрения кадра `field_of_view_deg` (20–100°).

---

## API

Базовый URL локального сервера: `http://127.0.0.1:8000`. Интерактивная документация — `GET /docs`.

### Эндпоинты

| Метод | Путь | Назначение |
|---|---|---|
| `POST` | `/api/v1/simulate` | multipart/form-data: файл `image` + параметры. По умолчанию возвращает изображение, с `response_format=json` — JSON с base64 и `meta` |
| `POST` | `/api/v1/simulate/base64` | Всё в JSON: `image_base64`, `params`, `output`; ответ всегда JSON |
| `GET` | `/api/v1/presets` | Готовые пресеты (полные наборы параметров), значения по умолчанию, лимиты сервера |
| `GET` | `/api/v1/parameters` | JSON-схема параметров, значения по умолчанию, лимиты |
| `GET` | `/api/v1/health` | Статус, версия движка, лимиты |
| `GET` | `/openapi.json`, `/docs`, `/redoc` | OpenAPI-схема и документация |

### cURL: получить готовое изображение

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/simulate" \
  -F "image=@photo.jpg" \
  -F 'params={"sphere_d": -3.0, "cylinder_d": -1.5, "axis_deg": 180, "pupil_mm": 4.0}' \
  -F "output_format=jpeg" \
  -F "max_dimension=1600" \
  -o result.jpg
```

Метаданные расчёта в этом режиме лежат в заголовке `X-Simulation-Meta` (base64url без padding от UTF-8 JSON).

### cURL: JSON с base64 и метаданными

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/simulate" \
  -F "image=@photo.jpg" \
  -F 'params={"sphere_d": -3.0}' \
  -F "response_format=json" \
  -o result.json
```

### Python

```python
import base64
import json
import requests

BASE = "http://127.0.0.1:8000"

with open("photo.jpg", "rb") as file:
    response = requests.post(
        f"{BASE}/api/v1/simulate",
        files={"image": ("photo.jpg", file, "image/jpeg")},
        data={
            "params": json.dumps({
                "sphere_d": -3.0,
                "cylinder_d": -1.5,
                "axis_deg": 180,
                "pupil_mm": 4.0,
                "cataract": 25,
            }),
            "response_format": "json",
            "output_format": "jpeg",
            "quality": 88,
        },
        timeout=60,
    )

response.raise_for_status()
payload = response.json()

with open("result.jpg", "wb") as out:
    out.write(base64.b64decode(payload["image"]["base64"]))

print(payload["meta"]["optics"]["max_residual_power_d"], "D")
```

### JSON + base64

```python
import base64
import requests

BASE = "http://127.0.0.1:8000"
with open("photo.jpg", "rb") as file:
    image_b64 = base64.b64encode(file.read()).decode("ascii")

response = requests.post(
    f"{BASE}/api/v1/simulate/base64",
    json={
        "image_base64": image_b64,          # можно с префиксом data:image/jpeg;base64,
        "params": {"sphere_d": -3.0, "axis_deg": 0},
        "output": {"format": "jpeg", "quality": 88, "max_dimension": 1600},
    },
    timeout=60,
)
response.raise_for_status()
payload = response.json()
open("result.jpg", "wb").write(base64.b64decode(payload["image"]["base64"]))
print(payload["meta"]["output"], payload["meta"]["processing_ms"], "ms")
```

### Параметры симуляции (`params`)

| Поле | Тип | По умолчанию | Описание |
|---|---|---|---|
| `sphere_d` | number, −15…+12 | `0` | Сфера по рецепту, D: минус — близорукость, плюс — дальнозоркость |
| `cylinder_d` | number, −6…+6 | `0` | Цилиндр, D; отрицательный — стандартная клиническая запись |
| `axis_deg` | number, 0…180 | `0` | Ось цилиндра, ° (TABO: 0/180 — горизонталь, 90 — вертикаль, отсчёт против часовой стрелки) |
| `viewing_distance_m` | number 0.1…20 или `null` / `"inf"` | `null` | Расстояние до сцены; `null` и `"inf"` — вдаль |
| `age_years` | number, 6…100 | `30` | Возраст для расчёта запаса аккомодации |
| `accommodation_amplitude_d` | number 0…16 или `null` | `null` | Ручной запас аккомодации; `null` — по формуле Гофстеттера |
| `pupil_mm` | number, 2…8 | `4.0` | Диаметр зрачка, мм |
| `field_of_view_deg` | number, 20…100 | `45` | Горизонтальное поле зрения, которое представляет фотография, ° |
| `cataract` | number, 0…100 | `0` | Катаракта, % |
| `cataract_type` | `nuclear` \| `cortical` \| `subcapsular` | `nuclear` | Тип помутнения |
| `glaucoma` | number, 0…100 | `0` | Сужение поля зрения (модель поздней глаукомы), % |
| `amd` | number, 0…100 | `0` | ВМД: скотома и метаморфопсия, % |
| `floaters` | number, 0…100 | `0` | Плавающие помутнения, % |
| `color_deficiency` | `none` \| `protan` \| `deutan` \| `tritan` | `none` | Тип нарушения цветовосприятия |
| `color_deficiency_severity` | number, 0…1 | `0.7` | Выраженность; `1.0` — дихромазия |

Неизвестные поля отклоняются (`extra="forbid"`), чтобы опечатка не привела к молчаливо неверному результату.

### Параметры запроса multipart

Кроме файла `image` и JSON-строки `params`, можно передавать одноимённые form-поля (`sphere_d`, `pupil_mm`, …) — они переопределяют значения из `params`. Параметры кодирования:

| Поле | Значения | По умолчанию | Описание |
|---|---|---|---|
| `response_format` | `image` \| `json` | `image` | Файл или JSON с base64 и `meta` |
| `output_format` | `auto` \| `jpeg` \| `png` \| `webp` | `auto` | `auto`: PNG для PNG-входа, иначе JPEG |
| `quality` | 40…100 | `88` | Качество JPEG/WebP |
| `max_dimension` | 256…лимит сервера | `DEFAULT_OUTPUT_DIMENSION` (2048) | Максимальная сторона результата, px; меньшие изображения не увеличиваются |

В JSON-эндпоинте эти поля лежат в объекте `output` (`format`, `quality`, `max_dimension`).

### Ответ JSON-режима

```json
{
  "request_id": "a1b2c3d4e5f6",
  "image": {
    "mime_type": "image/jpeg",
    "base64": "/9j/4AAQSkZJRgABAQ...",
    "width": 1600,
    "height": 1067,
    "bytes": 184320
  },
  "meta": {
    "schema_version": "1.0",
    "engine": "aperture-wave-optics-v1",
    "input": {"source_format": "JPEG", "original_width": 4000, "original_height": 2667, "processed_width": 1600, "processed_height": 1067, "bytes": 2431000},
    "output": {"format": "jpeg", "mime_type": "image/jpeg", "width": 1600, "height": 1067, "bytes": 184320, "quality": 88},
    "params": {"sphere_d": -3.0, "cylinder_d": 0.0, "axis_deg": 0.0, "viewing_distance_m": null},
    "optics": {
      "spherical_equivalent_d": -3.0,
      "required_accommodation_d": -3.0,
      "accommodation_amplitude_d": 9.5,
      "accommodation_used_d": 0.0,
      "residual_axis_meridian_d": 3.0,
      "residual_perp_meridian_d": 3.0,
      "residual_spherical_equivalent_d": 3.0,
      "residual_astigmatism_d": 0.0,
      "max_residual_power_d": 3.0,
      "psf_model": "wave",
      "psf_grid": [180, 180],
      "psf_angle_per_pixel_rad": 0.000115,
      "kernel_size_px": [31, 31],
      "pixel_angle_rad": 0.000561,
      "pupil_mm": 4.0
    },
    "effects": {"applied": ["optics"], "cataract": {"severity": 0.0, "type": "nuclear"}},
    "processing_ms": 214.7,
    "request_id": "a1b2c3d4e5f6",
    "disclaimer": "Упрощённая образовательная симуляция; ..."
  }
}
```

- `residual_*` — остаточная рефракция **после** аккомодации; знак «+» означает, что фокус собирается перед сетчаткой (глаз «сильнее», чем нужно), «−» — позади сетчатки.
- `effects.applied` — какие эффекты реально применялись (`optics`, `cataract`, `floaters`, `glaucoma`, `amd`, `color_deficiency`).
- `psf_model`: `identity` (нет эффектов), `wave` (волновая оптика), `geometric` (аналитический эллипс для очень больших диоптрий, где дифракция пренебрежимо мала).

### Ошибки

Единый конверт для всех ошибок API:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Некорректные параметры симуляции.",
    "details": [{"field": "sphere_d", "message": "Input should be greater than or equal to -15", "type": "greater_than_equal"}]
  }
}
```

| HTTP | `code` | Когда |
|---|---|---|
| 400 | `empty_file`, `invalid_base64`, `invalid_params_json` | Пустой файл, плохой base64, `params` не JSON-объект |
| 401 | `unauthorized` | Включены `API_KEYS`, а заголовок `X-API-Key` отсутствует или неверен |
| 404 / 405 | `not_found` / `method_not_allowed` | Неизвестный маршрут или метод |
| 413 | `file_too_large`, `too_many_pixels`, `request_too_large` | Превышен размер файла, число пикселей или размер тела запроса |
| 415 | `unsupported_image_format`, `unsupported_image` | Не JPEG/PNG/WebP/BMP/TIFF или файл не декодируется (SVG запрещён) |
| 422 | `validation_error` | Параметр вне диапазона, неверный тип, лишнее поле, `max_dimension` выше лимита |
| 429 | `rate_limit_exceeded` | Превышен `RATE_LIMIT_PER_MINUTE`; есть заголовок `Retry-After` |
| 500 | `internal_error` | Внутренняя ошибка; в логе — `request_id` |

---

## Как это считается

### 1. Рефракция, аккомодация и дистанция

Рецепт задаётся сферой `S`, цилиндром `C` и осью `α` (запись с минус-цилиндром: сила вдоль оси равна `S`, перпендикулярно — `S + C`). Для цели на расстоянии `d` (вергенция `L = 1/d`, для `null` — `L = 0`) глаз должен сфокусировать круг наименьшего рассеяния:

```
A_req = S + C/2 + L                      — требуемая аккомодация
A_max = clamp(18.5 − 0.3 × возраст, 0, 16) — запас аккомодации (Гофстеттер)
A_used = clamp(A_req, 0, A_max)
δ = A_req − A_used

E_axis = −δ + C/2                        — остаточная вергенция вдоль оси
E_perp = −δ − C/2                        — перпендикулярно оси
```

Такой выбор фокуса (круг наименьшего рассеяния) — стандартная практика в симуляторах с комбинированным дефокусом и астигматизмом (Vincent, Marin & Legras, 2021). Следствия модели:

- близорукий `−3 D` видит вдаль размыто, а с `1/3 м` — резко;
- дальнозоркий `+3 D` в 30 лет компенсирует дальнозоркость аккомодацией (вдали резко), а в 60 лет — уже нет;
- пресбиоп `60 лет` на `40 см` недополучает `2 D` аккомодации;
- остаточный астигматизм всегда равен цилиндру рецепта: аккомодация сдвигает оба меридиана одинаково.

### 2. Волновая оптика и PSF

Зрачок диаметром 2–8 мм рассматривается как круговая апертура с квадратичной фазой:

```
W(u, v) = ½ · (E_axis · u² + E_perp · v²)
P(u, v) = aperture(u, v) · exp(i · 2π · W / λ)
PSF = |FFT(P)|²
```

- Три эффективные длины волны — **460, 550 и 640 нм** с весами 0.22 / 0.56 / 0.22 — усредняются, чтобы убрать когерентные кольца и получить реалистичный белый свет.
- Сетка FFT выбирается адаптивно: она должна вмещать весь кружок рассеяния («без заворота») и давать достаточно отсчётов зрачка.
- PSF пересэмплируется на угловую сетку фотографии (`field_of_view_deg / ширина`) и сворачивается с изображением в **линейном RGB** (до гамма-кодирования sRGB), с отражением на краях.
- При очень больших остаточных диоптриях (сетка FFT > 1800) волновая модель уступает место аналитическому геометрическому PSF — равномерно заполненному эллипсу с полуосями `|E_axis|·a` и `|E_perp|·a`, повёрнутому по оси. Проверка показала совпадение вторых моментов с волновой PSF в пределах ~0,1 % при ускорении extremal-случаев в 5–10 раз.

Ориентация: ось 0° — горизонтальная; при чистом цилиндре `C = −2 D, ось 180°` размытие вытянуто **вертикально** (сильнее размываются горизонтальные линии), при оси 90° — горизонтально.

### 3. Нерефракционные эффекты (после оптики, в линейном свете)

1. **Катаракта** — поглощение с желтизной (ядерная), размытие, аддитивное рассеяние, «вуаль», потеря контраста, блики и кольцевые ореолы вокруг ярких источников; у субкапсулярной — усиление бликов в центре.
2. **Мушки** — детерминированный набор полупрозрачных изогнутых нитей, колец и точек; тень тем сильнее, чем светлее фон.
3. **Глаукома** — неровная граница поля с выемкой; периферия заменяется тёмным размытым «призраком» (не чистым чёрным — так ближе к описаниям пациентов); в центре сохраняется островок.
4. **ВМД** — волновое смещение пикселей вокруг центра (метаморфопсия), размытие, десатурация и затемнение в центральной скотоме; скотома имеет неровный край и мягкий переход.
5. **Цветовосприятие** — матрицы Машаду, Оливейры и Фернандеша (2009) для линейного RGB: табличные значения для выраженности 0.5 и 1.0, кусочно-линейная интерполяция между 0, 0.5 и 1.0.
6. Перевод в sRGB (LUT 16 бит → 8 бит) и кодирование JPEG/PNG/WebP.

Порядок применения: оптика → катаракта → мушки → глаукома → ВМД → цветовосприятие → sRGB.

---

## Важные моменты и ограничения

### Научные допущения

- **Фотография — не глаз.** Кадр плоский: нет глубины и разных планов (человек с миопией видит дальний план размытым, а ближний — резким), нет бинокулярности, движений глаз, саккад, слепого пятна и нейроадаптации. Мозг сильно достраивает изображение, особенно при катаракте и скотомах.
- **Модель низкого порядка.** Учитываются дефокус, астигматизм (квадратичная фаза) и дифракция. Не учитываются аберрации высоких порядков, хроматическая аберрация глаза, вершинное расстояние очков (12–14 мм), наклон/децентрирование, размер фоторецепторов, нейронная фильтрация (контрастная чувствительность).
- **Аккомодация упрощена:** используется средняя норма Гофстеттера; у реальных людей разброс велик, есть лаг аккомодации и тонус. При астигматизме глаз может фокусироваться не точно на круге наименьшего рассеяния, а ближе к одной из фокальных линий — это влияет на субъективную резкость.
- **Пресбиопия и гиперметропия зависят от возраста** — поэтому пресет дальнозоркости использует возраст 60 лет: иначе молодой гиперметроп вообще не увидел бы размытия вдали.
- **«Другие нарушения» — художественные модели**, а не клинические симуляторы. Глаукома в реальности чаще начинается бессимптомно и не выглядит как ровный «туннель»; ВМД бывает сухой и влажной с разными проявлениями; диабетическая ретинопатия, пигментный ретинит, гемианопсии и диплопия не включены. Цветовые матрицы показывают сдвиг ощущений, но не адаптацию и не индивидуальные особенности.
- **Не диагноз.** Для диагностики и коррекции — к офтальмологу/оптометристу.

### Инженерные и продуктовые

- **Лимиты до парсинга.** `RequestSizeLimitMiddleware` отклоняет запрос с завышенным `Content-Length` до разбора multipart; потоковая проверка в `read_upload_limited` и `decode_base64_image` ловит chunked-запросы без длины. Для публичного сервера обязательно ограничьте тело запроса в reverse proxy (`client_max_body_size`), иначе большие chunked-тела всё равно будут приниматься веб-сервером.
- **Файлы не хранятся как данные приложения**, но `UploadFile` в Starlette использует `SpooledTemporaryFile`: тела больше ~1 МБ могут временно попадать в системный temp до конца запроса и удаляются после него. Постоянного хранения и БД нет.
- **CPU-нагрузка.** Расчёт синхронный и выполняется в threadpool (`run_in_threadpool`), чтобы не блокировать event loop. На тестовой машине типичный предпросмотр 1400 px занимает ~0,15–0,6 с; комбинация всех эффектов на 2048 px — несколько секунд. Для публичного сервера запускайте несколько воркеров (`uvicorn --workers N`, `gunicorn -k uvicorn.workers.UvicornWorker`) и ставьте лимиты/таймауты на прокси.
- **Rate limiting** встроенный — in-memory скользящее окно на процесс. При нескольких воркерах счётчики независимы; для жёстких квот используйте nginx/Redis/API Gateway.
- **API_KEYS** — простой статический ключ в заголовке `X-API-Key`; подходит для партнёрских интеграций, но не заменяет OAuth/биллинг. Сравнение ключей — `secrets.compare_digest`.
- **CORS** по умолчанию `*`. Для продакшена сузьте `CORS_ORIGINS` до своих доменов.
- **Валидация изображений.** Разрешены JPEG, PNG, WebP, BMP, TIFF (первый кадр), SVG и анимации не принимаются; EXIF-ориентация применяется; прозрачность накладывается на белый; decompression bomb и лимит пикселей отсекаются. Формат определяется по содержимому, а не по расширению/Content-Type.
- **Безопасность зависимостей и заголовков.** Приложение не делает исходящих сетевых запросов и не исполняет пользовательский контент. Для интернета добавьте HTTPS, HSTS, CSP на уровне прокси; не публикуйте `/docs` без необходимости или закройте авторизацией на прокси.
- **Демо-сцены и шрифты.** Три SVG-сцены в `static/samples/` нарисованы специально для проекта. Шрифты Golos Text и Literata подключены локально из Fontsource (SIL Open Font License), внешние CDN не используются.

---

## Настройки окружения

Скопируйте `.env.example` в `.env` (читается при старте):

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `MAX_UPLOAD_MB` | `15` | Максимальный размер файла для API, МБ |
| `MAX_INPUT_PIXELS` | `60000000` | Максимум пикселей исходника |
| `MAX_OUTPUT_DIMENSION` | `2560` | Жёсткий максимум стороны результата (256…4096) |
| `DEFAULT_OUTPUT_DIMENSION` | `2048` | Сторона результата по умолчанию |
| `API_KEYS` | пусто | Ключи через запятую; пусто — без авторизации |
| `RATE_LIMIT_PER_MINUTE` | `0` | Лимит запросов на IP в минуту к эндпоинтам симуляции; `0` — выкл. |
| `CORS_ORIGINS` | `*` | Источники через запятую или `*` |

---

## Структура проекта

```
Website/
├─ app/
│  ├─ main.py        # FastAPI: маршруты, валидация, лимиты, ошибки, статика
│  ├─ config.py      # настройки из окружения
│  ├─ models.py      # Pydantic-модели параметров и JSON-запросов
│  ├─ optics.py      # аккомодация, волновая PSF, геометрический fallback, ядро свёртки
│  ├─ pipeline.py    # катаракта, мушки, глаукома, ВМД, цветовосприятие, sRGB
│  ├─ presets.py     # пресеты
│  └─ errors.py      # ApiError
├─ static/
│  ├─ index.html, styles.css, app.js
│  ├─ favicon.svg
│  ├─ fonts/         # Golos Text, Literata (woff2, SIL OFL)
│  └─ samples/       # три демо-сцены SVG
├─ tests/            # pytest: оптика, конвейер, API
├─ run.ps1, run.sh, requirements.txt, requirements-dev.txt, .env.example
└─ README.md
```

---

## Источники

- Machado G. M., Oliveira M. M., Fernandes L. A. F. *A Physiologically-based Model for Simulation of Color Vision Deficiency.* IEEE TVCG 15(6), 2009. <https://www.inf.ufrgs.br/~oliveira/pubs_files/CVD_Simulation/CVD_Simulation.html>
- Vincent L., Marin G., Legras R. *Subjective Evaluation of Defocus and Astigmatism Combinations Using Image Simulation in Presbyopes.* Optom. Vis. Sci. 98(1), 2021. <https://pubmed.ncbi.nlm.nih.gov/33394934/>
- *Simulating Accommodation and Low-Order Aberrations of the Human Eye using Wave Optics and Light-Gathering Trees.* UFRGS. <https://lume.ufrgs.br/handle/10183/253917>
- Krueger M. L., Oliveira Neto M. M., Kronbauer A. *Personalized visual simulation and objective validation of low-order aberrations of the human eye.* SIBGRAPI 2016.
- Hofstetter H. W. (1950) — обзор формул амплитуды аккомодации: <https://www.ncbi.nlm.nih.gov/books/NBK587363/>
- Обсуждение симуляции катаракты и дефектов поля зрения (LOCS III-модель, Crabb et al., Marmor & Marmor) — см. публикации в открытом доступе по запросу «cataract vision simulation contrast glare» и «Simulating vision with and without macular disease».
