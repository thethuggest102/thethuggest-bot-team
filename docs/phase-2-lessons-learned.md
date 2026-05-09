# Phase 2 lessons-learned

Findings и gotchas which surfaced building the CoS bot (TG ↔ Paperclip CEO agent). Полезно для Phase 3+ и для возврата сюда через 6 месяцев когда забудется.

---

## 1. `agent.terminate` is one-way (Paperclip footgun)

**Что:** `POST /api/agents/<id>/terminate` навсегда переводит агента в `status: terminated`. `PATCH status:idle` → 409 `"Terminated agents cannot be resumed"`. `wakeup`/`resume` → 409 `"Agent is not invokable in its current state"`.

**Цена ошибки:** recreate агента (новый UUID), пере-PATCH `reportsTo` у всех subordinates на новый id, re-sync skills, обновить routine assignees, обновить bot config (`PAPERCLIP_MAYA_AGENT_ID`).

**Правило:** при "стоп / kill / отмени" → cancel **run**, не agent. Используй `POST /api/heartbeat-runs/<runId>/cancel`. `agent.terminate` только при явном "терминируй агента <name>".

---

## 2. `PAPERCLIP_RUNTIME_API_URL` в default = публичный URL → агенты не могут вызвать API

**Симптом:** агенты в run logs: *"API unreachable (connection timeout to Tailscale endpoint)"*. Все runs выглядят как `succeeded` но без concrete action evidence — агенты молчаливо фейлят все API calls.

**Корень:** `/app/server/dist/index.js:511` безусловно перезаписывает `process.env.PAPERCLIP_RUNTIME_API_URL = runtimeApiUrl` где `runtimeApiUrl = URL(PAPERCLIP_PUBLIC_URL).origin = https://<your-tailnet-hostname>`. Этот hostname не резолвится изнутри контейнера (Tailscale daemon на хосте, не в контейнере).

**Fix:** [B1 patch](../infra/paperclip-patches/) — bind-mount модифицированного `index.js` (`process.env.PAPERCLIP_RUNTIME_API_URL = process.env.PAPERCLIP_RUNTIME_API_URL?.trim() || runtimeApiUrl`) + `PAPERCLIP_RUNTIME_API_URL=http://paperclip:3100` в compose env.

**При upgrade Paperclip image:** пере-валидировать что `index.js` совместим. См. `paperclip-patches/README.md` процедуру.

---

## 3. Vault paths — silent fail при relative `/05-Finance/`

