# BluePulse — исправление бизнес-логики

Дата: **12 декабря 2026 года**, Europe/Moscow. Ветка **fix/business-logic**, основа актуальной на старте main **03705975adaa4efd27cfe02891f99bff0f7402b5**.

**Итог: BL-001–BL-021 исправлены по утверждённой политике; RISK-001–003 исследованы и покрыты проверками; DEC-001–005 реализованы.** Новых подтверждённых блокеров в выполненном наборе нет. Ограничения внедрения исторических данных и производительности приведены ниже.

Рабочая БД, рабочие .env, пользовательские изображения и Docker volumes не изменялись. Данные не удалялись. Миграции 001–005 и уже применённые новые миграции не переписывались. Локальные аудиты сохраняются вне коммитов. Merge и force push не выполняются.

## Что изменено

Единая доменная логика посещаемости/завершения для администратора и тренера; корректировки с причиной и неизменяемым журналом. Администратор обслуживает также занятия без тренера и недоступных сотрудников. Добавлены полноценные draft-операции, замена ресурсов без потери записей, безопасный перенос после отмены всех броней, мягкое отключение специализаций.

Блокировка клиента атомарно отзывает JWT и отменяет только будущие reserved. Блокировка тренера приостанавливает новые продажи, сохраняя клиентов и административный учёт. Повторная активация не возвращает отозванные токены.

Время ввода/отображения, периоды и KPI используют CLUB_TIMEZONE. Клиент выбирает любую будущую дату с узким запросом выбранной недели. Текущий режим календарей переживает полночь/смену недели, явный будущий период не сбрасывается. Draft/история/недоступные ресурсы не увеличивают продаваемую ёмкость.

## Таблица BL-001–BL-021

Обозначения: **B** — `backend/tests/test_business_logic.py`; **S** — `backend/tests/test_staff_portal.py`; **E** — `frontend/e2e/business.spec.ts`. Префиксы `test_...` обозначают реальные методы этих файлов, не количество отдельных assertions.

