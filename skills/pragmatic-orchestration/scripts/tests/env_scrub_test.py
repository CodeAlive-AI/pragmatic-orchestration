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

    def test_keyless_vercel_profile_is_refused_at_once(self):
        result = subprocess.run([str(SCRIPTS / "porch"), "delegate", "-a", "opencode-vercel", "task"],
                                env=self.env, capture_output=True, text=True, cwd=self.home)
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("AI_GATEWAY_API_KEY", result.stderr)


if __name__ == "__main__":
    unittest.main()