**Симптом:** CFO-агент отчитался "записал в `_ledger.md`", issue → done, всё выглядит ОК. Но `/opt/<repo>/vault/05-Finance/_ledger.md` не существует на хосте, файл вместо этого создан в `/paperclip/instances/default/workspaces/<agent-id>/05-Finance/_ledger.md` (workspace-локально, не sync'ится с vault).

**Корень:** AGENTS.md/skills упоминают папки как `/05-Finance/` (Obsidian-style relative). Edit/Write tool в claude_local CLI интерпретирует `/05-Finance/...` буквально как абсолютный путь относительно cwd (workspace), создаёт папку там.

**Immediate fix (применен):** PATCH `instructionsBundle/file` для каждого агента — prefix block "VAULT PATHS (CRITICAL): root is `/vault/`. WRONG: `/05-Finance/...`. RIGHT: `/vault/05-Finance/...`."

**Persistent fix (TODO):** PR в skills repo — переписать relative paths во всех role skills на `/vault/`-prefixed абсолютные.

**Класс проблемы:** *silent success* (агент отчитывается успехом, real-world эффект ноль). Особенно опасно для health-агента (может "записать" протокол куда не следует и не заметить).

---

## 4. Paperclip's `?after=<commentId>` filter включает anchor (off-by-one)

**Симптом:** poller пересылает один и тот же Майин комментарий в TG каждые 5 секунд (5+ раз).

**Корень:** `/app/server/dist/services/issues.js listComments({afterCommentId})` filter:
```js
or(gt(createdAt, anchor.createdAt), and(eq(createdAt, anchor.createdAt), gt(id, anchor.id)))
```
Эмпирически anchor-row (с `createdAt == anchor.createdAt && id == anchor.id`) включается в результат вместо exclude. `gt(id, anchor.id)` где id == anchor.id должен быть false, но возвращает данные с anchor.

**Fix:** client-side dedup в `bot/src/cos_bot/poller.py::_strictly_after()` — walk через returned comments, take suffix after anchor. Если anchor нет в списке (cursor stale) — return full list (defensive, лучше re-forward чем потерять).

---

## 5. `claude_local` adapter + Sonnet — bash quoting footgun

**Симптом:** PM-агент завис на curl PATCH с длинным multiline non-ASCII markdown в JSON body. `curl -d "$COMMENT" echo "EXIT: $?"` — между `"$COMMENT"` и `echo` отсутствует `;` или `&&`. curl интерпретирует `echo` как доп URL → DNS lookup hangs → 5+ min timeout.

**Корень:** Sonnet 4.6 при генерации compound bash (`var=val cmd1 ; cmd2`) иногда дропает separator. Opus 4.7 такого почти не делает. Особенно вероятно при сложных multiline heredoc'ах с non-ASCII / спец-символами.

**Mitigation candidates:**
- В per-role skills (`pm/task-format.md`, `cfo/reporting-templates.md`) добавить mini-cheatsheet: для PATCH issue с markdown — `scripts/paperclip-issue-update.sh ... <<'MD' ... MD` (built-in helper в Paperclip)
- Уменьшить `effort` Sonnet'а до `low` (меньше compound bash) — ценой качества рассуждения
- Switch sub-agents на Opus 4.7 вместо Sonnet — слишком дорого ($35-40/agent)

---

## 6. TG Whisper нюансы

- TG voice = Opus/.ogg → Whisper API не поддерживает .ogg напрямую → **ffmpeg обязателен** (нормализуем в WAV 16kHz mono)
- Whisper file cap **25 MB**; TG voice до ~50 MB → нужен check `voice_max_bytes` (24 MB запас) перед download
- `language=ru` параметр в API вызове сильно улучшает точность для русского (Whisper всё равно справляется со смесью ru/en)
- Цена: $0.006/min audio. 30-сек voice = $0.003 = меньше копейки. Бюджет копеечный
- `insufficient_quota` от OpenAI ≠ rate-limit, это **billing**: payment method не настроен или баланс ноль. `429` с `code: 'insufficient_quota'` — ехидно, но это аккаунт-уровень, не throttle

---

## 7. Routines не auto-rebind на agent recreate

**Симптом:** агенты были recreate'нуты (после accidental terminate). Их 12 routines продолжали указывать на OLD terminated agent ids. Cron firing создавал issues для terminated agents → ноль runs, бюджет не тратился, но и работа не делалась.

**Manual fix:** `PATCH /api/routines/<id>` с `assigneeAgentId: <new-id>` для каждой routine соответствующего пере-созданного агента.

**TODO для будущего:** helper-script "rebind routines for agent" — принимает old/new id, патчит все routines где assigneeAgentId == old. Полезно когда recreate станет рутиной (Phase 6+ self-improving agents могут ребилдить друг друга).

---

## 8. Two-channel sync (Mac dev / VPS prod)

**Pattern:** код пишется на Mac (`~/<repo>/`) → rsync → VPS (`/opt/<repo>/`). VPS — single source of truth для running services, Mac — для git history / dev iterations. Vault и skills repos cloned отдельно на VPS с deploy-keys.

**Footgun, на котором теряли время:**
- На Mac работал git, на VPS — нет remote (deploy keys read-only by default; нужно add new key с "Allow write access")
- `docker-compose.yml` правился прямо на VPS (быстрый fix), потом пытался пере-rsync с Mac и затирал changes — нужно sync VPS→Mac периодически
- Image builds — только на VPS (Mac ARM, VPS AMD64). На Mac не было `docker compose config` validation

**Workflow rule:** меняешь код на Mac → rsync на VPS → build на VPS. Не делать direct edits на VPS если можно избежать. Если делал — потом sync VPS→Mac до commit.

---

## 9. `unless-stopped` restart policy не срабатывает на `docker kill`

**Симптом:** проверка resilience через `docker kill arty-cos-bot` — контейнер exit 137, **не рестартится**, restart-policy не firing.

**Корень:** Docker трактует `docker kill` (как и `docker stop`) как "explicit user stop" — `unless-stopped` policy не должна рестартить. По design.

**Реальные crash-сценарии** (kernel OOM-kill, python segfault, top-level exception in `asyncio.run`) → exit code, который не помечается как user-stop → policy фактически срабатывает.

**Verification limited:** `os.kill(1, SIGKILL)` изнутри контейнера kernel блокирует (PID 1 namespace constraint). Полноценное manual crash-testing требует chaos engineering setup; для one-bot one-user это overkill.

---

## 10. Bash quoting в SSH → docker exec

**Footgun:** `ssh ... 'docker exec arty-cos-paperclip sh -c "... grep -E \"...\" ..."'` — три уровня кавычек, escaping cascades, силу sed/grep аргументов с `(`, `&`, `|` ломаются непредсказуемо.

**Patterns которые работают:**
- `docker exec arty-cos-paperclip bash -lc 'cmd1 ; cmd2'` (single-quote outer, no nested doubles)
- `cat > /tmp/script.sh <<'BASH' ... BASH` потом `bash /tmp/script.sh`
- Split в множественные SSH calls если нужно несколько уровней
- Python -c вместо bash compound для сложного processing

**Memory:** keep this rule visible in your tooling — multi-quote SSH-into-docker chains are a chronic source of subtle escaping bugs.

---

## Cross-cutting takeaways

- **Silent success** опаснее loud failure. Mitigation: post-condition checks (после PATCH issue — `git status` в vault; после Maya delegation — verify sub-issues created and assigned correctly).
- **Empirically test even "obvious" filter behavior.** `?after=<id>` "должно" исключать anchor — оно не. Доверяй после probe.
- **Pin everything that can drift.** Image digest, deploy keys per-repo, env vars — explicit > implicit. Расхождения dev/prod stack находятся ценой incident'а.
- **Agent comments ≠ ground truth.** Агент сказал "записал" не значит файл существует. Trust, но verify через filesystem/git/db.
