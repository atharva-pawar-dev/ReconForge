"""Secure interactive runner for ElevenLabs tutorial narration & full 30fps rebuild.

Security guarantees:
  - Reads ELEVENLABS_API_KEY from existing environment / Windows Registry / gitignored .env,
    or prompts interactively via masked `getpass.getpass()` (never echoed, never logged).
  - Never writes the key to disk, temporary files, gitignored files, command-line arguments,
    frontend assets, or exception tracebacks.
  - Passes the key strictly through the child process environment dictionary and clears it in `finally`.
"""

from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.elevenlabs_narrator import load_api_credentials  # noqa: E402


def obtain_masked_api_key(prompt_fn=getpass.getpass) -> str:
    """Resolve ELEVENLABS_API_KEY from env/registry or secure masked terminal prompt."""
    existing = load_api_credentials(REPO_ROOT).get("api_key")
    if existing:
        return existing

    if not sys.stdin or not sys.stdin.isatty():
        raise RuntimeError(
            "ELEVENLABS_API_KEY is not available in this process environment and stdin is non-interactive. "
            "Run `.\\.venv\\Scripts\\python.exe scripts\\run_tutorial_with_elevenlabs.py` directly in your "
            "Windows PowerShell or IDE terminal to enter the API key securely."
        )

    entered = prompt_fn("Enter ElevenLabs API key (input masked, stored in process memory only): ").strip()
    if not entered:
        raise RuntimeError("No ElevenLabs API key entered; aborting cleanly without making API calls.")
    return entered


def run_child_checked(cmd: list[str], cwd: Path, child_env: dict[str, str]) -> int:
    """Run subprocess passing API key only via environment dict without exposing secrets in errors."""
    res = subprocess.run(cmd, cwd=str(cwd), env=child_env)
    return res.returncode


def main(argv: list[str] | None = None, prompt_fn=getpass.getpass) -> int:
    parser = argparse.ArgumentParser(
        description="Securely run ElevenLabs verification, narration generation, 30fps video build, and frontend verification."
    )
    parser.add_argument("--check-only", action="store_true", help="Only run --check-elevenlabs without generating audio.")
    parser.add_argument("--resolution", choices=["720p", "1080p"], default="720p")
    parser.add_argument("--skip-frontend-tests", action="store_true")
    args = parser.parse_args(argv)

    py_exe = str(REPO_ROOT / ".venv" / "Scripts" / "python.exe")
    if not Path(py_exe).is_file():
        py_exe = sys.executable

    try:
        api_key = obtain_masked_api_key(prompt_fn=prompt_fn)
    except RuntimeError as exc:
        print(f"[BLOCKED — API KEY ENTRY REQUIRED] {exc}", file=sys.stderr)
        return 2

    child_env = os.environ.copy()
    child_env["ELEVENLABS_API_KEY"] = api_key
    del api_key

    try:
        print("[STEP 1/4] Verifying ElevenLabs account, voice selection, model, and credit quota...")
        check_rc = run_child_checked(
            [py_exe, str(REPO_ROOT / "scripts" / "build_tutorial_video.py"), "--check-elevenlabs"],
            REPO_ROOT,
            child_env,
        )
        if check_rc != 0:
            print("[ERROR] ElevenLabs account/quota verification failed.", file=sys.stderr)
            return check_rc

        if args.check_only:
            return 0

        print(f"[STEP 2/4] Generating ElevenLabs chapters, 1x 30fps video ({args.resolution}), and captions...")
        build_rc = run_child_checked(
            [
                py_exe,
                str(REPO_ROOT / "scripts" / "build_tutorial_video.py"),
                "--elevenlabs",
                "--resolution",
                args.resolution,
            ],
            REPO_ROOT,
            child_env,
        )
        if build_rc != 0:
            print("[ERROR] Tutorial generation/assembly failed; existing video backup preserved.", file=sys.stderr)
            return build_rc

        # Remove key before running non-ElevenLabs verification tests
        child_env.pop("ELEVENLABS_API_KEY", None)

        print("[STEP 3/4] Running tutorial builder unit tests...")
        py_test_rc = run_child_checked(
            [py_exe, "-m", "pytest", "backend/tests/unit/test_tutorial_builder.py"],
            REPO_ROOT,
            child_env,
        )
        if py_test_rc != 0:
            return py_test_rc

        if not args.skip_frontend_tests:
            print("[STEP 4/4] Running frontend typecheck, lint, vitest, build, and Playwright E2E...")
            node_dir = REPO_ROOT / ".release-tools" / "node-v24.24.0-win-x64"
            fe_env = child_env.copy()
            if node_dir.is_dir():
                fe_env["PATH"] = f"{node_dir};{fe_env.get('PATH', '')}"
            npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
            for script in ("typecheck", "lint", "test", "build", "e2e"):
                rc = run_child_checked([npm_cmd, "run", script], REPO_ROOT / "frontend", fe_env)
                if rc != 0:
                    print(f"[ERROR] Frontend check `npm run {script}` failed with code {rc}.", file=sys.stderr)
                    return rc

        print("[DONE] Complete ElevenLabs tutorial rebuild & verification succeeded.")
        return 0
    finally:
        child_env.pop("ELEVENLABS_API_KEY", None)
        os.environ.pop("ELEVENLABS_API_KEY", None)


if __name__ == "__main__":
    raise SystemExit(main())
