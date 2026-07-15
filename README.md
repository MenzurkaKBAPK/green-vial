# Green Vial

Green Vial объединяет двух ботов:

- Discord-бота с административными командами, приватными голосовыми комнатами,
  статистикой, отложенными личными сообщениями и интеграцией с Yandex GPT;
- Telegram-бота с командами `/all`, `/tag`, `/untag`, `/ping` и `/tags`.

Discord-бот по умолчанию подключается к удалённой PostgreSQL. Локальный
контейнер PostgreSQL доступен как отдельный режим для автономной
разработки и не запускается обычной командой Compose. При первом запуске в
пустой базе автоматически создаются таблицы, индексы и ограничения.

## Установка и запуск

Выберите инструкцию для своей операционной системы:

| Операционная система | Инструкция |
| --- | --- |
| Windows 10/11 | [Установка и запуск на Windows](docs/windows.md) |
| Linux | [Установка и запуск на Linux](docs/linux.md) |
| macOS | [Установка и запуск на macOS](docs/macos.md) |

Для постоянного запуска рекомендуется Docker Compose. Локальный запуск через
Python удобен для разработки и отладки.

## Настройка окружения

Перед запуском скопируйте `.env.example` в `.env` командой из инструкции для
своей ОС и замените демонстрационные значения.

### PostgreSQL

| Переменная | Назначение | Значение в шаблоне |
| --- | --- | --- |
| `DB_NAME` | имя удалённой БД | `menzurka_users_d` |
| `DB_HOST` | адрес PostgreSQL | `pg4.sweb.ru` |
| `DB_PORT` | внешний TCP-порт | `5433` |
| `DB_USER` | пользователь БД | `usr` |
| `DB_PASSWORD` | пароль БД | `'passwd'` |
| `DB_SSLMODE` | режим TLS для psycopg | `require` |
| `DB_ECHO` | вывод SQL-запросов в лог | `false` |

Значения в `.env.example` намеренно нерабочие. Соединения по умолчанию требуют
TLS. На стороне PostgreSQL должны быть разрешены подключения с IP-адреса машины,
где запущены боты.

Вместо отдельных `DB_*` можно задать готовый `DATABASE_URL` — он имеет приоритет.
Стандартный URL собирается для драйвера `postgresql+psycopg`; логин, пароль и имя
БД URL-кодируются.

При первом подключении `SQLAlchemy.metadata.create_all()` создаёт схему в пустой
БД. Для изменения уже заполненной production-схемы потребуются миграции Alembic:
`create_all()` не изменяет существующие таблицы.

Переменные `LOCAL_DB_NAME`, `LOCAL_DB_USER` и `LOCAL_DB_PASSWORD`
используются только дополнительным `docker-compose.local.yml`. Обычный
запуск их игнорирует.

### Discord и Yandex GPT

- `DISCORD_TOKEN` — токен Discord-бота;
- `DISCORD_OWNER_ID` — Discord ID первого владельца с уровнем `Menzurka` (`0`);
- `DISCORD_GUILD_ID` — сервер для регистрации application-команд;
- `EMISSION_CHANNEL_ID` — канал уведомлений STALCRAFT;
- `YANDEX_CLOUD_CATALOG`, `YANDEX_API_KEY`, `YANDEX_GPT_MODEL` — параметры
  Yandex GPT;
- `DS_DEBUG` — подробное логирование Discord-бота.

Для полностью пустой БД обязательно задайте `DISCORD_OWNER_ID`. Инициализация
идемпотентна: повторный запуск не создаёт дубликаты владельца.

В Discord Developer Portal включите для бота привилегированные intents
`Server Members Intent` и `Message Content Intent`. Presence Intent боту не
требуется.

### Telegram

- `API_HASH`, `API_ID`, `API_TOKEN` — параметры Telegram API и bot token;
- `TG_DEBUG` — подробное логирование Telegram-бота;
- `TAGS_FILE` — JSON-файл тегов, по умолчанию `data/tags.json`.

Булевы значения принимают формы `true/false`, `1/0`, `yes/no`, `on/off`.

## Docker Compose

Compose запускает сервисы `discord` и `telegram`, передавая им корневой `.env` во
время запуска. Обычная команда `docker compose up` использует удалённую
PostgreSQL из `DB_*`. Секреты не копируются в образы. Логи и данные Telegram
сохраняются в именованных Docker volumes.

Открывать входящие порты не требуется: оба бота сами устанавливают исходящие
соединения с внешними API и PostgreSQL.

### Локальная PostgreSQL

Для автономной разработки запустите Compose с дополнительным файлом:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml up --build -d
```

Этот режим запускает PostgreSQL во внутренней сети Compose, ждёт её
готовности и использует значения `LOCAL_DB_*` для подключения Discord-бота.
Настройки удалённой БД в `.env` менять не нужно. Локальная и удалённая базы не
синхронизируются.

Останавливайте локальный режим с теми же файлами:

```bash
docker compose -f docker-compose.yml -f docker-compose.local.yml down
```

Том `postgres_data` сохраняется после `down`. Параметр `down -v`
необратимо удаляет локальную базу.

## Диагностика PostgreSQL

Ошибка `no pg_hba.conf entry for host` означает, что удалённый PostgreSQL
отклонил публичный исходящий IP-адрес Docker-хоста. Разрешите этот IP-адрес
для нужных пользователя и базы в панели провайдера или в `pg_hba.conf`. Изменение
`DB_SSLMODE` не заменяет разрешение доступа.

Если доступ к удалённой БД нельзя изменить, локальный режим позволяет проверить
бота с отдельной пустой базой, но не заменяет доступ к production-данным.

## Структура проекта

```text
discord/            Discord-команды, события, ORM-модели и точка запуска
telegram/           Telegram-команды, JSON-хранилище тегов и точка запуска
docs/               инструкции для Windows, Linux и macOS
tests/              проверки конфигурации, БД, расписания и docstring
.env.example        шаблон переменных без рабочих секретов
docker-compose.yml  запуск ботов с подключением к удалённой PostgreSQL
docker-compose.local.yml  дополнительная локальная PostgreSQL
pyproject.toml       настройки Ruff
```

## Безопасность

`.env`, вложенные `.env`, локальные базы, Telegram sessions, логи, кэши и runtime
data исключены из Git и Docker build context. Не добавляйте рабочие токены в
`.env.example` и исходный код. При случайной публикации секрета сначала отзовите
или замените его, затем очищайте историю Git.
