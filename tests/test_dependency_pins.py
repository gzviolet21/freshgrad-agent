"""Guards that keep the pinned dependency files in step with requirements.txt."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _top_level_requirements() -> set[str]:
    names = set()
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.add(_norm(re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0]))
    return names


def _locked() -> dict[str, str]:
    pins = {}
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s\\]+)", line)
        if m:
            pins[_norm(m.group(1))] = m.group(2)
    return pins


def test_every_requirement_is_pinned_in_lock() -> None:
    missing = _top_level_requirements() - set(_locked())
    assert not missing, f"Regenerate requirements.lock (see Dockerfile): missing {sorted(missing)}"


def test_lock_lines_are_exact_and_hashed() -> None:
    text = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    assert _locked(), "requirements.lock has no pins"
    assert "--hash=sha256:" in text
    assert ">=" not in "".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def test_dockerfile_installs_from_lock() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--require-hashes -r requirements.lock" in dockerfile


def test_baileys_is_pinned_with_lockfile() -> None:
    pkg = json.loads((ROOT / "deploy/wa-baileys/package.json").read_text(encoding="utf-8"))
    version = pkg["dependencies"]["@whiskeysockets/baileys"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"Baileys must be an exact version, got {version!r}"
    lock = json.loads((ROOT / "deploy/wa-baileys/package-lock.json").read_text(encoding="utf-8"))
    assert lock["packages"]["node_modules/@whiskeysockets/baileys"]["version"] == version
    assert "npm ci" in (ROOT / "deploy/wa-baileys/Dockerfile").read_text(encoding="utf-8")


def test_wa_bridge_does_not_receive_whole_env() -> None:
    compose = (ROOT / "deploy/gcp/docker-compose.baileys.yml").read_text(encoding="utf-8")
    assert "env_file" not in compose
    assert "WA_BRIDGE_SECRET=${WA_BRIDGE_SECRET:?" in compose
