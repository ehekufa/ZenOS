import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/alpine/emit-build-log-annotations.py"


class AlpineBuildLogTests(unittest.TestCase):
    def test_emits_final_chunks_for_large_build_logs(self):
        log = "".join(f"chunk-{index:02d} " + ("x" * 3790) + "\n" for index in range(1, 8))
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "build.log"
            log_path.write_text(log)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(log_path), "--last-chunks", "2"],
                check=True,
                capture_output=True,
                text=True,
            )

        annotations = result.stdout.splitlines()
        self.assertEqual(len(annotations), 2)
        self.assertIn("chunk 6/", annotations[0])
        self.assertIn("chunk 7/", annotations[1])
        self.assertIn("chunk-07", annotations[1])

    def test_rejects_invalid_last_chunk_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "build.log"
            log_path.write_text("log")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(log_path), "--last-chunks", "-1"],
                capture_output=True,
                text=True,
            )

        self.assertEqual(result.returncode, 2)
        self.assertIn("--last-chunks cannot be negative", result.stderr)


if __name__ == "__main__":
    unittest.main()
