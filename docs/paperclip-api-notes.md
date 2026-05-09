# Paperclip API — заметки разведки

> Версия Paperclip: образ `ghcr.io/paperclipai/paperclip:latest`, сборка `2026-05-04T18:21:22Z`.
> Source: <https://github.com/paperclipai/paperclip>.
> Базовый URL для всего ниже: `https://cos-prod.tail-XXXXX.ts.net/api` (через Tailscale Serve) или `http://127.0.0.1:3100/api` (с самого VPS).

## TL;DR

- API — **Express Router**, не Fastify. Структура: **`/api/<resource>`**, без `/v1/...` префикса.
- **Нет OpenAPI/Swagger spec** — `/docs` отдаёт SPA UI. Контракты приходится извлекать из routes-файлов в `/app/server/dist/routes/*.js` внутри контейнера.
- Auth: **Bearer token** (board user или agent) в `Authorization` header, либо browser-session через Better Auth (cookie). При `deploymentMode=authenticated` режим `local_implicit` **не работает** — Bearer обязателен для скриптов.
- Routines (heartbeats), Approvals (per-action gates), Skills, Goals, Costs (бюджеты) — **всё есть** на уровне API.

---

## Endpoints, нужные для Phase 1.5

### Companies — `companies.js`
```
GET    /api/companies                              список
POST   /api/companies                              создать (createCompanySchema)
GET    /api/companies/:id                          получить
PATCH  /api/companies/:id                          обновить
DELETE /api/companies/:id                          удалить
POST   /api/companies/:id/archive                  архивировать
PATCH  /api/companies/:id/branding                 — только CEO-агент или board
POST   /api/companies/:id/export                   portable markdown export
POST   /api/companies/import                       portable markdown import
```

### Agents — `agents.js`
```
GET    /api/companies/:companyId/agents            список
POST   /api/companies/:companyId/agents            создать
POST   /api/companies/:companyId/agent-hires       альтернативный — "hire" с автоматизацией
GET    /api/agents/:id                             получить
PATCH  /api/agents/:id                             обновить (модель, бюджет, и т.п.)
PATCH  /api/agents/:id/instructions-bundle        обновить bundle инструкций (system prompt + context)
PATCH  /api/agents/:id/instructions-path          путь к skills directory
PATCH  /api/agents/:id/permissions                права (что можно делать)
DELETE /api/agents/:id                             удалить
GET    /api/agents/:id/skills                      список подключённых skills
POST   /api/agents/:id/skills/sync                 пересинхронизация
GET    /api/agents/:id/configuration               текущая конфигурация
GET    /api/agents/:id/keys                        agent API keys
POST   /api/agents/:id/keys                        создать agent API key (для М2М, например для CoS-bot)
DELETE /api/agents/:id/keys/:keyId
POST   /api/agents/:id/heartbeat/invoke            ручной запуск heartbeat
POST   /api/agents/:id/pause                       pause/resume/terminate/wakeup
POST   /api/agents/:id/wakeup
GET    /api/companies/:companyId/heartbeat-runs    история запусков
GET    /api/heartbeat-runs/:runId
GET    /api/heartbeat-runs/:runId/log
```

### Skills (per company) — `company-skills.js`
```
GET    /api/companies/:companyId/skills                          список
POST   /api/companies/:companyId/skills                          добавить (по URL/git/path)
POST   /api/companies/:companyId/skills/import                   импорт из бандла
POST   /api/companies/:companyId/skills/scan-projects            автообнаружение
GET    /api/companies/:companyId/skills/:skillId                 получить
GET    /api/companies/:companyId/skills/:skillId/files           файлы skill
PATCH  /api/companies/:companyId/skills/:skillId/files           правка файлов
GET    /api/companies/:companyId/skills/:skillId/update-status   проверить апдейты
POST   /api/companies/:companyId/skills/:skillId/install-update  обновить
DELETE /api/companies/:companyId/skills/:skillId
```

> **Гипотеза по подключению skills repo:** через `POST /api/companies/:id/skills` указываем git-URL приватного skills-репозитория (через https + token или ssh + deploy key). Скиллы будут жить как ссылка → агенты подтягивают на heartbeat. Точную схему request тела (JSON shape) надо будет проверить из Zod schema в `@paperclipai/shared`.

### Routines (heartbeats / cron) — `routines.js`
```
GET    /api/companies/:companyId/routines          список
POST   /api/companies/:companyId/routines          создать routine
GET    /api/routines/:id
PATCH  /api/routines/:id
POST   /api/routines/:id/run                       ручной запуск
POST   /api/routines/:id/triggers                  добавить trigger
PATCH  /api/routine-triggers/:id                   обновить trigger
DELETE /api/routine-triggers/:id
POST   /api/routine-triggers/:id/rotate-secret     для public webhook triggers
POST   /api/routine-triggers/public/:publicId/fire отправить event на public trigger
```

