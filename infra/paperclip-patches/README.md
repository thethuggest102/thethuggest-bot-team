# Paperclip patches

Bind-mount overrides applied to the upstream `ghcr.io/paperclipai/paperclip` image.

## `index.js` — make `PAPERCLIP_RUNTIME_API_URL` env-overridable

**Why:** Upstream Paperclip server unconditionally overwrites
`process.env.PAPERCLIP_RUNTIME_API_URL` at startup with a value derived from
`PAPERCLIP_PUBLIC_URL` (= the tailnet hostname in our setup). This URL is then
injected into every agent run via `buildPaperclipEnv`, but it does **not
resolve from inside the Paperclip container** because the Tailscale daemon
runs on the host, not in the container — so MagicDNS lookups for
`*.<tailnet>.ts.net` time out and agents fail every API call (e.g.
`curl $PAPERCLIP_API_URL/api/agents/me` returns connection-timeout).

**The patch:** make `PAPERCLIP_RUNTIME_API_URL` respect an existing env
value, so we can override via docker-compose:

```js
process.env.PAPERCLIP_RUNTIME_API_URL = process.env.PAPERCLIP_RUNTIME_API_URL?.trim() || runtimeApiUrl;
```

Combined with `PAPERCLIP_RUNTIME_API_URL=http://paperclip:3100` in the compose
`environment:` section, agents now reach the API via Docker network DNS — fast,
and with no Tailscale dependency from inside the container.

`PAPERCLIP_PUBLIC_URL` keeps its tailnet value because better-auth/OAuth
redirects need a real public URL.

## How to verify the patch is still applicable on Paperclip image upgrade

Each upgrade of `ghcr.io/paperclipai/paperclip` could rewrite `index.js`. If
the surrounding lines change, our bind-mount becomes incompatible (or worse —
patches the wrong lines silently).

**Procedure on every Paperclip image upgrade:**

```bash
# 1. Pull new image
docker compose pull paperclip

# 2. Diff upstream index.js against our checked-in original
docker create --name _tmp ghcr.io/paperclipai/paperclip:<NEW_TAG>
docker cp _tmp:/app/server/dist/index.js /tmp/upstream-new-index.js
docker rm _tmp
diff -u /opt/arty-cos/infra/paperclip-patches/index.js.upstream /tmp/upstream-new-index.js

# 3. If the diff is non-empty:
#    - read it, decide if our 1-line patch still slots in cleanly
#    - copy /tmp/upstream-new-index.js to ./index.js.upstream
#    - re-apply the 1-line patch (see "Patch" section below)
#    - update UPSTREAM-SHA.txt with new sha256
#    - test
```

## Files

- `index.js.upstream` — pristine upstream copy (sha256 in `UPSTREAM-SHA.txt`)
- `index.js` — patched copy that gets bind-mounted into the container
- `UPSTREAM-SHA.txt` — sha256 of the upstream version we patched against
- `README.md` — this file

## Patch (re-applicable to fresh upstream)

```python
old = "    process.env.PAPERCLIP_RUNTIME_API_URL = runtimeApiUrl;"
new = "    process.env.PAPERCLIP_RUNTIME_API_URL = process.env.PAPERCLIP_RUNTIME_API_URL?.trim() || runtimeApiUrl;"
src = open("index.js").read()
assert src.count(old) == 1, f"expected exactly 1 match, found {src.count(old)}"
open("index.js", "w").write(src.replace(old, new))
```

## Compose wiring

`infra/docker-compose.yml` paperclip service:

```yaml
volumes:
  - paperclip_data:/paperclip
  - /opt/arty-cos/skills:/skills:ro
  - /opt/arty-cos/vault:/vault
  - ./paperclip-patches/index.js:/app/server/dist/index.js:ro   # ← THIS PATCH
environment:
  ...
  PAPERCLIP_RUNTIME_API_URL: http://paperclip:3100              # ← env to be respected by patch
```
