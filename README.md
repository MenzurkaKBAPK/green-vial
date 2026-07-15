# Green Vial

Green Vial объединяет двух ботов:

- Discord-бота с административными командами, приватными голосовыми комнатами,
  статистикой, отложенными личными сообщениями и интеграцией с Yandex GPT;
- Telegram-бота с командами `/all`, `/tag`, `/untag`, `/ping` и `/tags`.

Discord-бот использует удалённую PostgreSQL. Локальный контейнер PostgreSQL и
SQLite больше не требуются. При первом запуске в пустой базе автоматически
создаются все таблицы, индексы и ограничения.

## Быстрый запуск через Docker Compose

Требуются Docker с Compose и доступ к удалённому серверу PostgreSQL.

1. Создайте локальный файл окружения из шаблона:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Замените демонстрационные значения в `.env`. В частности, укажите реальные
   Discord/Telegram-токены и реквизиты PostgreSQL.

3. Для полностью пустой БД задайте `DISCORD_OWNER_ID`. При старте этот Discord
   пользователь будет идемпотентно создан с уровнем полномочий `Menzurka` (`0`),
   после чего сможет выдавать остальные уровни.

4. Соберите и запустите сервисы:

   ```powershell
   docker compose up --build -d
   docker compose logs -f
   ```

Compose запускает только приложения `discord` и `telegram`. Оба получают
переменные через корневой `.env`; секреты не копируются в Docker-образы. Логи и
данные Telegram хранятся в именованных томах.

## Настройка PostgreSQL

Обязательные переменные:

| Переменная | Назначение | Значение в шаблоне |
| --- | --- | --- |
| `DB_NAME` | имя удалённой БД | `menzurka_users_d` |
| `DB_HOST` | адрес PostgreSQL | `pg4.sweb.ru` |
| `DB_PORT` | внешний TCP-порт | `5433` |
| `DB_USER` | пользователь БД | `usr` |
| `DB_PASSWORD` | пароль БД | `'passwd'` |
| `DB_SSLMODE` | режим TLS для psycopg | `prefer` |

Значения в `.env.example` намеренно нерабочие. Для провайдера, требующего TLS,
задайте `DB_SSLMODE=require`. На стороне PostgreSQL должны быть разрешены
подключения с IP-адреса хоста, где работает бот.

Вместо отдельных `DB_*` можно передать готовый `DATABASE_URL`. Он имеет приоритет.
Стандартный URL собирается для драйвера `postgresql+psycopg`; логин, пароль и имя
БД экранируются безопасно. `DB_ECHO=true` включает диагностический SQL-лог.

`SQLAlchemy.metadata.create_all()` подходит для первого развёртывания пустой БД.
Для последующих изменений уже заполненной production-базы следует добавить
Alembic: `create_all()` не выполняет миграции существующих таблиц.

## Остальные переменные окружения

Полный список и безопасные заглушки находятся в `.env.example`.

- Discord: `DISCORD_TOKEN`, `APPLICATION_ID`, `DISCORD_OWNER_ID`,
  `DISCORD_GUILD_ID`, `EMISSION_CHANNEL_ID`, `DS_DEBUG`.
- Yandex GPT: `YANDEX_CLOUD_CATALOG`, `YANDEX_API_KEY`, `YANDEX_GPT_MODEL`.
- Telegram: `API_HASH`, `API_ID`, `API_TOKEN`, `TG_DEBUG`, `TAGS_FILE`.

Булевы значения принимают формы `true/false`, `1/0`, `yes/no`, `on/off`.
Произвольный Python-код из переменных окружения не выполняется.

## Локальный запуск

Проект рассчитан на Python 3.13+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r discord\requirements.txt -r telegram\requirements.txt
python discord\main.py
```

Telegram-бот запускается отдельно:

```powershell
python telegram\main.py
```

Импорт модулей не подключается к Discord или Telegram. Сетевое соединение
создаётся только из `main()`.

## Проверки

```powershell
python -m compileall -q discord telegram tests
python -m unittest discover -s tests -v
ruff check discord telegram tests
ruff format --check discord telegram tests
git diff --check
```

Тесты проверяют конфигурацию PostgreSQL, экранирование реквизитов, безопасный
разбор булевых значений, создание схемы с нуля, связи отложенных сообщений,
откат транзакций, начального владельца и наличие Google-style docstring у каждой
функции, метода и класса.

## Структура

```text
discord/            Discord-команды, события, ORM-модели и точка запуска
telegram/           Telegram-команды, JSON-хранилище тегов и точка запуска
tests/              автоматические проверки конфигурации, БД и docstring
.env.example        шаблон переменных без рабочих секретов
docker-compose.yml  запуск двух ботов с подключением к удалённой PostgreSQL
AUDIT.md            подробный журнал аудита и исправлений
```

## Безопасность

`.env`, вложенные `.env`, локальные базы, сессии Telegram, логи, кэши и runtime
data исключены из Git и Docker build context. Ранее эти файлы присутствовали в
истории репозитория, поэтому все когда-либо записанные туда реальные токены и
пароли следует отозвать или заменить. Удаление файла из текущего индекса не
удаляет секрет из старых коммитов.

Подробный перечень найденных ошибок, исправлений и ограничений приведён в
[AUDIT.md](AUDIT.md).