| ID | Проблема и итоговое решение | Основные файлы | Повторная проверка | Статус |
|---|---|---|---|---|
| BL-001 | Deactivate услуги запрещён при open с ends_at>now; draft не мешает, но не публикуется при неактивной услуге; конфликт содержит ID | 006, admin_services, business | B: test_bl001_013_014_016_*, test_risk003_resource_*; E: отказ отключения используемой услуги в staff.spec | FIXED |
| BL-002 | UI меняет зал/тренера будущего урока даже с записями; проверки ресурса/назначения/аккаунта/пересечения/ёмкости; ID/цена/статус сохранены, журнал ресурсов | 006, admin_session_updates, AdminSessionsPage, bookings | B: test_bl002_012_*; E: полный workflow и 404 старому тренеру/200 новому | FIXED |
| BL-003 | Admin participants/attendance/complete для всех уроков, включая no-staff; общий код со staff | business.py, admin_attendance, staff_portal, LessonAttendanceDialog | B: test_bl003_004_*, test_time_start_*; E: закрытие no-staff через UI | FIXED |
| BL-004 | Staff исправляет собственный open, admin также completed; обязательная причина коррекции, автор/старое/новое/время в журнале; cancelled не восстанавливается | 006–007, business.py, LessonAttendanceDialog | B: test_bl003_004_*, test_bl019_*; S; E: обе коррекции с причиной | FIXED |
| BL-005 | Block: token_version++, отмена будущих reserved и cancelled_at в одной транзакции; Staff deactivate отзывает JWT; версия не уменьшается | 006, 008, admin_users, AdminUsersPage | B: test_bl005_*, test_risk003_block_*; адресная реактивация карточки; E: предупреждение, unblock, старый JWT=401 | FIXED |
| BL-006 | Общая transaction gate API/SQL перед row locks; ограниченный повтор всей rollback-транзакции для 40P01/40001 | 006, dependencies, business_retry, business.py, routers | B: оба test_risk001_*, SQL statement gate и ресурсная матрица | FIXED |
| BL-007 | UI save draft/publish/edit/unpublish/delete; прошлый draft редактируется/удаляется; unpublish отключён при известной истории, сервер проверяет любую историю | 006–007, admin_sessions/updates, AdminCreateSessionPage, AdminSessionsPage | B: test_bl007_010_*; E: весь цикл, отказ конфликта не скрывает таблицу, guarded unpublish | FIXED |
| BL-008 | Места только для будущих готовых open, в UI период явно «сегодня» клуба; история не суммируется | session_queries, admin_dashboard, AdminSessionsPage | B: test_bl008_010_021_*; общий SQL-предикат; E/viewport regressions | FIXED |
| BL-009 | Future/current reserved отдельно от past reserved; история «Ожидает отметки посещения»; pending attendance виден ответственным | BookingsPage, session_queries, StaffPortal, AdminSessionsPage, staff impact | E: история и счётчик активных; B: завершение/необработанные reserved | FIXED |
| BL-010 | Рабочие KPI исключают draft/cancelled; техническое total остаётся числом строк | staff_portal, admin_dashboard, AdminSessionsPage | B: test_bl008_010_021_*, test_bl007_010_* | FIXED |
| BL-011 | /api/config + общие clubTime helpers для форм/истории/календарей/KPI; aware UTC в создании аккаунтов и seed | main, clubTime.ts, страницы расписаний, admin_staff_accounts, seed scripts | B: test_risk002_*, test_time_month_*; 2 unit timezone/DST; E: New_York видит 11:00 клуба | FIXED |
| BL-012 | Время меняется только при отсутствии неотменённых броней; cancelled snapshot сохраняется, неизвестная старая история не выдумывается | 006–007, models/schemas, admin_session_updates, bookings | B: test_bl002_012_*, test_owner_import_*; история после переноса сохраняет прежний instant | FIXED |
| BL-013 | StaffService.is_active, защита будущих/current open, draft не блокирует; повтор назначает прежнюю связь | 006, models, admin_staff/services, staff_portal | B: test_bl001_013_014_016_*, test_risk003_resource_* | FIXED |
| BL-014 | Снижение room.max_capacity ограничивают только текущие/будущие open; session.capacity истории не переписывается | 006, admin_rooms | B: test_bl001_013_014_016_*, test_bl017_018_*, test_risk003_capacity_* | FIXED |
| BL-015 | User тренера блокируется немедленно; будущий open помечен «Требуется замена», новые брони приостановлены, старые сохранены; после начала — admin fallback, не невозможная замена | 006, session_bookable/staff_available, session_queries, admin_users, UI | B: test_bl015_*, test_risk003_resource_*; admin projections и viewport | FIXED |
| BL-016 | Impact показывает незакрытые уроки со ссылками; admin ведёт учёт после деактивации, не требуется восстановление сотрудника | admin_staff/impact, AdminStaffPage, admin_attendance | B: историческое отключение и admin fallback; E: администратор завершает/corrects | FIXED |
| BL-017 | Deactivate/create/publish/replace используют общую gate и SQL guards; не возникает open в отключённом зале | 006–007, dependencies, ресурсные routers | B: test_bl017_018_*, test_bl017_sql_*, test_risk003_resource_*; финальный SQL — 0 нарушений | FIXED |
| BL-018 | Capacity update сериализован с create/publish/booking; исторические исключения не нарушают живые инварианты | 006, admin_rooms, session consistency | B: test_bl017_018_*, test_risk003_capacity_*; финальный SQL — 0 overcapacity/overbooked | FIXED |
| BL-019 | Строгие переходы SQL, actor/владение/время, terminal guards, запрет compound early complete и поддельной коррекции; owner-only контролируемый импорт | 006–008, business.py, schemas, admin_attendance | B: все test_bl019_*, test_owner_import_*, default role/import probe | FIXED |
| BL-020 | Current day/week следует времени клуба; явная будущая дата сохраняется | SchedulePage, StaffPortal, clubTime | E: client и staff clock Sunday→Monday/год, future selection; unit границы года | FIXED |
| BL-021 | Одинаковая готовность ресурсов для API продажи/списка/мест/KPI; заполненный урок виден с 0 мест | session_bookable, session_queries, schedule/bookings/dashboard | B: test_bl008_010_021_*; финальный SQL; E: реальные брони/места | FIXED |

