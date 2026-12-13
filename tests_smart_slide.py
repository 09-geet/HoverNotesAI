"""Actual verification suite for Smart Slide Change Detection (Tests 1-7)."""

from __future__ import annotations

import base64
import io
import json
import sys
import time

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from backend import database as db
from backend.main import app


def make_slide(
    title: str,
    bullets: list[str],
    bg=(248, 250, 252),
    fg=(15, 23, 42),
    accent=(2, 132, 199),
    cursor_pos: tuple[int, int] | None = None,
    anim_step: int | None = None,
) -> Image.Image:
    img = Image.new("RGB", (960, 540), color=bg)
    draw = ImageDraw.Draw(img)
    try:
        title_font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 34)
        body_font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 24)
    except Exception:
        title_font = ImageFont.load_default()
        body_font = ImageFont.load_default()

    # Header bar + title
    draw.rectangle([0, 0, 960, 90], fill=accent)
    draw.text((40, 25), title, fill=(255, 255, 255), font=title_font)

    y = 130
    for b in bullets:
        draw.text((55, y), f"• {b}", fill=fg, font=body_font)
        y += 55

    # Optional small mouse cursor (e.g. 12x18 polygon)
    if cursor_pos:
        cx, cy = cursor_pos
        draw.polygon([(cx, cy), (cx, cy + 16), (cx + 11, cy + 11)], fill=(220, 38, 38))

    # Optional small corner animation (e.g. 50x14 progress bar)
    if anim_step is not None:
        draw.rectangle([870, 505, 930, 520], outline=(100, 116, 139), width=1)
        fill_w = 10 + (anim_step % 5) * 10
        draw.rectangle([872, 507, 872 + fill_w, 518], fill=(34, 197, 94))

    return img


