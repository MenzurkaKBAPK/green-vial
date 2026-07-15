# Green Vial на Windows

Инструкция рассчитана на Windows 10/11 и PowerShell.

## Требования

- Git;
- Python 3.13 или новее для локального запуска;
- Docker Desktop с Docker Compose для контейнерного запуска;
- доступ к удалённой PostgreSQL для обычного режима и внешним API
  ботов.

Проверьте установленные инструменты:

```powershell
git --version
python --version
docker --version
docker compose version
```

## Подготовка

Откройте PowerShell в корне репозитория и создайте локальный `.env`:

```powershell
Copy-Item .env.example .env
notepad .env
```

Заполните реквизиты PostgreSQL и токены. Для пустой базы задайте
`DISCORD_OWNER_ID`. Назначение всех переменных описано в
[основном README](../README.md#настройка-окружения).

## Запуск через Docker Compose

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f
```

Для просмотра логов только одного бота:

```powershell
docker compose logs -f discord
docker compose logs -f telegram
```

Остановка и удаление контейнеров без удаления данных:

```powershell
docker compose down
```

Для обновления после `git pull` повторите `docker compose up --build -d`.

### Дополнительная локальная PostgreSQL

Если для разработки нет доступа к удалённой БД, запустите локальный контейнер:

```powershell
docker compose -f docker-compose.yml -f docker-compose.local.yml up --build -d
```

Для остановки укажите те же файлы:

```powershell
docker compose -f docker-compose.yml -f docker-compose.local.yml down
```

Обычный `docker compose up` по-прежнему использует удалённую PostgreSQL. Базы
данных двух режимов не синхронизируются. Диагностика ошибок доступа описана в
[основном README](../README.md#диагностика-postgresql).

## Локальный запуск через Python

Создайте виртуальное окружение и установите зависимости:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r discord\requirements.txt -r telegram\requirements.txt
```

Если PowerShell запрещает активацию скрипта, временно разрешите её только для
текущего процесса:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Запустите Discord-бота:

```powershell
python discord\main.py
```

В отдельном окне PowerShell с активированным окружением запустите Telegram-бота:

```powershell
python telegram\main.py
```

Остановка выполняется сочетанием `Ctrl+C` в каждом окне.

## Проверки

```powershell
python -m compileall -q discord telegram tests
python -m unittest discover -s tests -v
ruff check discord telegram tests
ruff format --check discord telegram tests
git diff --check
```

Если команда `ruff` отсутствует:

```powershell
python -m pip install ruff
```

## Данные и логи

- локальные логи создаются в `logs/`;
- Telegram session и теги создаются в `data/`;
- при Docker-запуске данные находятся в именованных volumes
  `discord_logs`, `telegram_logs` и `telegram_data`.
