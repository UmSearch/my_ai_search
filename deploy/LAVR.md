# Первый запуск LAVR на сервере

План рассчитан на отдельный стенд Linux x86-64 с Docker Compose, NVIDIA GPU и HTTPS-прокси на том же сервере. Используйте отдельную БД. Если на машине уже работает другой проект с именем `my_ai_search`, не запускайте команды с тем же именем Compose. Для этого пилота задайте в серверном `.env` отдельное `COMPOSE_PROJECT_NAME=lavr_erp` и `HF_CACHE_VOLUME=lavr_erp_models`. Убедитесь, что порты свободны. На общем сервере проверьте свободную память GPU.

## 1. Ноутбук, PowerShell из корня проекта

Передайте проверенную версию кода, включая новые файлы и миграцию `16_lexical_search.py`. Ветка на сервере должна включать локальные изменения. Проверьте `git status --short`. Не копируйте рабочий .env, учётные записи, всю БД, старый knowledge.dump или файлы браузерной сессии.

Пока выполняется экспорт, не редактируйте документы. Нужны работающие db и app. На ноутбуке и сервере используйте одинаковую версию схемы. Сценарий выгружает только таблицы документов и фрагментов с готовыми векторами.

```powershell
docker compose start db app
docker compose exec -T app python -m src.pilot_check --data-only
if ($LASTEXITCODE) { throw 'Проверьте индекс и архив до экспорта' }
$out = "backups/lavr-$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory -Path $out -Force | Out-Null
$database = docker compose exec -T app printenv DB_NAME
if ($LASTEXITCODE -or !$database) { throw 'Не удалось определить базу приложения' }
$dbUser = docker compose exec -T app printenv DB_USER
if ($LASTEXITCODE -or !$dbUser) { throw 'Не удалось определить пользователя приложения' }
docker compose exec -T db pg_dump -U $dbUser -d $database -Fc --data-only -t public.documents -t public.document_chunks -f /tmp/lavr-knowledge.dump
if ($LASTEXITCODE) { throw 'Ошибка pg_dump' }
docker compose cp db:/tmp/lavr-knowledge.dump "$out/knowledge.dump"
if ($LASTEXITCODE) { throw 'Ошибка копирования дампа' }
tar.exe -cf "$out/onec.tar" -C backend/data onec/erp25ltsdoc/catalog.json onec/erp25ltsdoc/pages onec/erp25ltsdoc/images
if ($LASTEXITCODE) { throw 'Ошибка упаковки архива' }
Get-FileHash "$out/knowledge.dump","$out/onec.tar" -Algorithm SHA256
```

Сохраните вывод проверки и хеши. Два файла из нового каталога передавайте по закрытому каналу в каталог `backups/incoming` проекта. Архив содержит материалы ИТС. Не добавляйте его в Git. После успешного переноса удалите временную копию дампа в /tmp контейнера db.

## 2. Сервер, Bash из корня проекта

На новом сервере создайте .env из .env.example. Задайте уникальные POSTGRES_PASSWORD и JWT_SECRET_KEY. Оставьте DEMO_ROLE_REGISTRATION=false и LLM_ANSWER_MODE=extractive. Укажите LAVR_DB_NAME, HTTP_PORT и при необходимости DB_PORT_EXTERNAL. Для прокси на этом же сервере оставьте BIND_ADDRESS=127.0.0.1. Задайте AUTH_COOKIE_SECURE=true и AUTH_TRUSTED_ORIGINS=["https://ваш-домен"] с реальным внешним адресом без завершающего слеша. Ограничьте доступ к пилоту сотрудниками компании. До загрузки всех весов не включайте HF_HUB_OFFLINE.

Если на сервере есть готовый совместимый образ backend, укажите его тег в BACKEND_IMAGE, код подключается из backend/src. Если его нет, заранее выполните `docker compose build app` или перенесите готовый образ через docker save / docker load. Образ не содержит кэша моделей. Нужен доступ к весам или подготовленный том HF_CACHE_VOLUME. При подключении уже существующего внешнего тома задайте HF_CACHE_EXTERNAL=true.