def to_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def run_smart_slide_tests() -> int:
    db.init_db()
    client = TestClient(app)
    results: list[dict[str, str]] = []

    def record(name: str, expected: str, actual: str, passed: bool) -> None:
        results.append({
            "name": name,
            "expected": expected,
            "actual": actual,
            "status": "PASS" if passed else "FAIL",
        })

    lec = client.post("/lectures", json={"title": "Smart Slide Test Lecture"}).json()
    lec_id = lec["id"]

    slide1 = make_slide("1. Introduction to OS", ["Kernel manages CPU and Memory", "System calls interface", "Process scheduling basics"])
    b64_s1 = to_b64(slide1)

    # Initial capture of Slide 1
    r0 = client.post("/screenshots/base64", json={
        "lecture_id": lec_id, "image_base64": b64_s1,
        "timestamp_sec": 0, "timestamp_label": "00:00",
        "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
    }).json()
    assert r0["saved"] is True

    # Test 1: Same slide remains on screen for 2 minutes (80 samples @ 1.5s simulated)
    t1_saved = 0
    for i in range(80):
        res = client.post("/screenshots/base64", json={
            "lecture_id": lec_id, "image_base64": b64_s1,
            "timestamp_sec": (i + 1) * 1.5, "timestamp_label": "01:00",
            "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
        }).json()
        if res.get("saved"):
            t1_saved += 1
    record("Test 1: Same slide for 2 minutes", "0 duplicate screenshots", f"extra_saved={t1_saved}", t1_saved == 0)

    # Test 2: A new slide appears
    slide2 = make_slide(
        "2. Virtual Memory & Paging",
        ["Logical vs Physical Address", "Page Table entries & TLB", "Page Fault handling"],
        bg=(15, 23, 42), fg=(241, 245, 249), accent=(14, 165, 233),
    )
    b64_s2 = to_b64(slide2)
    r2 = client.post("/screenshots/base64", json={
        "lecture_id": lec_id, "image_base64": b64_s2,
        "timestamp_sec": 125, "timestamp_label": "02:05",
        "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
    }).json()
    record(
        "Test 2: New slide appears",
        "Exactly 1 screenshot saved",
        f"saved={r2.get('saved')}, ssim={r2.get('analysis', {}).get('ssim')}, score={r2.get('analysis', {}).get('slide_score')}",
        r2.get("saved") is True,
    )

    # Test 3: Mouse moves across the slide
    t3_saved = 0
    for pos in [(120, 150), (350, 220), (580, 310), (740, 400), (200, 430)]:
        s2_cursor = make_slide(
            "2. Virtual Memory & Paging",
            ["Logical vs Physical Address", "Page Table entries & TLB", "Page Fault handling"],
            bg=(15, 23, 42), fg=(241, 245, 249), accent=(14, 165, 233),
            cursor_pos=pos,
        )
        res = client.post("/screenshots/base64", json={
            "lecture_id": lec_id, "image_base64": to_b64(s2_cursor),
            "timestamp_sec": 130, "timestamp_label": "02:10",
            "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
        }).json()
        if res.get("saved"):
            t3_saved += 1
    record("Test 3: Mouse moves across slide", "0 screenshots saved", f"extra_saved={t3_saved}", t3_saved == 0)

    # Test 4: Small animation plays
    t4_saved = 0
    for step in range(5):
        s2_anim = make_slide(
            "2. Virtual Memory & Paging",
            ["Logical vs Physical Address", "Page Table entries & TLB", "Page Fault handling"],
            bg=(15, 23, 42), fg=(241, 245, 249), accent=(14, 165, 233),
            anim_step=step,
        )
        res = client.post("/screenshots/base64", json={
            "lecture_id": lec_id, "image_base64": to_b64(s2_anim),
            "timestamp_sec": 135, "timestamp_label": "02:15",
            "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
        }).json()
        if res.get("saved"):
            t4_saved += 1
    record("Test 4: Small animation plays", "0 unnecessary screenshots", f"extra_saved={t4_saved}", t4_saved == 0)

    # Test 5: Five different slides appear (new lecture)
    lec5 = client.post("/lectures", json={"title": "Five Slides Test"}).json()
    lec5_id = lec5["id"]
    five_slides = [
        make_slide("Slide A: Arrays", ["Contiguous memory", "O(1) random access"], bg=(255, 255, 255), accent=(220, 38, 38)),
        make_slide("Slide B: Linked Lists", ["Nodes & Pointers", "O(1) head insert", "Dynamic size"], bg=(15, 23, 42), fg=(248, 250, 252), accent=(16, 185, 129)),
        make_slide("Slide C: Stacks & Queues", ["LIFO vs FIFO", "Push/Pop/Enqueue"], bg=(254, 249, 195), fg=(30, 41, 59), accent=(217, 119, 6)),
        make_slide("Slide D: Binary Trees", ["Root, Left, Right", "Inorder, Preorder, Postorder", "BST property"], bg=(30, 27, 75), fg=(224, 231, 255), accent=(99, 102, 241)),
        make_slide("Slide E: Graphs & BFS", ["Vertices & Edges", "Adjacency List", "Shortest Path"], bg=(240, 253, 244), fg=(20, 83, 45), accent=(22, 163, 74)),
    ]
    t5_saved = 0
    for idx, sl in enumerate(five_slides):
        res = client.post("/screenshots/base64", json={
            "lecture_id": lec5_id, "image_base64": to_b64(sl),
            "timestamp_sec": idx * 10.0, "timestamp_label": f"00:{idx*10:02d}",
            "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
        }).json()
        if res.get("saved"):
            t5_saved += 1
    record("Test 5: Five different slides appear", "5 screenshots saved", f"saved_count={t5_saved}", t5_saved == 5)

    # Test 6: Slide appears with a short transition (mid-fade -> final stable)
    lec6 = client.post("/lectures", json={"title": "Transition Test"}).json()
    lec6_id = lec6["id"]
    s_start = five_slides[0]
    s_final = five_slides[1]
    s_mid_fade = Image.blend(s_start, s_final, alpha=0.5)

    client.post("/screenshots/base64", json={
        "lecture_id": lec6_id, "image_base64": to_b64(s_start),
        "timestamp_sec": 0, "timestamp_label": "00:00",
        "auto_mode": True, "run_ocr": False, "min_interval_sec": 0.0,
    })
    b64_mid = to_b64(s_mid_fade)
    b64_fin = to_b64(s_final)

    chk1 = client.post("/screenshots/check", json={
        "lecture_id": lec6_id, "image_base64": b64_mid, "min_interval_sec": 0.0,
    }).json()
    chk2 = client.post("/screenshots/check", json={
        "lecture_id": lec6_id, "image_base64": b64_fin, "candidate_base64": b64_mid, "min_interval_sec": 0.0,
    }).json()
    chk3 = client.post("/screenshots/check", json={
        "lecture_id": lec6_id, "image_base64": b64_fin, "candidate_base64": b64_fin, "min_interval_sec": 0.0,
    }).json()

    t6_ok = (
        not chk1["should_capture"]
        and not chk2["should_capture"]
        and chk2["reason"] == "stabilizing_transition"
        and chk3["should_capture"] is True
        and chk3["reason"] == "stable_slide_change"
    )
    record(
        "Test 6: Slide with short transition",
        "Rejects mid-fade, captures only stable final slide",
        f"mid={chk1['reason']}, fade_to_final={chk2['reason']}, stable={chk3['reason']}",
        t6_ok,
    )

    # Test 7: Manual screenshot button (immediate capture even within 5s cooldown & same slide)
    r_man = client.post("/screenshots/base64", json={
        "lecture_id": lec6_id, "image_base64": to_b64(s_start),
        "timestamp_sec": 2.0, "timestamp_label": "00:02",
        "auto_mode": False, "force_capture": True, "run_ocr": False, "min_interval_sec": 5.0,
    }).json()
    record(
        "Test 7: Manual screenshot button",
        "Immediate capture bypassing cooldown/duplicate",
        f"saved={r_man.get('saved')}, id={r_man.get('screenshot', {}).get('id')}",
        r_man.get("saved") is True,
    )

    print(json.dumps(results, indent=2))
    return 1 if any(r["status"] != "PASS" for r in results) else 0


if __name__ == "__main__":
    sys.exit(run_smart_slide_tests())
