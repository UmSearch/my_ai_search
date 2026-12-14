@'
# Инструкции для AI-агента (UmSearch / my_ai_search)

## 1. Окружение и работа с GitHub
- Рабочая директория: `/c/VSCODE/my_ai_search` (Windows + WSL2 Docker).
- Репозиторий: `UmSearch/my_ai_search`. Для просмотра задач, PR и логов CI/CD используй установленный CLI `gh` (`gh issue list`, `gh pr list`, `gh pr view`, `gh run list`).
- Прямой push в `main` запрещён правилами репозитория — всегда работай в отдельной ветке и открывай Pull Request через `gh pr create`.

## 2. Железные правила работы с Git и конфликтами
- Перед началом любой задачи выполни `git fetch origin` и проверь текущую ветку.
- При слиянии или подтягивании `origin/main` **обязательно** проверь отсутствие маркеров конфликта во всём коде командой:
  `grep -rn "<<<<<<<" backend/ frontend/ || true`
- Категорически запрещено делать `git commit`, если в проекте остался хотя бы один маркер `<<<<<<<`, `=======` или `>>>>>>>`.
- При разрешении конфликтов сохраняй функциональность обеих веток (новый UI и загрузку фотографий к заявкам).

## 3. Обязательная проверка сборки перед коммитом
1. После любых правок во фронтенде (`frontend/src/`) обязательно запусти сборку Vite:
   `cd /c/VSCODE/my_ai_search/frontend && npm run build`
   (Не коммить изменения, пока `npm run build` не завершится без ошибок).
2. После правок в бэкенде (`backend/src/`) проверь синтаксис Python:
   `cd /c/VSCODE/my_ai_search && python -m compileall backend/src`
3. Для пересборки локальных контейнеров используй:
   `docker compose up --build -d app frontend`

## 4. Архитектура и роли
- Backend: FastAPI (`backend/src`), SQLAlchemy async, PostgreSQL + pgvector, локальные модели Qwen.
- Frontend: React + Vite (`frontend/src`), нативный CSS (`styles.css`, `SupportWorkspace.css`, `admin.css`).
- Роли: `kassir` (полноэкранный терминал поддержки + список заявок в сайдбаре), `it` (RAG-поиск + вкладка «Обращения»), `admin` (аналитический дашборд с графиками, база знаний, пробелы, обращения, пользователи и сброс паролей).
'@ | Set-Content -Path "C:\VSCODE\my_ai_search\AGENTS.md" -Encoding UTF8