Дополнительные исправления в ходе регрессии: некорректная HTML-вложенность alert в p; исчезновение всей таблицы после ожидаемого отказа публикации; неверная абсолютная проверка времени через calendar-only Date; подсказки для заблокированного тренера теперь не требуют «замены» исторического completed; ошибки удаления draft показаны внутри подтверждения. Подтверждённых незакрытых новых дефектов нет.

## RISK-001–003 и DEC-001–005

- **RISK-001:** намеренно взят row lock до gate во внешнем SQL, чтобы реальной жертвой deadlock стала HTTP-транзакция. Она повторена целиком; итог 409 duplicate после успешной конкурирующей записи, попыток >=2, в БД одна бронь, HTTP 500 нет. Fault injection 40001: одиночный конфликт → 201 на второй попытке, постоянный → 409 ровно после третьей; частичного создания/дублей нет. Fault-trigger существует только в тестовой БД и удаляется в finally, ограничения приложения не отключаются.
- **RISK-002:** один фиксированный абсолютный created_at сохранён при TimeZone соединения UTC и Europe/Moscow. Naive UTC устранён из staff account и demo seeds, старые timestamps не менялись.
- **RISK-003:** проверены create **и** publish против отключения услуги, карточки тренера, назначения и User; замена зала **и** тренера против отключения; block client против booking; room capacity против booking/create; две конфликтующие публикации; API-last-place/duplicate и same-client overlap. SQL writer реально наблюдался в pg_stat_activity ожидающим gate, после ожидания прочёл новое состояние ресурса и получил P0001. Успех этих проверок не доказывает отсутствие всех возможных interleaving.

| Решение | Реализованный согласованный вариант |
|---|---|
| DEC-001 | Перенос времени с действующими бронями запрещён. После отмены всех — разрешён у будущего урока; cancelled history использует snapshot, не новое время |
| DEC-002 | Block client атомарно отзывает JWT и отменяет только будущие reserved; started/past и terminal не меняются; unblock ничего не восстанавливает |
| DEC-003 | Любая будущая дата, недели + календарь + Сегодня, запрос только выбранной недели, искусственного backend horizon нет |
| DEC-004 | Draft — непубличная заготовка без резервирования/рабочих KPI; публикация полная/атомарная; прошлый draft можно исправить/удалить |
| DEC-005 | Ни client, ни admin не отменяют начавшееся; staff не отменяет. Аварийный override не добавлен |

OPT-001 ограничен заметкой об изменении ресурсов в кабинете клиента; внешних рассылок/доставки нет. OPT-002: нет полных исторических копий справочников; сохранены цена/валюта, критическое время и журнал значимых операций.

## Итоговые матрицы

| Занятие | Разрешено |
|---|---|
| draft → open | До начала, все readiness/resource/qualification/overlap проверки |
| draft → cancelled | До начала |
| open → draft | До начала и без любой истории бронирований |
| open → cancelled | До начала, атомарно отменив reserved |
| open → completed | После окончания, без reserved; admin или собственный staff |
| cancelled/completed → другой | Запрещено |
| completed → completed | Идемпотентный complete; не переоткрытие |

Admin PATCH /status принимает draft/open/cancelled; complete — отдельный endpoint. Повтор того же принятого статуса — no-op. Строгая матрица проверена автоматически, включая terminal idempotence.

| Бронь | Разрешено |
|---|---|
| Создание → reserved | Только сам активный client, будущее open с готовыми ресурсами/местами, без дублей/пересечения |
| reserved → cancelled | Только до начала client своей/admin любой, либо block client/cancel session |
| reserved → attended/no_show | После начала свой staff или admin; cancelled не отмечается |
| attended ↔ no_show | Причина + аудит; staff только свой open, admin также completed |
| cancelled → другой / terminal → reserved | Запрещено; новая запись после отмены имеет новый ID/цену |

## Транзакции и PostgreSQL

