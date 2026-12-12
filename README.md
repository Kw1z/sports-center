# BluePulse

Спортивный центр: React + TypeScript, FastAPI + SQLAlchemy, PostgreSQL 17 в Docker. Команды ниже предназначены для Windows PowerShell из корня проекта.

## Требования

Python 3.14, Node.js 24 или новее (проверено на 26), npm, Git и Docker Desktop. Сайт: http://127.0.0.1:5173, Swagger: http://127.0.0.1:8000/docs.

## Первый запуск

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

Заполните локальные файлы. В корневом `.env` находятся `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` владельца PostgreSQL. В `backend/.env` задайте `DB_HOST=127.0.0.1`, `DB_PORT=5432`, `DB_NAME=sports_center`, `DB_USER=bluepulse_app` и **отдельный** `DB_PASSWORD`, отличающийся от `POSTGRES_PASSWORD`. `JWT_SECRET_KEY` — случайная строка минимум 64 символа. `DEMO_CLIENT_PASSWORD`, `DEMO_ADMIN_PASSWORD`, `DEMO_STAFF_PASSWORD` задаются локально, минимум 12 символов. Не добавляйте `.env` в Git.

Новая БД:

```powershell
docker compose up -d db
py -3.14 -m venv backend/.venv
& backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
& backend/.venv/Scripts/python.exe backend/provision_db.py
'YES' | & backend/.venv/Scripts/python.exe backend/seed_demo_all.py
npm --prefix frontend ci
```

Перед seed проверьте показанный адрес БД; при сомнениях запустите `seed_demo_all.py` без передачи `YES` и подтвердите адрес вручную. Seed добавляет недостающие демонстрационные записи.

Если порт 5432 занят чужой БД, не останавливайте её: задайте свободный `POSTGRES_HOST_PORT` в корневом `.env` и такой же `DB_PORT` в `backend/.env`. Используйте свой compose-проект. Уже созданный volume не переименовывайте и не удаляйте.

## Обновление существующей установки

1. Остановите только backend BluePulse. Сохраните резервную копию БД. Не выполняйте `down -v` и не импортируйте `schema.sql` поверх существующих таблиц.
2. Используйте тот же compose-проект/volume, что раньше. Измените в `backend/.env` рабочую роль на `DB_USER=bluepulse_app` и задайте отдельный `DB_PASSWORD`. Пароль владельца в корневом `.env` сохраняется.
3. Установите зависимости и примените обновление:

```powershell
git fetch origin
git switch fix/full-audit
git pull --ff-only origin fix/full-audit
& backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
& backend/.venv/Scripts/python.exe backend/provision_db.py
npm --prefix frontend ci
```

`provision_db.py` использует владельца из корневого `.env` для миграций, затем создаёт/настраивает ограниченную роль. Для нестандартного владельца используйте локальные `DB_MIGRATION_USER` и `DB_MIGRATION_PASSWORD`. Скрипт обновляет пароль уже существующей рабочей роли до настроенного `DB_PASSWORD`; backend нужно перезапустить после завершения. Имена ролей владельца и приложения должны отличаться.

Применяются миграции 001–003, их контрольные суммы записываются в `schema_migrations`. Проверен upgrade исходной заполненной схемы без изменения данных. При несовместимых старых данных миграция откатится; это требует отдельного анализа, не удаления данных. Старые JWT после обновления требуют повторного входа.

На компьютере, где исходная БД уже существует как `sports_center_db_starter-db-1`, используйте `docker start sports_center_db_starter-db-1` вместо создания нового контейнера на 5432. Это сохраняет существующий volume.

## Запуск приложения

В одном терминале:

```powershell
Set-Location C:/Projects/sport-center/backend
& .venv/Scripts/python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Во втором:

```powershell
Set-Location C:/Projects/sport-center/frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Backend проверяет, что роль не является superuser/CREATEDB/CREATEROLE и схема обновлена. Рабочие API не используют владельца БД.

## Проверки

```powershell
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run lint
npm --prefix frontend audit
& backend/.venv/Scripts/python.exe -m pip check
```

Для интеграционных и браузерных тестов сначала запустите **отдельные** БД/backend/frontend. Пример для тестового backend на 18000 и frontend на 15173:

```powershell
$env:BLUEPULSE_ISOLATED_TESTS='1'
$env:BLUEPULSE_TEST_BASE='http://127.0.0.1:18000'
& backend/.venv/Scripts/python.exe -m unittest discover -s backend/tests -v
$env:BLUEPULSE_E2E_URL='http://127.0.0.1:15173'
Push-Location frontend
npx playwright install chromium
npm run test:e2e
Pop-Location
```

Эти интеграционные тесты создают записи и предназначены только для выделенного окружения. `BLUEPULSE_E2E_URL` не должен указывать на пользовательскую установку. Пароль демонстрационного администратора берётся из локального `.env` или переменной окружения и не выводится.

## Ограничения и документы

Бизнес-правила, согласованные состояния, SQL-протокол и миграции 006–008: [docs/BUSINESS_LOGIC.md](docs/BUSINESS_LOGIC.md). Результаты комплексного исправления и безопасные PowerShell-команды обновления существующей БД: [BLUEPULSE_BUSINESS_LOGIC_FIX_REPORT.md](BLUEPULSE_BUSINESS_LOGIC_FIX_REPORT.md). Перед запуском этой версии нужны миграции через provision_db.py; старые .env, данные и файлы сохраняются. Не переимпортируйте schema.sql.

Демонстрационный seed содержит расписание до **31 декабря 2026 года**; новые занятия на 2027 год и далее создаёт администратор. Временная зона клубных KPI — `CLUB_TIMEZONE`, по умолчанию `Europe/Moscow`. Лимиты входа хранятся в PostgreSQL, значения по умолчанию описаны в backend/README.md.

Отчёт об исправлениях: [BLUEPULSE_FIX_REPORT.md](BLUEPULSE_FIX_REPORT.md). Исходный локальный аудит и временные доказательства не являются частью приложения. Реальные секреты, загруженные фото, `node_modules`, `.venv` и локальные test-results не коммитятся.
