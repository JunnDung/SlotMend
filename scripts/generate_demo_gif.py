"""Generate a compact, looping animated demo GIF of SlotMend's core workflow using 100% synthetic data.

Captures 6 key UI states from a live local SlotMend server (127.0.0.1) via Playwright
and assembles a standard GIF89a looping animation (`docs/assets/slotmend-demo.gif`)
using built-in Windows WIC (`PresentationCore` GifBitmapEncoder) with per-frame timing
and NETSCAPE2.0 infinite-loop headers (zero external paid tools, zero real user data).
"""

from __future__ import annotations

import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

from slotmend.api.app import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _launch_browser(pw):  # type: ignore[no-untyped-def]
    for kwargs in (
        {"channel": "chrome", "headless": True},
        {"channel": "msedge", "headless": True},
        {"headless": True},
    ):
        try:
            return pw.chromium.launch(**kwargs)
        except Exception:
            continue
    raise RuntimeError("No Chromium/Edge/Chrome browser found for Playwright.")


def _inject_gif_loop_and_delays(gif_bytes: bytes, delays_cs: list[int]) -> bytes:
    """Inject NETSCAPE2.0 infinite loop + per-frame Graphic Control Extension delays into a GIF89a stream."""
    if not (gif_bytes.startswith(b"GIF89a") or gif_bytes.startswith(b"GIF87a")):
        raise ValueError("Input is not a valid GIF file.")

    # Parse Header (6) + Logical Screen Descriptor (7) + optional Global Color Table
    out = bytearray(b"GIF89a")
    lsd = gif_bytes[6:13]
    out.extend(lsd)
    pos = 13
    packed = lsd[4]
    if packed & 0x80:
        gct_size = 3 * (2 ** ((packed & 0x07) + 1))
        out.extend(gif_bytes[pos : pos + gct_size])
        pos += gct_size

    # Insert NETSCAPE2.0 infinite-loop application extension
    out.extend(b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00")

    frame_idx = 0
    n = len(gif_bytes)
    while pos < n:
        b = gif_bytes[pos]
        if b == 0x3B:  # Trailer
            out.append(0x3B)
            break
        if b == 0x21:  # Extension block
            label = gif_bytes[pos + 1]
            ext_start = pos
            pos += 2
            while pos < n:
                sub_len = gif_bytes[pos]
                pos += 1
                if sub_len == 0:
                    break
                pos += sub_len
            # Drop existing Graphic Control Extensions & NETSCAPE blocks; we write fresh GCE per frame
            if label != 0xF9 and b"NETSCAPE2.0" not in gif_bytes[ext_start:pos]:
                out.extend(gif_bytes[ext_start:pos])
        elif b == 0x2C:  # Image Descriptor
            delay = delays_cs[min(frame_idx, len(delays_cs) - 1)]
            # Graphic Control Extension: disposal=1 (do not dispose), no user input, no transparency
            out.extend(b"\x21\xf9\x04\x04" + struct.pack("<H", delay) + b"\x00\x00")
            img_start = pos
            img_packed = gif_bytes[pos + 9]
            pos += 10
            if img_packed & 0x80:
                lct_size = 3 * (2 ** ((img_packed & 0x07) + 1))
                pos += lct_size
            pos += 1  # LZW minimum code size
            while pos < n:
                sub_len = gif_bytes[pos]
                pos += 1
                if sub_len == 0:
                    break
                pos += sub_len
            out.extend(gif_bytes[img_start:pos])
            frame_idx += 1
        else:
            break
    return bytes(out)


def _encode_pngs_to_gif_windows(frame_paths: list[Path], delays_cs: list[int], out_gif: Path) -> None:
    """Use built-in Windows PresentationCore GifBitmapEncoder to assemble PNG frames into GIF89a."""
    if sys.platform != "win32":
        raise RuntimeError("Windows PresentationCore GifBitmapEncoder requires Windows.")

    with tempfile.NamedTemporaryFile(suffix=".raw.gif", delete=False) as tf:
        raw_gif = Path(tf.name)
    try:
        ps_list = ", ".join(f"'{str(p.resolve())}'" for p in frame_paths)
        ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
$encoder = New-Object System.Windows.Media.Imaging.GifBitmapEncoder
$files = @({ps_list})
foreach ($f in $files) {{
    $uri = New-Object System.Uri($f)
    $bmp = [System.Windows.Media.Imaging.BitmapFrame]::Create($uri)
    $encoder.Frames.Add($bmp)
}}
$fs = [System.IO.File]::Open('{str(raw_gif.resolve())}', [System.IO.FileMode]::Create)
try {{
    $encoder.Save($fs)
}} finally {{
    $fs.Close()
}}
"""
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"GifBitmapEncoder failed: {proc.stderr}")
        patched = _inject_gif_loop_and_delays(raw_gif.read_bytes(), delays_cs)
        out_gif.parent.mkdir(parents=True, exist_ok=True)
        out_gif.write_bytes(patched)
    finally:
        raw_gif.unlink(missing_ok=True)


def generate_demo_gif(out_path: Path | None = None) -> dict[str, object]:
    repo_root = Path(__file__).resolve().parent.parent
    target = out_path or (repo_root / "docs" / "assets" / "slotmend-demo.gif")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        port = _find_free_port()
        app = create_app(db_path=tmp_dir / "demo_gif.db")
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", http="h11", ws="none")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        base_url = f"http://127.0.0.1:{port}"
        deadline = time.time() + 10.0
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)

        frame_paths: list[Path] = []
        delays_cs: list[int] = []

        try:
            with sync_playwright() as pw:
                browser = _launch_browser(pw)
                ctx = browser.new_context(viewport={"width": 980, "height": 640}, device_scale_factor=1)
                page = ctx.new_page()
                page.goto(base_url, wait_until="networkidle")

                def snap(name: str, delay_cs: int) -> None:
                    p = tmp_dir / f"{len(frame_paths):02d}_{name}.png"
                    page.screenshot(path=str(p), full_page=False)
                    frame_paths.append(p)
                    delays_cs.append(delay_cs)

                # Frame 1: Load demo calendar (100% synthetic)
                page.click("#btn-load-demo")
                page.locator("#event-list .event-item").first.wait_for(state="visible")
                page.wait_for_timeout(200)
                snap("loaded_demo", 180)

                # Frame 2: Analyze default preset (Keep 19:00, Change venue -> Quán Bếp Xanh)
                page.click("#btn-analyze")
                page.locator("#proposal-actions").wait_for(state="visible")
                page.wait_for_timeout(200)
                snap("review_keep_vs_change", 260)

                # Frame 3: Parallel manual edit on notes -> trigger 3-Way Merge preview
                dinner_card = page.locator("#event-list .event-item", has_text="Ăn tối nhóm sản phẩm")
                dinner_card.locator(".btn-edit-ev").click()
                page.locator("#edit-dialog").wait_for(state="visible")
                page.locator("#edit-notes").fill("Đã đặt bàn riêng cho 6 người")
                page.locator("#btn-save-manual-edit").click()
                page.locator("#edit-dialog").wait_for(state="hidden")
                page.wait_for_timeout(200)
                page.locator("#btn-apply").click()
                page.locator("#merge-panel").wait_for(state="visible")
                page.wait_for_timeout(200)
                snap("three_way_merge", 280)

                # Frame 4: Confirm merge -> saved atomically (both venue + notes kept!)
                page.locator("#btn-confirm-merge").click()
                page.locator("#merge-panel").wait_for(state="hidden")
                page.wait_for_timeout(250)
                snap("applied_merged", 220)

                # Frame 5: Conflict warning preview (moving dinner to overlap technical call at 20:30)
                page.locator("#chat-textarea").fill(
                    "Minh: Chốt dời buổi Ăn tối nhóm sản phẩm sang thứ Sáu 20h30 nhé."
                )
                page.locator("#btn-analyze").click()
                page.locator("#proposal-conflicts").wait_for(state="visible")
                page.wait_for_timeout(200)
                snap("conflict_warning", 260)

                # Frame 6: Undo restores original state cleanly
                page.locator("#btn-undo").click()
                page.wait_for_timeout(300)
                snap("undo_restored", 200)

                ctx.close()
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=3.0)

        _encode_pngs_to_gif_windows(frame_paths, delays_cs, target)

    size_kb = round(target.stat().st_size / 1024, 1)
    return {
        "output": str(target),
        "frames": len(frame_paths),
        "size_kb": size_kb,
        "delays_cs": delays_cs,
    }


if __name__ == "__main__":
    import json

    print(json.dumps(generate_demo_gif(), indent=2, ensure_ascii=False))