Общий transaction advisory lock **768349211** берётся изменяющим API до проверок/row locks и BEFORE STATEMENT триггерами доменных таблиц. Поддержанный SQL с предварительными SELECT FOR UPDATE обязан сначала взять эту gate. Операции имеют разные внутренние row orders (session/user/booking; user/bookings; staff/user); они безопасны между согласованными writer благодаря общей gate, а не несуществующему единому порядку всех строк. Чтения не сериализованы.

Actor/reason локальны транзакции; API получает actor только из проверенного активного JWT. Обычная роль не может включить owner-import, отключить constraints или обойти граф переходов. Прямой SQL — доверенный служебный канал, credentials приложения не выдаются пользователям. Владелец имеет явный import-контекст для известных данных, без отключения CHECK/FK/exclusion.

40P01/40001 повторяют весь откатившийся безопасный JSON-запрос максимум три раза. После commit повтор запрещён; multipart/файловые операции не воспроизводятся. Неожиданные ошибки БД не маскируются как успех. Подробности и эксплуатационные пределы: [docs/BUSINESS_LOGIC.md](docs/BUSINESS_LOGIC.md).

| Новая миграция | Назначение |
|---|---|
| 006_business_lifecycle.sql | is_active назначения; nullable snapshots без backfill; business_events; gate; автоматы/ресурсные guards; exclusion только open/completed; атомарная блокировка |
| 007_sql_command_guards.sql | NULL actor не имеет полномочий; compound complete не меняет время/ресурсы; owner-import сохраняет переданные исторические цену/неизвестное время |
| 008_monotonic_auth_version.sql | Запрет уменьшения версии JWT; смена hash/роли через поддержанный SQL также отзывает прежнее поколение |

007/008 добавлены последовательно после проверки 006, а не переписыванием применённого файла.

## Фактические результаты

| Проверка | Итог |
|---|---|
| Полный backend unittest, 24 прежних + 24 новых | **48 PASS / 0 FAIL / 0 ERROR / 0 SKIP**, 39.461 с |
| Адресные усиленные backend-повторы после полного прогона | **3 PASS**: expanded parent create/publish/replacement matrix; card reactivation JWT; unpublish с любой историей |
| Полный Playwright Chromium, 22 прежних + 4 новых | **26 PASS / 0 FAIL**, 3.3 мин |
| Адресный усиленный UI workflow unpublish/guard после полного прогона | **1 PASS**, 26.1 с |
| Frontend unit | **16 PASS / 0 FAIL**, включая timezone/DST |
| ESLint | **PASS**, exit 0, без предупреждений в итоговом прогоне |
| TypeScript + production Vite build | **PASS**, exit 0 |
| Python compileall / pip check | **PASS**, No broken requirements found |
| Новая БД, полная цепочка 001–008 | **PASS** |
| Заполненная прежняя test DB: 006, 007, 008 и повтор | **PASS**, старые бизнес-колонки/строки сохранены, каждый повтор no-op |
| Итоговые SQL-проверки новой test DB | Дубли active client/session **0**, overbooked **0**, live capacity conflict **0**, open inactive service/room **0**, completed с reserved **0** |
| Ограниченная роль и import | Privileged flags false; попытка bluepulse.history_import=on обычной ролью даёт business_importing=false |
| Совместимость demo booking seed | **PASS**, 19 синтетических декабрьских записей; без отключения ограничений |

Во всех четырёх разрешениях **1920×1080, 1366×768, 768×1024, 390×844** повторены постоянные регрессии меню/кабинета, клавиатуры, overflow и отсутствия неожиданных ошибок console/pageerror. Ожидаемые 401/403/409/422 — проверки запретов, не ошибки успешного пользовательского сценария. Фото, навигация, роли, профиль/пароль, CSV и прежние регрессии сохранены.

Промежуточные неуспехи не скрыты: первый прежний E2E-прогон 17 PASS/5 FAIL выявил HTML-вложенность и устаревшее ожидание disable; новые диагностические локаторы уточнены для заполненного календаря; конфликт publish больше не скрывает таблицу. Один большой backend-прогон остановил штатный IP login limiter (429): повторные admin-login в harness заменены одним токеном класса, лимиты безопасности не ослаблялись; затем полный 48/48 прошёл. В отчёте приведены итоговые результаты, промежуточные не названы PASS.

