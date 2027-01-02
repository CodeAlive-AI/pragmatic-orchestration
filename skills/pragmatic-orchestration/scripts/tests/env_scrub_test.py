"""Executors get no API keys from the launching shell (lib/scrub_env.sh)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
PROBE = "env | cut -d= -f1"


@unittest.skipUnless(shutil.which("bash") and shutil.which("zsh") and os.name != "nt", "needs bash and zsh")
class ScrubEnvTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / ".zshrc").write_text("export LATE_API_KEY=made-up\nexport FROM_RC=1\n")
        (self.home / ".zshenv").write_text("export EARLY_TOKEN=made-up\nexport PATH=$PATH:/from/zshenv\n")
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "MY_API_KEY": "made-up", "KEEP": "1"}

    def names(self, script):
        out = subprocess.run(["bash", "-c", script], env=self.env, capture_output=True, text=True, check=True)
        return set(out.stdout.split())

    def scrubbed(self, command):
        lib = SCRIPTS / "lib"
        return self.names(f'source "{lib}/scrub_env.sh"; porch_scrub_env "{lib}"; {command}')

    def test_inherited_keys_are_dropped(self):
        names = self.scrubbed(PROBE)
        self.assertNotIn("MY_API_KEY", names)
        self.assertIn("KEEP", names)

    def test_shells_that_read_startup_files_again_drop_them_too(self):
        names = self.scrubbed(f"zsh -ic '{PROBE}'")
        self.assertFalse({"LATE_API_KEY", "EARLY_TOKEN", "MY_API_KEY"} & names)
        self.assertIn("FROM_RC", names)

    def test_path_and_history_stay_the_users(self):
        out = self.scrubbed("zsh -ic 'print -r -- $PATH; print -r -- $HISTFILE'")
        self.assertTrue(any(part.endswith("/from/zshenv") for part in out))
        self.assertFalse(any("zdotdir" in part for part in out))

    def refused(self, listing, code=0):
        """What the launch check says when `opencode auth list` prints this."""
        fake = self.home / "opencode"
        fake.write_text(f"#!/bin/sh\n[ \"$1 $2\" = 'auth list' ] || exit 9\ncat <<'EOF'\n{listing}\nEOF\nexit {code}\n")
        fake.chmod(0o755)
        lib = SCRIPTS / "lib"
        return subprocess.run(
            ["bash", "-c", f'source "{lib}/scrub_env.sh"; porch_refuse_keyless "{lib}" -a opencode-vercel'],
            env={**self.env, "PORCH_BIN_OPENCODE": str(fake)}, capture_output=True, text=True)

    def test_only_the_shells_vercel_key_is_refused_with_the_way_out(self):
        row = "Vercel AI Gateway  AI_GATEWAY_API_KEY          environment"
        for listing in (row, "xAI                OAuth                       stored", ""):
            result = self.refused(listing)
            self.assertEqual(result.returncode, 4, listing)
            self.assertIn("opencode auth login vercel", result.stderr)

    def test_a_stored_vercel_login_passes_beside_the_shells_key(self):
        result = self.refused("Vercel AI Gateway  Token Pass                  stored\n"
                              "Vercel AI Gateway  AI_GATEWAY_API_KEY          environment")
        self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_an_opencode_that_cannot_answer_is_not_a_missing_login(self):
        self.assertEqual(self.refused("error", code=1).returncode, 0)

    def test_porch_refuses_before_it_starts_a_worker(self):
        self.refused("")
        result = subprocess.run([str(SCRIPTS / "porch"), "delegate", "-a", "opencode-vercel", "task"],
                                env={**self.env, "PORCH_BIN_OPENCODE": str(self.home / "opencode")},
                                capture_output=True, text=True, cwd=self.home)
        self.assertEqual(result.returncode, 4, result.stderr)


if __name__ == "__main__":
    unittest.main()
