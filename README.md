# Fleet Control Hub

Веб-система керування автопарком на `Python + Flask`, яка включає:

- REST API для транспорту, водіїв, маршрутів, телеметрії, ТО та зарядних станцій
- PostgreSQL + PostGIS для зберігання реляційних і геопросторових даних
- WebSocket через `Flask-SocketIO` для оновлення координат у режимі реального часу
- симулятор руху транспорту без реальних GPS-пристроїв
- веб-інтерфейс із картою, панеллю моніторингу та формами для створення основних сутностей
- JWT-аутентифікацію з ролями `admin` та `dispatcher`

## Структура

- `fleet_app/app_factory.py` - фабрика Flask-застосунку
- `fleet_app/models.py` - моделі БД з підтримкою PostGIS
- `fleet_app/api/` - REST API
- `fleet_app/services/` - симуляція, seed-дані, логіка телеметрії
- `fleet_app/realtime.py` - Socket.IO події
- `templates/index.html` - клієнтський інтерфейс
- `static/js/app.js` - робота з API, мапою та WebSocket

## Швидкий запуск

1. Запустіть PostgreSQL/PostGIS:

```bash
docker compose up -d
```

2. Створіть віртуальне середовище та встановіть залежності:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

3. Скопіюйте `.env.example` у `.env` та за потреби змініть параметри.

4. Ініціалізуйте БД:

```bash
flask --app run.py init-db
```

5. Запустіть застосунок:

```bash
python run.py
```

## Тестові облікові записи

- `admin / admin123`
- `dispatcher / dispatcher123`

## Основні API-ендпоінти

- `POST /api/auth/register`
- `POST /api/auth/login`
- `GET|POST|PUT|DELETE /api/vehicles`
- `GET|POST|PUT|DELETE /api/drivers`
- `GET|POST|PUT|DELETE /api/routes`
- `GET|POST|PUT|DELETE /api/maintenance`
- `GET|POST|PUT|DELETE /api/charging-stations`
- `POST /api/telemetry`
- `GET /api/telemetry/live`
- `GET /api/telemetry/history/<vehicle_id>`
- `GET /api/reports/overview`
- `GET /api/reports/driver-alerts`
- `GET /api/reports/maintenance`

## Що реалізовано

- Моніторинг транспорту в реальному часі
- Планування маршрутів між початковою та кінцевою точкою
- Контроль перевищення швидкості на основі телеметрії
- Нагадування щодо технічного обслуговування
- Базова аналітика автопарку
- Підтримка геометрій `POINT` і `LINESTRING` через PostGIS

## Примітки

- Карта використовує `MapLibre GL JS` через CDN і стандартний demo-style.
- Симулятор запускається автоматично та генерує телеметрію кожні `SIMULATION_INTERVAL_SECONDS`.
- Для операцій запису через UI або API потрібен JWT-токен, який можна отримати через форму входу або `/api/auth/login`.