> **Гипотеза по heartbeat'ам Personal Team:**
> - На каждого агента — отдельная routine (или несколько).
> - Каждая routine имеет cron-style trigger, например `0 8 * * *` для Майи 08:00.
> - Routine запускает агента в режиме "выполни heartbeat".

### Approvals (per-action gates для Евы) — `approvals.js`
```
GET    /api/companies/:companyId/approvals         список approvals
POST   /api/companies/:companyId/approvals         создать approval request
GET    /api/approvals/:id                          получить
GET    /api/approvals/:id/issues                   связанные issues
GET    /api/approvals/:id/comments
POST   /api/approvals/:id/approve                  одобрить
POST   /api/approvals/:id/reject                   отклонить
POST   /api/approvals/:id/request-revision         попросить переделать
POST   /api/approvals/:id/resubmit                 переотправить
POST   /api/approvals/:id/comments                 комментарий
```

> Approvals — **per-issue**, не per-action в классическом смысле. Это значит: EA-агент создаёт issue ("отправить письмо X"), на него вешает approval-request, ждёт. Оператор в UI/TG жмёт approve/reject. Это ровно то, что нам нужно.

### Issues — `issues.js`
```
POST   /api/companies/:companyId/issues            создать issue (= тикет/задача)
POST   /api/issues/:id/comments                    комментарий (так общаются с агентами)
POST   /api/issues/:id/checkout                    забрать в работу
POST   /api/issues/:id/release                     отпустить
POST   /api/issues/:id/interactions                interaction (внутр. переписка агентов)
POST   /api/issues/:id/interactions/:interactionId/accept|reject|respond|cancel
POST   /api/issues/:id/work-products               артефакты (файлы) issue
GET    /api/issues/:id/heartbeat-context           что прилетает в heartbeat для этой issue
```

### Org chart — внутри `agents.js`
```
GET    /api/companies/:companyId/org               JSON
GET    /api/companies/:companyId/org.svg           SVG визуализация
GET    /api/companies/:companyId/org.png           PNG
```

> Структура `org` JSON неизвестна заранее — проверим, поддерживает ли иерархию manager→subordinate. Если не поддерживает — пропишем "manager: CEO-агент" в system prompt каждого подчинённого, как в задаче.

### Goals (цели агентов)
```
GET    /api/companies/:companyId/goals
POST   /api/companies/:companyId/goals
GET    /api/goals/:id
PATCH  /api/goals/:id
DELETE /api/goals/:id
```

### Budgets (costs)
```
GET    /api/companies/:companyId/budgets/overview
```

> Установка бюджета — скорее всего через `POST/PATCH /api/agents/:id` с полем budget или через отдельную budget-route. Проверим из Zod schemas.

### Adapters (LLM модели)
```
GET    /api/companies/:companyId/adapters/:type/models           какие модели доступны
GET    /api/companies/:companyId/adapters/:type/model-profiles   профили
GET    /api/companies/:companyId/adapters/:type/detect-model     автодетект
POST   /api/companies/:companyId/adapters/:type/test-environment тест
```

> `:type` — это adapter type (`claude-code`, `codex`, `opencode-ai` — устанавливаются в образе). Модель агента задаётся через configure → adapter+model.

---

## Auth — как получить board API token

### Что НЕТ:
- **Нет API endpoint** типа `/api/board-api-keys` для прямого create/list.
- Управление через UI (Settings → ?) — пока не подтверждено где именно (если вообще есть в UI).

### Что ЕСТЬ — CLI Auth Challenge flow (`/api/access/cli-auth/...`)

Это полноценный flow для авторизации внешних клиентов:

```
POST /api/access/cli-auth/challenges                  создать challenge
GET  /api/access/cli-auth/challenges/:id              опрос статуса
POST /api/access/cli-auth/challenges/:id/approve      approve (вызывается UI'ем после клика)
POST /api/access/cli-auth/challenges/:id/cancel       cancel
POST /api/access/cli-auth/revoke-current              отозвать текущий
GET  /api/access/cli-auth/me                          инфо о текущем CLI user
```

