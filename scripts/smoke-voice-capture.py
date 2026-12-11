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
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SPOKEN_NOTE = "明天下午三点，提醒我提交蓝天计划的预算报告。"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def get_json(url: str, *, timeout: float = 5) -> dict[str, object]:
    with urlopen(url, timeout=timeout) as response:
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


def wait_for_transcription(page) -> str:
    deadline = time.monotonic() + 300
    last_report = 0.0
    status = ""
    while time.monotonic() < deadline:
        status = page.locator("#status").inner_text()
        if "转写完成" in status:
            return status
        if not page.locator("#transcribe").is_disabled():
            raise RuntimeError(f"上传或转写失败，页面状态：{status or '无错误详情'}")
        elapsed = time.monotonic() - (deadline - 300)
        if elapsed - last_report >= 15:
            print(f"转写仍在处理中，页面状态：{status}", flush=True)
            last_report = elapsed
        time.sleep(1)
    raise TimeoutError(f"等待转写超过 5 分钟，页面状态：{status or '无状态信息'}")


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
        print("已生成中文语音样本。", flush=True)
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
            print("本地服务已启动，正在打开浏览器。", flush=True)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"],
                )
                try:
                    page = browser.new_page()
                    page.set_default_timeout(30_000)
                    print("正在打开首页。", flush=True)
                    page.goto(base_url + "/")
                    print("首页已打开，正在进入语音备忘页。", flush=True)
                    assert page.get_by_role("link", name="语音备忘").count() == 1
                    page.get_by_role("link", name="语音备忘").click()
                    print("语音备忘页已打开，正在选择音频文件。", flush=True)
                    page.locator("#audio-file").set_input_files(str(audio_path))
                    print("音频文件已选择，正在开始上传和转写。", flush=True)
                    page.get_by_role("button", name="上传并转写").click()
                    print("音频已上传，等待本机模型完成转写。", flush=True)
                    wait_for_transcription(page)

                    transcript = page.locator("#transcript").input_value().strip()
                    assert transcript, "真实语音转写结果为空"
                    assert page.locator("#preview").is_visible(), "转写预览没有显示"
                    assert page.locator("#audio-preview").get_attribute("src"), "预览没有关联上传音频"
                    print("转写预览已显示，正在确认保存为记忆。", flush=True)
                    edited_transcript = transcript + "\n补充：青禾计划的确认检索词。"
                    page.locator("#transcript").fill(edited_transcript)
                    page.locator("#title").fill("语音备忘冒烟检查")
                    page.locator("#tags").fill("语音备忘冒烟")
                    page.get_by_role("button", name="确认保存为记忆").click()
                    page.wait_for_function(
                        "document.querySelector('#status a[href^=\"/records/\"]')"
                    )

                    detail_path = page.locator("#status a").get_attribute("href")
                    assert detail_path is not None
                    memory_id = detail_path.removeprefix("/records/")
                    page.locator("#status a").click()
                    page.wait_for_url("**" + detail_path)
                    detail_text = page.locator("body").inner_text()
                    assert "语音备忘冒烟检查" in detail_text
                    assert edited_transcript in "\n".join(page.locator("pre").all_text_contents())

                    audio = page.locator("audio[controls]")
                    assert audio.count() == 1, "记忆详情没有语音播放器"
                    playback_path = audio.get_attribute("src")
                    assert playback_path and playback_path.startswith("/voice-audio/")
                    playback_state = audio.evaluate(
                        """async element => {
                          await element.play();
                          await new Promise(resolve => {
                            if (element.currentTime > 0) return resolve();
                            element.addEventListener('timeupdate', resolve, { once: true });
                            setTimeout(resolve, 5000);
                          });
                          return { currentTime: element.currentTime, paused: element.paused };
                        }"""
                    )
                    assert not playback_state["paused"] and playback_state["currentTime"] > 0, (
                        "浏览器没有实际播放保存的语音"
                    )
                    with urlopen(base_url + playback_path, timeout=10) as response:
                        playback = response.read()
                    assert playback == audio_bytes, "详情播放器的音频与上传 WAV 不一致"
                    audio.evaluate("element => element.pause()")

                    page.goto(base_url + "/")
                    page.locator('#search input[name="q"]').fill(transcript)
                    page.locator('#search button').click()
                    matching = page.locator("#results article.card").filter(
                        has_text="语音备忘冒烟检查"
                    )
                    assert matching.count() == 1, "使用转写文本搜索不到刚保存的语音记忆"
                    source_link = matching.get_by_role("link", name="打开来源记录")
                    assert source_link.get_attribute("href") == detail_path

                    page.locator('#search input[name="q"]').fill("")
                    page.locator('#search input[name="tag"]').fill("语音备忘冒烟")
                    page.locator('#search button').click()
                    tagged = page.locator("#results article.card").filter(
                        has_text="语音备忘冒烟检查"
                    )
                    assert tagged.count() == 1, "按标签筛选找不到刚保存的语音记忆"
                    assert memory_id in tagged.get_by_role(
                        "link", name="打开来源记录"
                    ).get_attribute("href")
                finally:
                    browser.close()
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
