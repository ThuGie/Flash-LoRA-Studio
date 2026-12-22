"""Exercise the playback and Vulkan settings without starting a GPU worker."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import server
import vulkan

URL = "http://127.0.0.1:7867"
HEADERS = {"X-Studio": "local"}
SONG = dict(caption="Folk", lyrics="[Verse]\nInto the harbor", duration=40, scale=1, seed=13,
            sampler="midpoint", steps=16, temperature=1, top_k=50, top_p=.9, penalty=1,
            window=32, abc=False)

with TemporaryDirectory() as directory:
    root = Path(directory)
    (root / "logs").mkdir()
    with patch.multiple(server, R=root, Q=root/"queue.json", active=lambda: {}), \
         patch.object(server.shutil, "disk_usage", return_value=SimpleNamespace(free=100*2**30)):
        with TestClient(server.app, base_url=URL) as client:
            response = client.post("/render", headers=HEADERS, json=SONG)
            assert response.status_code == 200, response.text
            default = server.read(root/"logs"/response.json()["request"])
            assert not default["live_audio"] and not default["vulkan_fp16"]
            assert default["plan_caption"] == "" and not default["plan_caption_prompt"]
            plan = client.post("/render", headers=HEADERS, json=dict(
                SONG, plan_caption="  Low alto and fiddle.  ", plan_caption_prompt=True, vulkan_fp16=True))
            assert plan.status_code == 200, plan.text
            saved_plan = server.read(root/"logs"/plan.json()["request"])
            assert saved_plan["plan_caption"] == "Low alto and fiddle."
            assert saved_plan["plan_caption_prompt"] and saved_plan["vulkan_fp16"]
            for invalid in (
                dict(plan_caption="N/A"),
                dict(plan_caption="Folk </think>"),
                dict(plan_caption_prompt=True),
                dict(plan_caption="x"*2048, lyrics="y"*2040, plan_caption_prompt=True),
                dict(plan_caption="Low alto", lm_base="king-balance"),
            ):
                assert client.post("/render", headers=HEADERS, json=dict(SONG, **invalid)).status_code == 400

            response = client.post("/render", headers=HEADERS, json=dict(
                SONG, live_audio=True, vulkan_fp16=True, audio_memory_gib=6))
            assert response.status_code == 200, response.text
            request = response.json()["request"]
            config = server.read(root/"logs"/request)
            assert config["live_audio"] and config["vulkan_fp16"] and config["audio_memory_gib"] == 6
            assert client.post("/render", headers=HEADERS, json=dict(SONG, audio_memory_gib=2)).status_code == 422
            name = Path(request).stem
            queue = server.queue_state()
            queue["running"] = queue["pending"].pop()
            server.save(server.Q, queue)
            source = root/"output/samples"/("studio-"+name[-10:])/"fixture"/"audio.f32"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"12345678abcdefgh")
            with patch.object(server, "active", return_value={"name": name}):
                assert client.get("/live-audio").json()["status"] == "waiting"
                response = client.get("/live-audio", params={"request": request, "offset": 1})
                assert response.content == b"abcdefgh" and response.headers["cache-control"] == "no-store"
                assert client.get("/live-audio", params={"request": "another-job"}).json()["status"] == "idle"
                config["audio_route"] = "yue2"
                server.save(root/"logs"/request, config)
                assert client.get("/live-audio").json()["status"] == "fallback"
            assert client.get("/live-audio").json()["status"] == "idle"

    install = root/"vulkan"
    assert not vulkan.ready(install)
    for path in (install/"bin/acemusic-lm.exe", install/"gguf/lm.gguf",
                 vulkan.converter(install)/"gguf-py/gguf/__init__.py"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (install/"ready").write_text("wrong revision", encoding="utf8")
    assert not vulkan.ready(install)
    (install/"ready").write_text(vulkan.REV, encoding="utf8")
    assert vulkan.ready(install)
    assert vulkan.settings_allowed("flash", "flash", "My-DiT")
    assert not vulkan.settings_allowed("flash", "king-balance", "")
    assert not vulkan.settings_allowed("both", "flash", "")
    assert not vulkan.settings_allowed("flash", "flash", "@lvw")
    assert not vulkan.settings_allowed("flash", "flash", "", score=True)
    assert not vulkan.settings_allowed("flash", "flash", "", retake=True)
    assert not vulkan.settings_allowed("flash", "flash", "", codes=True)
    args = ["generate", "--models", "models", "--lm-backend", "transformers", "--staged"]
    with patch.dict(vulkan.os.environ), patch.object(vulkan, "RUNTIME", install), \
         patch.object(vulkan, "converter", return_value=vulkan.converter(install)):
        vulkan.configure(args, root/"merged-test")
    assert args[args.index("--lm-backend")+1] == "cpp" and "--staged" in args
    assert Path(args[args.index("--dit")+1]).name == "dit"
print("Playback and optional Vulkan settings passed")