Используется командой `paperclipai auth login`:
1. CLI вызывает `POST /api/access/cli-auth/challenges` → получает `{id, approvalUrl}`
2. CLI печатает URL и поллит `GET /api/access/cli-auth/challenges/:id`
3. **Пользователь открывает URL в браузере (где залогинен в Paperclip), кликает Approve**
4. Сервер генерит board API token, CLI его получает и сохраняет в credential store
5. Дальше CLI шлёт `Authorization: Bearer <token>` ко всем API.

Этот flow можно автоматизировать руками через curl:
- VPS делает create challenge → получает URL
- Оператор кликает в UI один раз
- VPS получает токен → пишет в `.env` как `PAPERCLIP_API_TOKEN`

**Внутренняя функция** `createBoardApiToken()` в `services/board-auth.js` создаёт токен в формате `paperclip:b:...` (или подобном — узнаем при первом получении).

### Agent API keys (для будущей М2М, не для нас сейчас)

`POST /api/agents/:agentId/keys` — создаёт ключ от лица **агента** (не board). Это будем использовать в Phase 2 для CoS-bot, чтобы он общался с Paperclip как CEO-агент.

---

## CLI команды (что есть, что нет)

| Команда CLI | Есть? | Комментарий |
|---|---|---|
| `paperclipai onboard` | ✅ | Уже использовали, конфиг создан |
| `paperclipai run` | ✅ | старт сервера (мы не используем — у нас Docker) |
| `paperclipai doctor` | ✅ | self-check |
| `paperclipai auth login/logout/whoami` | ✅ | board auth через challenge flow (требует TTY+UI approve) |
| `paperclipai auth bootstrap-ceo` | ✅ | использовали для создания первого админа |
| `paperclipai company list/get/import/export/delete` | ✅ | **БЕЗ create** — только через API |
| `paperclipai agent list/get/local-cli` | ✅ | **БЕЗ create** — только через API. `local-cli` = создать ключ агента + установить локальные skills |
| `paperclipai issue list/get/create/update/comment/checkout/release` | ✅ | issue management — есть всё |
| `paperclipai approval list/get/create/approve/reject/request-revision/resubmit/comment` | ✅ | full approval flow |
| `paperclipai routines disable-all` | ✅ | **только pause** — create через API |
| `paperclipai configure -s <section>` | ✅ | конфигурация instance (llm/database/server/etc.) |
| `paperclipai allowed-hostname <host>` | ✅ | использовали через onboard |
| `paperclipai env` | ✅ | вывод env-конфигурации |

**Вывод:** для создания company / агентов / routines — **только API**. CLI пригоден для issue/approval операций.

---

## План для Phase 1.5

1. **Получить токен** через CLI auth challenge: запускаем challenge с VPS, получаем approve-URL, оператор кликает, токен попадает в `.env`.
2. **Удалить sandbox-company** через `DELETE /api/companies/:id` (если она есть и пуста — иначе закрыть issues сначала).
3. **Создать Personal Team:** `POST /api/companies` с полями name, description.
4. **Подключить skills repo:** `POST /api/companies/:id/skills` указав git URL приватного репо (требуется deploy-key — заводим один на каждый репо).
5. **Создать 5 агентов:** `POST /api/companies/:id/agents` пять раз. Поля — из Zod schema `agentService` (читаем перед запросом).
6. **Установить модели:** `PATCH /api/agents/:id` или через `agent-hires` endpoint.
7. **Бюджеты:** через `PATCH /api/agents/:id` или отдельный budget endpoint (узнаем из schema).
8. **Routines (heartbeats):** для каждого агента `POST /api/companies/:id/routines` + `POST /api/routines/:id/triggers` с cron-выражением.
9. **Approval gates для Евы:** возможно через `permissions` агента или через workflow в её skills — уточним при создании.
10. **Org chart:** GET текущий, посмотреть JSON shape — поддерживает ли manager-подчинённый. Если нет — manager упомянем в system prompt подчинённых.

## Открытые вопросы

- ❓ Точная JSON-схема для `POST /api/companies` (поля name, description, slug, brandColor?) — узнаем перед запросом из `createCompanySchema` в `@paperclipai/shared`.
- ❓ Как именно прокинуть **скиллы** в агента: на уровне company (общие) и/или на уровне агента (специфичные)?
- ❓ Поддерживает ли Paperclip иерархию manager→subordinate в org chart, или это плоский список?
- ❓ Как "dry mode" для Евы — отдельный флаг агента, или просто отсутствие подключённых интеграций (Gmail/TG/Calendar)? **Скорее второе**: если в её permissions/tools нет реальных интеграций, она физически не сможет ничего отправить.

Эти вопросы решим по ходу Phase B/C — посмотрим на существующую sandbox-company перед удалением, чтобы понять реальные shape JSON.
