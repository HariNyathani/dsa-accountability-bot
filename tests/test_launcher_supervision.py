"""Exercise the real CLI and Uvicorn on loopback without Discord or a database."""
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def launch(tmp_path):
    # Copy only the launcher and runtime status. No project .env or live clients.
    shutil.copy(ROOT / "main.py", tmp_path)
    api = tmp_path / "api"
    api.mkdir()
    (api / "__init__.py").touch()
    shutil.copy(ROOT / "api/runtime_status.py", api)
    (tmp_path / "config.py").write_text("DISCORD_BOT_TOKEN = 'fixture'\n")
    (api / "app.py").write_text("""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from api.runtime_status import snapshot

@asynccontextmanager
async def lifespan(app):
    Path('starting').touch()
    if Path('fail').exists():
        raise RuntimeError('fixture startup failure')
    while Path('hold').exists():
        await asyncio.sleep(.02)
    yield
    Path('api-stopped').touch()

def create_app():
    app = FastAPI(lifespan=lifespan)
    @app.get('/health')
    async def health():
        return snapshot()
    return app
""")
    (tmp_path / "bot.py").write_text("""
import asyncio
from pathlib import Path
from api.runtime_status import set_bot_ready

class Bot:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        Path('bot-stopped').touch()

    async def start(self, token):
        set_bot_ready(True)
        Path('connected').touch()
        while not Path('exit-bot').exists():
            await asyncio.sleep(.02)

bot = Bot()
def main():
    Path('standalone').touch()
""")
    # Let Uvicorn return normally after startup, without signalling the parent.
    (tmp_path / "runner.py").write_text("""
import uvicorn
from pathlib import Path
import main
original = uvicorn.Server.on_tick
async def tick(self, counter):
    if Path('exit-api').exists():
        return True
    return await original(self, counter)
uvicorn.Server.on_tick = tick
main.main()
""")
    children = []

    def start(*args, port=None):
        if port is None:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, "runner.py", "--host", "127.0.0.1", "--port", str(port), *args],
            cwd=tmp_path, env={"PATH": os.environ["PATH"]},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        children.append(process)
        return process, port

    yield start
    for child in children:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=5)


def wait_for(process, path):
    deadline = time.monotonic() + 10
    while not path.exists():
        assert process.poll() is None, process.stdout.read()
        assert time.monotonic() < deadline, path
        time.sleep(.03)


def health(port):
    conn = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        assert response.status == 200
        return response.read()
    finally:
        conn.close()


@pytest.mark.parametrize("failure", ["lifespan", "bind"])
def test_startup_failure_never_launches_bot(launch, tmp_path, failure):
    with socket.socket() as sock:
        if failure == "bind":
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            process, _ = launch(port=sock.getsockname()[1])
        else:
            (tmp_path / "fail").touch()
            process, _ = launch()
        assert process.wait(timeout=10) != 0
        assert "API failed to become ready" in process.stdout.read()
        assert not (tmp_path / "connected").exists()


@pytest.mark.parametrize("component", ["api", "bot"])
def test_unexpected_return_stops_peer_and_fails_process(launch, tmp_path, component):
    process, port = launch()
    wait_for(process, tmp_path / "connected")
    assert b'connected' in health(port)
    (tmp_path / f"exit-{component}").touch()
    assert process.wait(timeout=10) != 0
    assert "exited unexpectedly" in process.stdout.read()
    assert (tmp_path / "api-stopped").exists()
    assert (tmp_path / "bot-stopped").exists()


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_clean_shutdown_after_readiness(launch, tmp_path, sig):
    hold = tmp_path / "hold"
    hold.touch()
    process, port = launch()
    wait_for(process, tmp_path / "starting")
    assert not (tmp_path / "connected").exists()
    hold.unlink()
    wait_for(process, tmp_path / "connected")
    assert b'connected' in health(port)
    process.send_signal(sig)
    assert process.wait(timeout=10) == 0, process.stdout.read()
    assert (tmp_path / "bot-stopped").exists()
    assert (tmp_path / "api-stopped").exists()


def test_standalone_modes(launch, tmp_path):
    bot, _ = launch("--bot")
    assert bot.wait(timeout=10) == 0
    assert (tmp_path / "standalone").exists()
    assert not (tmp_path / "starting").exists()
    api, _ = launch("--api")
    wait_for(api, tmp_path / "starting")
    (tmp_path / "exit-api").touch()
    assert api.wait(timeout=10) == 0, api.stdout.read()
    assert (tmp_path / "api-stopped").exists()
    assert not (tmp_path / "connected").exists()