## Миграция заполненных данных и ограничения

Изолированное окружение: PostgreSQL **15434**, compose **bluepulse_media_20261211**; чистая итоговая **business_fix_20261212_v4**, API **19003**, Vite **15177**. Owner/import применяется только в тестовой БД для исторических fixtures и моделирования временных границ. Fixtures, uploads, credentials, логи и доказательства находятся вне Git, в локальном business-fix; реальные пользовательские фото не использовались.

Для заполненной **business_logic_20261212** сравнивались SHA-256 всех прежних колонок каждой из восьми таблиц: **39 users, 15 staff, 24 services, 28 rooms, 21 staff_services, 38 sessions, 18 bookings, 3 roles**. После каждой миграции содержимое совпало; повтор no-op. 001–005 остались неизменны.

В старой тестовой базе намеренно сохранены нарушения предыдущего аудита: inactive service №42, inactive room №20, live capacity conflict №38, незавершённый учёт №10/28. Это **не рабочая БД**. Новая версия не продаёт такие слоты; диагностика перечисляет ID, оператор должен урегулировать их явно. Миграции не удаляют/произвольно не исправляют прошлое. Для ранее отменённых записей неизвестный snapshot остаётся NULL с честной подписью в UI.

Пределы: Chromium, без Firefox/WebKit и production-load. Gate ограничивает параллелизм записей; внешние row locks до gate могут вызвать deadlock, для него проверен rollback/retry. Нельзя заявить отсутствие всех возможных deadlock. Полный исторический набор 614 записей аудита не повторялся; выполнены все постоянные доступные тесты и новые бизнес-регрессии. Импорт должен выполняться владельцем осознанно; учётные данные БД — доверенный серверный секрет.

## Безопасное обновление на Windows PowerShell

**Миграции к рабочей БД агент не применял. Следующие команды выполняет владелец после backup и проверки параметров.** Остановите старые frontend/backend (Ctrl+C). Используйте новые PowerShell без тестовых DB_* overrides. Сохраните локальные изменения, не перезаписывайте .env. Не импортируйте schema.sql, не запускайте повторный seed, не удаляйте volumes/uploads.

Резервная копия существующего контейнера (если фактическое имя другое, подставьте его из docker ps -a):

```powershell
Set-Location C:/Projects/sport-center
$dbContainer='sports_center_db_starter-db-1'
$backupStamp=Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDir=Join-Path $env:USERPROFILE "BluePulseBackups/$backupStamp"
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
docker start $dbContainer
docker exec --env "BLUEPULSE_BACKUP_FILE=/tmp/bluepulse-$backupStamp.dump" $dbContainer sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$BLUEPULSE_BACKUP_FILE"'
if ($LASTEXITCODE -ne 0) { throw 'Backup PostgreSQL failed' }
docker cp "${dbContainer}:/tmp/bluepulse-$backupStamp.dump" (Join-Path $backupDir 'database.dump')
if ($LASTEXITCODE -ne 0) { throw 'Backup copy failed' }
Copy-Item -LiteralPath backend/static -Destination (Join-Path $backupDir 'static') -Recurse
if (Test-Path backend/uploads) { Copy-Item -LiteralPath backend/uploads -Destination (Join-Path $backupDir 'uploads') -Recurse }
```

При BLUEPULSE_UPLOAD_DIR копируйте фактическое постоянное хранилище вместо backend/uploads. Ошибку backup нельзя игнорировать; сохраните БД и файлы согласованно, без работающего backend.

```powershell
git status --short
git fetch origin
git switch fix/business-logic
git pull --ff-only origin fix/business-logic
& backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
& backend/.venv/Scripts/python.exe backend/business_diagnostics.py
# Проверьте прежние backend/.env и корневой .env: существующие DB_HOST/PORT/NAME,
# рабочая ограниченная роль, владелец миграций и отдельные пароли.
& backend/.venv/Scripts/python.exe backend/provision_db.py
if ($LASTEXITCODE -ne 0) { throw 'Migration/provision failed; do not start backend' }
& backend/.venv/Scripts/python.exe backend/business_diagnostics.py
npm --prefix frontend ci
npm --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
```

