# Vercel Token Pass in OpenCode

Read this to set up, check or repair the `opencode-vercel*` profiles. Checked on
2027-01-02 with OpenCode 2.3.2 and Vercel CLI 68.

## How the sign-in works

- Porch drops every `*_KEY` variable before it starts a worker. `AI_GATEWAY_API_KEY`
  in `~/.zshrc` therefore never reaches OpenCode, and the worker needs a login
  **stored in OpenCode**.
- OpenCode 2 keeps logins in its database, not in `auth.json`. Ask it with
  `opencode auth list`; never read or edit its files.
- Use a key scoped to Token Pass. A standard key moves to paid AI Gateway credits
  when the allowance ends; a scoped key refuses instead.

## Set up

1. `opencode auth list` shows `Vercel AI Gateway … stored`: nothing to do. A row
   that ends in `environment` is the shell's key and does not count.
2. Create a scoped key. The team needs an active Token Pass, and the scope cannot
   be changed after creation:

   ```bash
   vercel ai-gateway api-keys create --name opencode-token-pass --token-pass
   ```

   This prints the key once. An agent must not let it reach its output: the user
   runs this step, or the agent passes the value on inside one process.
3. Store it. The command asks for the key and needs an interactive terminal:

   ```bash
   opencode auth login vercel
   ```

An agent without a terminal can feed `opencode auth import` on stdin a list with one
entry, `{"id", "integrationID": "vercel", "label", "active": true, "value": {"type":
"key", "key": …}}`, where `id` has the form of the existing ones (`cred_…`). Import
adds to the stored logins. `opencode auth export` prints every secret: run it only
where its output is captured and masked.

`vercel token-pass setup --agent opencode` is not enough by itself: it writes the key
in plain text into `opencode.json`, or into the shell's startup file, which Porch drops.

## Check

```bash
"$PORCH" review ask -a opencode-vercel-deepseek-v4.1-flash --assignment "Reply with exactly: READY"
vercel ai-gateway requests list -n 3 --json
```

The DeepSeek request must show `aiProvider: token-pass` and status 200. A request to
another model beside it with status 403 is OpenCode's own small model for titles; the
scoped key refuses it, the run is not affected and nothing is charged.

## When it fails

| What you see | Cause | What to do |
| --- | --- | --- |
| `OpenCode has no stored Vercel login` (exit 4) | no stored login | Set up, step 2 |
| `Missing Authorization header` | no login reached OpenCode | `opencode auth list`, then Set up |
| `429` | the 5-hour allowance is used up | take another profile; do not retry |
| `403` on the featured model | the monthly allowance is used up, or the model left Token Pass | another profile; check the [featured models](https://vercel.com/docs/ai-gateway/token-pass) |
| `401` | the key was deleted or expired | `opencode auth logout vercel`, then Set up |

Sources: [Token Pass](https://vercel.com/docs/ai-gateway/token-pass),
[coding agents](https://vercel.com/docs/ai-gateway/token-pass/coding-agents),
[`vercel token-pass`](https://vercel.com/docs/cli/token-pass).
