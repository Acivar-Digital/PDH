"""Unit tests for guard.rules.async_blocking (synchronous blocking calls in async functions)."""

from __future__ import annotations

from pathlib import Path

from guard.rules.async_blocking import (
    check_async_blocking,
    scan_source,
)
from guard.rules.base import DiagnosticFinding


def _assert_basic_identity(finding: DiagnosticFinding, symbol: str) -> None:
    assert finding.rule_id == "ASYNC_BLOCKING"
    assert finding.symbol == symbol


def _assert_finding_guidance(
    finding: DiagnosticFinding,
    symbol: str,
    fn_name: str,
) -> None:
    assert symbol in finding.what
    assert fn_name in finding.what
    assert "freeze the asyncio event loop" in finding.why
    assert "await asyncio.sleep" in finding.how


def _assert_finding_identity(
    finding: DiagnosticFinding,
    symbol: str,
    fn_name: str,
) -> None:
    _assert_basic_identity(finding, symbol)
    _assert_finding_guidance(finding, symbol, fn_name)


def _assert_finding_format(formatted: str, symbol: str) -> None:
    assert f"[ASYNC_BLOCKING] {symbol}" in formatted
    assert "• WHAT:" in formatted
    assert "• WHY:" in formatted
    assert "• HOW:" in formatted


def test_time_sleep_in_async_def() -> None:
    """Verify time.sleep inside async def triggers ASYNC_BLOCKING."""
    code = """
import time

async def fetch_user() -> None:
    time.sleep(1)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "time.sleep", "fetch_user")
    assert findings[0].code_snippet == "time.sleep(1)"
    _assert_finding_format(findings[0].format_diagnostic(), "time.sleep")


def test_imported_sleep_in_async_def() -> None:
    """Verify from time import sleep inside async def is resolved and detected."""
    code = """
from time import sleep

async def fetch_data() -> None:
    sleep(0.5)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "sleep", "fetch_data")


def test_requests_get_in_async_def() -> None:
    """Verify requests.get inside async def triggers ASYNC_BLOCKING."""
    code = """
import requests

async def call_api() -> None:
    requests.get("https://api.example.com")
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "requests.get", "call_api")
    assert "httpx.AsyncClient" in findings[0].how


def test_aliased_requests_in_async_def() -> None:
    """Verify aliased requests import (import requests as req) is detected."""
    code = """
import requests as req

async def post_payload() -> None:
    req.post("https://api.example.com", json={})
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "req.post", "post_payload")


def test_subprocess_run_in_async_def() -> None:
    """Verify subprocess.run and Popen inside async def trigger ASYNC_BLOCKING."""
    code = """
import subprocess

async def run_worker() -> None:
    subprocess.run(["ls", "-la"])
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "subprocess.run", "run_worker")
    assert "asyncio.to_thread" in findings[0].how


def test_os_system_in_async_def() -> None:
    """Verify os.system inside async def triggers ASYNC_BLOCKING."""
    code = """
import os

async def execute_cmd() -> None:
    os.system("echo hello")
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "os.system", "execute_cmd")


def test_urllib_request_urlopen_in_async_def() -> None:
    """Verify urllib.request.urlopen inside async def triggers ASYNC_BLOCKING."""
    code = """
import urllib.request

async def download() -> None:
    urllib.request.urlopen("https://example.com")
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 1
    _assert_finding_identity(findings[0], "urllib.request.urlopen", "download")


def test_asyncio_sleep_allowed() -> None:
    """Verify asyncio.sleep inside async def passes cleanly."""
    code = """
import asyncio

async def smooth_worker() -> None:
    await asyncio.sleep(1)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def test_blocking_call_in_sync_def_allowed() -> None:
    """Verify synchronous functions are permitted to make sync blocking calls."""
    code = """
import time

def sync_worker() -> None:
    time.sleep(1)
"""
    findings = scan_source(code, "test.py")
    assert len(findings) == 0


def _assert_dirty_res(dirty_res: list[str]) -> None:
    assert len(dirty_res) == 1
    assert isinstance(dirty_res[0], str)
    assert "[ASYNC_BLOCKING] time.sleep" in dirty_res[0]
    assert "• WHAT:" in dirty_res[0]


def _assert_dir_res(dir_res: list[str]) -> None:
    assert len(dir_res) == 1
    assert "[ASYNC_BLOCKING] time.sleep" in dir_res[0]


def test_check_async_blocking_file_and_dir(tmp_path: Path) -> None:
    """Verify check_async_blocking operates on single files and directories."""
    async_dir = tmp_path / "async_check"
    async_dir.mkdir(parents=True, exist_ok=True)

    clean_file = async_dir / "clean.py"
    clean_file.write_text("async def f() -> None: pass\n", encoding="utf-8")

    dirty_file = async_dir / "dirty.py"
    dirty_file.write_text("import time\nasync def f() -> None: time.sleep(1)\n", encoding="utf-8")

    assert len(check_async_blocking(clean_file)) == 0
    _assert_dirty_res(check_async_blocking(dirty_file))
    _assert_dir_res(check_async_blocking(async_dir))


def test_nonexistent_file_handling() -> None:
    """Verify check_async_blocking handles nonexistent files gracefully."""
    res = check_async_blocking("nonexistent_path_xyz.py")
    assert len(res) == 1
    assert "File not found" in res[0]


def test_syntax_error_handling() -> None:
    """Verify scan_source handles syntax errors gracefully without crashing."""
    findings = scan_source("def syntax_error( :::", "test.py")
    assert len(findings) == 0
