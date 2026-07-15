# Green Vial на macOS

Команды подходят для стандартного Terminal с Zsh или Bash.

## Требования

- Git;
- Python 3.13 или новее для локального запуска;
- Docker Desktop для контейнерного запуска;
- доступ к удалённой PostgreSQL для обычного режима и внешним API
  ботов.

Проверьте установленные инструменты:

```bash
git --version
python3 --version
docker --version
docker compose version
```

Docker Desktop должен быть запущен до выполнения команд Compose.

## Подготовка

В корне репозитория создайте локальный `.env`:

```bash
cp .env.example .env
${EDITOR:-nano} .env
```

Заполните реквизиты PostgreSQL и токены. Для пустой базы задайте
`DISCORD_OWNER_ID`. Назначение всех переменных описано в
[основном README](../README.md#настройка-окружения).

## Запуск через Docker Compose

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f
```

Логи отдельного сервиса:

```bash
docker compose logs -f discord
docker compose logs -f telegram
```

Остановка без удаления данных:

```bash
docker compose down
```

После обновления репозитория пересоберите образы:

```bash
git pull --ff-only
docker compose up --build -d
```

### Дополнительная локальная PostgreSQL

Если для разработки нет доступа к удалённой БД, запустите локальный контейнер:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.local.yml \
  up --build -d
```

Для остановки укажите те же файлы:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.local.yml \
  down
```

Обычный `docker compose up` по-прежнему использует удалённую PostgreSQL. Базы
данных двух режимов не синхронизируются. Диагностика ошибок доступа описана в
[основном README](../README.md#диагностика-postgresql).

## Локальный запуск через Python

Создайте виртуальное окружение:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r discord/requirements.txt -r telegram/requirements.txt
```

Запустите Discord-бота:

```bash
python discord/main.py
```

В другом окне Terminal активируйте окружение и запустите Telegram-бота:

```bash
source .venv/bin/activate
python telegram/main.py
```

Остановка выполняется сочетанием `Control+C` в каждом окне.

## Проверки

```bash
python -m compileall -q discord telegram tests
python -m unittest discover -s tests -v
ruff check discord telegram tests
ruff format --check discord telegram tests
git diff --check
```

Если Ruff не установлен:

```bash
python -m pip install ruff
```

## Данные и логи

- локальные логи создаются в `logs/`;
- Telegram session и теги создаются в `data/`;
- Docker Desktop хранит состояние в volumes `discord_logs`, `telegram_logs` и
  `telegram_data`.
