"""Exercise voice transcription, memory saving, search, and audio playback in a real server."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SPOKEN_NOTE = "明天下午三点，提醒我提交蓝天计划的预算报告。"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def get_json(url: str, *, timeout: float = 5) -> dict[str, object]:
    with urlopen(url, timeout=timeout) as response:
        return json.load(response)


def post_json(url: str, payload: dict[str, object]) -> dict[str, object]:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def wait_for_server(process: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"memory-hub serve 提前退出，返回码为 {process.returncode}")
        try:
            get_json(base_url + "/api/search", timeout=1)
            return
        except (URLError, TimeoutError, OSError, json.JSONDecodeError):
            time.sleep(0.1)
    raise RuntimeError("等待 memory-hub serve 启动超时")


def multipart_audio_request(url: str, audio_path: Path) -> Request:
    boundary = "----MemoryHubVoiceCaptureBoundary"
    content = audio_path.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="audio"; filename="{audio_path.name}"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    ).encode("ascii") + content + f"\r\n--{boundary}--\r\n".encode("ascii")
    return Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )


def main() -> None:
    espeak = shutil.which("espeak-ng")
    if espeak is None:
        raise RuntimeError("需要安装 espeak-ng 才能生成本地中文语音样本")

    with TemporaryDirectory(prefix="memory-hub-voice-capture-") as directory:
        temporary = Path(directory)
        database = temporary / "voice-capture.sqlite3"
        audio_path = temporary / "sample.wav"
        server_log = (temporary / "server.log").open("wb")
        subprocess.run(
            [espeak, "-v", "zh", "-s", "135", "-w", str(audio_path), SPOKEN_NOTE],
            check=True,
        )
        audio_bytes = audio_path.read_bytes()
        assert audio_bytes.startswith(b"RIFF") and audio_bytes[8:12] == b"WAVE"

        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        environment = os.environ.copy()
        environment["MEMORY_HUB_DB"] = str(database)
        environment.setdefault("MEMORY_HUB_WHISPER_MODEL", "tiny")
        existing_pythonpath = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(ROOT / "src"), existing_pythonpath])
        )
        server = subprocess.Popen(
            [sys.executable, "-m", "memory_hub", "serve", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            env=environment,
            stdout=server_log,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_for_server(server, base_url)
            with urlopen(base_url + "/", timeout=5) as response:
                home_html = response.read().decode("utf-8")
            assert 'href="/voice-capture"' in home_html, "首页没有语音备忘入口"
            with urlopen(base_url + "/voice-capture", timeout=5) as response:
                capture_html = response.read().decode("utf-8")
            assert 'id="audio-file"' in capture_html and 'id="transcript"' in capture_html
            assert 'id="save-form"' in capture_html, "语音备忘页缺少确认保存表单"
            try:
                with urlopen(
                    multipart_audio_request(base_url + "/api/voice-capture/transcribe", audio_path),
                    timeout=600,
                ) as response:
                    preview = json.load(response)
            except HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"上传转写失败（HTTP {error.code}）：{detail}") from error

            transcript = str(preview["transcript"]).strip()
            audio_name = str(preview["audio_name"])
            assert transcript, "真实语音转写结果为空"
            edited_transcript = transcript + "\n补充：青禾计划的确认检索词。"
            saved = post_json(
                base_url + "/api/voice-capture/save",
                {
                    "audio_name": audio_name,
                    "transcript": edited_transcript,
                    "title": "语音备忘冒烟检查",
                    "tags": ["语音备忘冒烟"],
                },
            )
            memory_id = str(saved["id"])
            assert edited_transcript in str(saved["content"])
            assert "语音备忘冒烟" in saved["tags"]

            query = urlencode({"q": transcript, "tag": "语音备忘冒烟"})
            search = get_json(base_url + "/api/search?" + query)
            assert any(str(item["id"]) == memory_id for item in search["results"])

            detail = urlopen(base_url + f"/records/{quote(memory_id, safe='')}", timeout=5)
            with detail:
                detail_html = detail.read().decode("utf-8")
            playback_path = "/voice-audio/" + quote(audio_name, safe="")
            assert playback_path in detail_html

            with urlopen(base_url + playback_path, timeout=10) as response:
                playback = response.read()
            assert playback == audio_bytes, "音频回放内容与上传的 WAV 不一致"
            print("语音记忆真实流程通过：转写、编辑保存、标签搜索、详情回放。")
        except Exception as error:
            server_log.flush()
            log = (temporary / "server.log").read_text(encoding="utf-8", errors="replace")
            if log:
                raise RuntimeError(f"语音记忆冒烟检查失败：{error}\n服务日志：\n{log}") from error
            raise
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
            server_log.close()


if __name__ == "__main__":
    main()
