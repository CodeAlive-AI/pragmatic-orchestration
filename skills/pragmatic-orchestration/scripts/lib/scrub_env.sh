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

# vercel/* models sign in only with AI_GATEWAY_API_KEY unless OpenCode has a
# stored Vercel login: say so at once instead of failing at sign-in.
porch_refuse_keyless() {
    local lib=$1 py
    shift
    py=$(command -v python3 || command -v python) || return 0
    PYTHONPATH="$lib" "$py" - "$@" <<'PY'
import json, os, sys
from pathlib import Path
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
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    try:
        logins = json.loads((Path(data) / "opencode" / "auth.json").read_text())
    except (OSError, ValueError):
        logins = {}
    if "vercel" not in logins:
        print(f"Error: {refused[0]} needs AI_GATEWAY_API_KEY, and porch gives executors no keys "
              "from the shell. Use another profile, or store a Vercel login with `opencode auth login`.",
              file=sys.stderr)
        sys.exit(4)
PY
}
