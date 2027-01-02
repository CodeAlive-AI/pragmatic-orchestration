# Executors never get API keys from the launching shell (2026-12-31: one printed
# a key into its test output). Every backend that porch runs signs in with its own
# stored login. This is protection against accidental printing, not a barrier: a
# full-access worker can still read the user's files.
porch_scrub_env() {
    local name
    for name in $(compgen -e); do
        case "$name" in
            *_KEY|*_TOKEN|*_SECRET|*_PASSWORD|AWS_BEARER_TOKEN*) unset "$name" ;;
        esac
    done
    # Codex and Devin start interactive shells that read the keys again from the
    # user's startup files; lib/zdotdir reads those files and drops them again.
    if [[ "${ZDOTDIR:-}" != "$1/zdotdir" ]]; then
        export PORCH_ORIG_ZDOTDIR="${ZDOTDIR:-$HOME}"
        export ZDOTDIR="$1/zdotdir"
    fi
}

# vercel/* models sign in with a login stored in OpenCode, because the shell's
# AI_GATEWAY_API_KEY is dropped above. Ask OpenCode itself: version 2 keeps
# logins in its database, version 1 in auth.json. Setup and repair:
# references/vercel-token-pass.md.
porch_refuse_keyless() {
    local lib=$1 py
    shift
    py=$(command -v python3 || command -v python) || return 0
    PYTHONPATH="$lib" "$py" - "$@" <<'PY'
import os, subprocess, sys
from backend_contract import get_agent

args = sys.argv[1:]
models = []
for flag, value in zip(args, args[1:]):
    if flag == "--model":
        models.append((value, value))
    elif flag in ("-a", "--agent", "--researcher"):
        try:
            models.append((value, str(get_agent(value).get("model") or "")))
        except (KeyError, OSError, ValueError):
            pass  # the command itself reports an unknown profile
refused = [name for name, model in models if model.startswith("vercel/")]
if refused:
    binary = os.environ.get("PORCH_BIN_OPENCODE", "opencode")
    try:
        listed = subprocess.run([binary, "auth", "list"], stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        sys.exit(0)  # no answer is not a missing login: the backend reports its own error
    # A row that names the variable is the shell's key, which the worker will not get.
    stored = any("vercel ai gateway" in row.lower() and "AI_GATEWAY_API_KEY" not in row
                 for row in listed.stdout.splitlines())
    if listed.returncode == 0 and not stored:
        print(f"Error: {refused[0]}: OpenCode has no stored Vercel login, and porch drops AI_GATEWAY_API_KEY "
              "from the shell. Run `opencode auth login vercel`, or use another profile. "
              "Setup: references/vercel-token-pass.md.", file=sys.stderr)
        sys.exit(4)
PY
}