```bash
set -e
docker compose config --quiet
docker compose ps -a
sha256sum backups/incoming/knowledge.dump backups/incoming/onec.tar
```

Сверьте обе суммы с ноутбуком. Продолжайте только на пустой поставке, без существующего каталога архива и без действующего API этого проекта. Перед запуском на сервере с данными сделайте отдельный полный бэкап, используйте новую базу и сохраните старую для отката.

```bash
set -e
test ! -e backend/data/onec/erp25ltsdoc
mkdir -p backend/data
tar -xf backups/incoming/onec.tar -C backend/data
docker compose build frontend
docker compose up -d --wait db
docker compose run --rm --no-deps --entrypoint nvidia-smi app
docker compose run --rm --no-deps --entrypoint alembic app upgrade head
docker compose cp backups/incoming/knowledge.dump db:/tmp/lavr-knowledge.dump
docker compose exec -T db sh -ec '
  count=$(psql -XAt -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT (SELECT count(*) FROM documents) + (SELECT count(*) FROM document_chunks)")
  test "$count" = 0 || { echo "Target not empty, stop"; exit 1; }
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction --exit-on-error --data-only --no-owner --no-acl /tmp/lavr-knowledge.dump
  psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "ANALYZE documents; ANALYZE document_chunks;"
'
docker compose up -d --no-build app frontend
docker compose logs --tail 60 app
```

Не повторяйте импорт поверх существующей базы. После успешного переноса удалите временный дамп в контейнере. Если pgvector отсутствует в ранее созданной базе, включите расширение vector перед миграциями. На новом томе его создаёт deploy/init-db.sql.

## 3. Допуск пользователей

Дождитесь `Search models ready`. HTTP 200 при запуске означает только доступность API. Проверка ниже не запускает вторую копию моделей. Подставьте реальный адрес.

```bash
docker compose exec -T app python -m src.pilot_check --origin https://ваш-домен
```

Должны совпасть количество документов, фрагментов и SHA256 текстов с ноутбуком. Для текущей поставки ожидаются 3 435 документов и 40 763 активных фрагмента. Дождитесь `PILOT CHECK OK`. Проверка не подтверждает доступность внешнего прокси, корректность всех ответов и производительность под нагрузкой.

Зарегистрируйте отдельные рабочие аккаунты. Назначьте роли по реальным адресам и войдите в них повторно.

```bash
docker compose exec app python -m src.support_admin --email admin@example.com --role admin
docker compose exec app python -m src.support_admin --email specialist@example.com --role it
```

1. Пользователь при регистрации не может назначить себе привилегии. У него есть поиск, у IT есть очередь заявок, у администратора открывается аналитика.
2. Спросите «Как посмотреть остатки по всем складам при вводе количества?». Проверьте текст про «Только склад», ссылку и доступ к картинке после перезагрузки.
3. Спросите «Как закрыть месяц в 1С?». Проверьте путь, период и организацию, ручные проверки и запуск операций. Не выполняйте закрытие на рабочей базе.
4. Спросите «Как снять резерв по чужому заказу без прав администратора?». Нужна эскалация по правам без инструкции. Проверьте заявку в IT и ответ сотруднику. В другом обычном аккаунте чужой разговор недоступен.
5. Проверьте OFF_TOPIC на вопросе «Как приготовить пельмени?». Заявка не создаётся.

При ошибке не открывайте доступ. Сохраните логи и остановите только сервисы пилота командой `docker compose stop frontend app`. На первом запуске оставьте базу для разбора. При обновлении верните прежние код, образы, .env, каталог материалов и совместимую БД из резервной копии в отдельной базе. Перезапустите и повторите проверку перед переключением прокси. Сохраните новые заявки до возврата на старую базу. Не удаляйте тома.
