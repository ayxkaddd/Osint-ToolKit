"""Command-line tools modules use: installing the Go ones (Settings) and finding GitFive (setup)."""
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from utils.config import get_setting

logger = logging.getLogger(__name__)

GO_INSTALL_TIMEOUT = 600
GITFIVE_IMPORT_CHECK = "import trio, git, imagehash"
# {setting that names the tool: (the command used when it isn't set, the program's name, its package)}
GO_TOOLS = {
    "SUBFINDER_PATH": ("subfinder", "subfinder", "github.com/projectdiscovery/subfinder/v2/cmd/subfinder@latest"),
    "HTTPX_PATH": ("httpx-toolkit", "httpx", "github.com/projectdiscovery/httpx/cmd/httpx@latest"),
}


def tool_missing(setting: str) -> bool:
    """The program a setting names (or its usual command) isn't on this computer."""
    return shutil.which(get_setting(setting) or GO_TOOLS[setting][0]) is None


def _go_bin() -> Path:
    """Where ``go install`` puts programs."""
    answer = subprocess.run(["go", "env", "GOBIN", "GOPATH"], capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=20)
    gobin, gopath, *_ = [line.strip() for line in answer.stdout.splitlines()] + ["", ""]
    return Path(gobin) if gobin else Path(gopath.split(os.pathsep)[0] or Path.home() / "go") / "bin"


def install_go_tool(setting: str) -> dict[str, Any]:
    """{success, message, path}: installs the tool with Go. The path is Go's own: a program of
    the same name may come first on PATH (Python's httpx has a command called httpx too)."""
    _, name, package = GO_TOOLS[setting]
    if not shutil.which("go"):
        return {"success": False, "message": "Go is not installed: get it from https://go.dev/dl"}
    try:
        process = subprocess.run(["go", "install", package], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace", timeout=GO_INSTALL_TIMEOUT)
        if process.returncode != 0:
            logger.warning("go install %s failed: %s", package, process.stdout)
            last = next((line.strip() for line in reversed(process.stdout.splitlines()) if line.strip()), "")
            return {"success": False, "message": f"Go could not install {name}: {last or f'exit code {process.returncode}'}"}
        path = shutil.which(str(_go_bin() / name))
    except subprocess.TimeoutExpired:
        return {"success": False,
                "message": f"Installing {name} took longer than {GO_INSTALL_TIMEOUT // 60} minutes and was stopped"}
    except (OSError, subprocess.SubprocessError):
        logger.exception("Installing %s failed", name)
        return {"success": False, "message": f"Could not install {name} (details in the server log)"}
    if not path:
        return {"success": False, "message": f"Go installed {name}, but it was not found where Go puts programs"}
    return {"success": True, "message": f"Installed {name}", "path": path}


def check_gitfive_detailed() -> dict[str, Any]:
    """Check GitFive installation with detailed information"""
    possible_paths = [
        Path("../GitFive"),
        Path.home() / "GitFive",
        Path("/opt/GitFive"),
    ]

    for path in possible_paths:
        if path.exists():
            venv_python = path / "venv" / "bin" / "python"
            main_script = path / "main.py"

            has_venv = venv_python.exists()
            has_script = main_script.exists()

            requirements_met = False
            if has_venv and has_script:
                try:
                    # Packages from GitFive's own requirements.txt (trio, GitPython, imagehash)
                    result = subprocess.run(
                        [str(venv_python), "-c", GITFIVE_IMPORT_CHECK],
                        capture_output=True,
                        timeout=5
                    )
                    requirements_met = result.returncode == 0
                except (OSError, subprocess.SubprocessError):
                    pass

            return {
                "installed": has_venv and has_script,
                "path": str(path.absolute()),
                "venv_path": str(venv_python.absolute()) if has_venv else None,
                "script_path": str(main_script) if has_script else None,
                "requirements_met": requirements_met,
                "status": "ready" if (has_venv and has_script and requirements_met) else "incomplete"
            }

    return {
        "installed": False,
        "path": None,
        "venv_path": None,
        "script_path": None,
        "requirements_met": False,
        "status": "not_found"
    }


def gitfive_settings() -> dict[str, Optional[str]]:
    """The settings of a GitFive that is ready to use on this computer, unless they are set."""
    if get_setting("GITFIVE_SCRIPT_PATH"):
        return {}
    found = check_gitfive_detailed()
    if found["status"] != "ready":
        return {}
    return {"GITFIVE_VENV_PATH": found["venv_path"], "GITFIVE_SCRIPT_PATH": str(Path(found["script_path"]).absolute())}
