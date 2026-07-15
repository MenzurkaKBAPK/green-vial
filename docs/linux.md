# Green Vial на Linux

Команды подходят для Bash и других POSIX-совместимых shell.

## Требования

- Git;
- Python 3.13 или новее и модуль `venv` для локального запуска;
- Docker Engine с Compose plugin для контейнерного запуска;
- доступ к удалённой PostgreSQL для обычного режима и внешним API
  ботов.

Проверьте установленные инструменты:

```bash
git --version
python3 --version
docker --version
docker compose version
```

Если текущий пользователь не добавлен в группу Docker, запускайте Docker-команды
через `sudo` либо настройте доступ к Docker daemon согласно политике системы.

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

Для просмотра логов отдельного сервиса:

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

В другом терминале активируйте то же окружение и запустите Telegram-бота:

```bash
source .venv/bin/activate
python telegram/main.py
```

Остановка выполняется сочетанием `Ctrl+C` в каждом терминале.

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
- Docker хранит состояние в volumes `discord_logs`, `telegram_logs` и
  `telegram_data`.

Для постоянного локального запуска без Docker используйте системный supervisor,
например systemd, и запускайте Discord- и Telegram-процессы как отдельные units.
Не помещайте секреты непосредственно в unit-файлы: передавайте их через закрытый
EnvironmentFile.