provision_db.py применяет 006–008 один раз и проверяет checksum, читает реальные параметры локально, .env не переписывает. При уже настроенной роли APP_DB_USER/DB_USER должны соответствовать ей. Если диагностика показывает прежние конфликты, не исправляйте их массовым SQL вслепую: сначала определите затронутые записи/клиентов, затем используйте штатную замену/отмену до начала либо административный учёт. При ошибке миграции транзакция откатится; не редактируйте checksum вручную и не запускайте backend без 008.

Backend, отдельный терминал:

```powershell
Set-Location C:/Projects/sport-center/backend
& .venv/Scripts/python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Frontend, другой терминал:

```powershell
Set-Location C:/Projects/sport-center/frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Сайт http://127.0.0.1:5173, admin /admin, staff /staff/schedule. Существующие данные и пути файлов сохраняются. После будущего согласованного merge те же команды pull выполняются для main; самостоятельного merge агент не делает.

## Ручная приёмка владельцем

1. Создать услугу/зал/двух тренеров с аккаунтами. Сохранить два пересекающихся draft, опубликовать один; второй получает понятный конфликт. Draft можно отредактировать/удалить, а пустой open снять с публикации.
2. Клиентом выбрать дату более чем через восемь недель, записаться. Admin не переносит время, но меняет зал/тренера; клиент сохраняет ID/цену и видит новые ресурсы, старый тренер не видит участников.
3. Заблокировать клиента с предупреждением и количеством будущих записей: места освободились, история осталась. После unblock старый токен всё ещё недействителен; новый вход/новая запись работают.
4. После начала отмена отсутствует/запрещена. Свой staff отмечает, исправляет с причиной и завершает после конца; admin корректирует completed без переоткрытия. Повторить учёт/complete для no-staff.
5. Заблокировать User тренера: будущие уроки требуют замены, старые клиенты сохранены, новые записи остановлены. Незавершённый учёт доступен admin; отключение Staff с будущими/current open запрещено.
6. После урегулирования будущих уроков снять назначение, переоборудовать зал; история/ёмкость проведённого урока не изменились. Отменить все записи и перенести будущий урок: отменённая история показывает прежнее время или честную пометку неизвестного snapshot.
7. Проверить календарь/КPI по времени клуба, mobile menu/формы, фото и переходы между сайтом и кабинетами.

## Повтор автоматических проверок и Git

Интеграции запускать только на заранее подготовленных отдельной БД/backend, с BLUEPULSE_ISOLATED_TESTS=1, BLUEPULSE_TEST_DB_PORT не 5432, BLUEPULSE_TEST_DB_NAME с префиксом business_fix, BLUEPULSE_TEST_BASE и приватным BLUEPULSE_STAFF_FIXTURE вне репозитория. Перед полным backend-набором создавайте новые fixtures: staff E2E меняет пароль синтетического other_staff. Между наборами, изменяющими один fixture, нужен последовательный запуск. Высокое число login с одного IP законно ограничивается; не ослабляйте production limiter ради harness.

Команды при заданном изолированном окружении: `python -m unittest discover -s backend/tests -v`; из frontend — `npm test`, `npx playwright test`, `npm run lint`, `npm run build`. Для media E2E задайте BLUEPULSE_MEDIA_PNG синтетическим PNG; screenshots/logs храните вне Git.

Ветка публикации: **fix/business-logic**, один **Draft PR в main**, без merge/force push. Проверяются staged diff/status и отсутствие .env, credentials/JWT, приватных fixtures, node_modules/.venv, реальных фото и временных файлов. Точный SHA checkout — `git rev-parse HEAD`, опубликованный — `git rev-parse origin/fix/business-logic`; ссылка PR и последний SHA сообщаются в итоговом ответе после проверки синхронизации.
