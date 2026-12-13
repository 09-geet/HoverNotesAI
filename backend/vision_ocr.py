"""Lightweight offline image analysis and Windows 11 native OCR."""

from __future__ import annotations

import io
import logging
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageStat

from backend.config import settings

logger = logging.getLogger("hoverbrain.vision")

SENSITIVITY_PRESETS: dict[str, dict[str, float]] = {
    "high": {"ssim_max": 0.94, "area_min": 0.04, "dhash_min": 5},
    "medium": {"ssim_max": 0.89, "area_min": 0.08, "dhash_min": 7},
    "low": {"ssim_max": 0.82, "area_min": 0.15, "dhash_min": 10},
}


def _to_small_gray(img: Image.Image, size: tuple[int, int] = (320, 180)) -> np.ndarray:
    """Convert PIL RGB image to lightly blurred 320x180 grayscale numpy array."""
    arr = np.asarray(img, dtype=np.uint8)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    resized = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(resized, (3, 3), 0)


def compute_ssim_cv(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    """Compute Structural Similarity Index (SSIM) in [0.0, 1.0] using OpenCV."""
    a = gray_a.astype(np.float64)
    b = gray_b.astype(np.float64)
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2

    mu_a = cv2.GaussianBlur(a, (11, 11), 1.5)
    mu_b = cv2.GaussianBlur(b, (11, 11), 1.5)
    mu_a2 = mu_a * mu_a
    mu_b2 = mu_b * mu_b
    mu_ab = mu_a * mu_b

    sigma_a2 = cv2.GaussianBlur(a * a, (11, 11), 1.5) - mu_a2
    sigma_b2 = cv2.GaussianBlur(b * b, (11, 11), 1.5) - mu_b2
    sigma_ab = cv2.GaussianBlur(a * b, (11, 11), 1.5) - mu_ab

    num = (2.0 * mu_ab + c1) * (2.0 * sigma_ab + c2)
    den = (mu_a2 + mu_b2 + c1) * (sigma_a2 + sigma_b2 + c2)
    ssim_map = num / np.maximum(den, 1e-12)
    return float(np.clip(np.mean(ssim_map), 0.0, 1.0))


def compute_changed_area_cv(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    """Compute noise-filtered changed area ratio [0.0, 1.0] ignoring cursors/jitter."""
    diff = cv2.absdiff(gray_a, gray_b)
    _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
    kernel = np.ones((3, 3), np.uint8)
    # Morphological opening erases thin mouse cursors and 1-2px compression noise
    cleaned = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel)
    return float(np.count_nonzero(cleaned)) / float(cleaned.size or 1)


def is_frame_stable(raw_bytes_a: bytes, raw_bytes_b: bytes, ssim_threshold: float = 0.96) -> dict[str, Any]:
    """Verify two consecutive sampled frames are visually stable (not mid-transition)."""
    img_a = Image.open(io.BytesIO(raw_bytes_a)).convert("RGB")
    img_b = Image.open(io.BytesIO(raw_bytes_b)).convert("RGB")
    ssim = compute_ssim_cv(_to_small_gray(img_a), _to_small_gray(img_b))
    return {"stable": ssim >= ssim_threshold, "stability_ssim": round(ssim, 4)}


def compute_dhash(image: Image.Image, hash_size: int = 8) -> str:
    """Compute a 64-bit difference hash (dHash) as a 16-char hex string."""
    gray = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """Compute Hamming distance between two hex dHash strings."""
    if not hash_a or not hash_b or len(hash_a) != len(hash_b):
        return 64
    return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()


def compute_frame_diff(prev_path: Path, current_img: Image.Image) -> float:
    """Return normalized mean absolute pixel difference [0.0, 1.0] between two frames."""
    if not prev_path.exists():
        return 1.0
    try:
        with Image.open(prev_path) as prev:
            size = (160, 90)
            a = prev.convert("L").resize(size, Image.Resampling.BILINEAR)
            b = current_img.convert("L").resize(size, Image.Resampling.BILINEAR)
            diff = ImageChops.difference(a, b)
            stat = ImageStat.Stat(diff)
            return float(stat.mean[0]) / 255.0
    except Exception as exc:
        logger.warning("Frame diff failed: %s", exc)
        return 1.0


def detect_digital_board(image: Image.Image) -> dict[str, Any]:
    """Heuristic detection for presentation slides, whiteboards, and digital blackboards."""
    small = image.convert("L").resize((240, 135), Image.Resampling.BILINEAR)
    hist = small.histogram()
    total = sum(hist) or 1

    # Slides/boards have a dominant background (dark <45 or bright >210) plus crisp edges
    dark_ratio = sum(hist[:45]) / total
    light_ratio = sum(hist[210:]) / total
    bg_dominance = max(dark_ratio, light_ratio)

    edges = small.filter(ImageFilter.FIND_EDGES)
    edge_mean = ImageStat.Stat(edges).mean[0] / 255.0

    is_board = (bg_dominance >= 0.45 and edge_mean >= 0.03) or (bg_dominance >= 0.65)
    board_type = "dark_board" if dark_ratio > light_ratio else "light_slide"
    return {
        "is_digital_board": bool(is_board),
        "board_type": board_type if is_board else "video_scene",
        "bg_dominance": round(bg_dominance, 3),
        "edge_density": round(edge_mean, 3),
    }


def extract_text_ocr(image_path: Path) -> dict[str, Any]:
    """Extract text offline using Windows 11 built-in Windows.Media.Ocr (WinRT)."""
    if not image_path.exists():
        return {"text": "", "engine": "windows_ocr", "error": "Image file not found"}

    ps_script = r"""
$ErrorActionPreference = 'Stop'
$ImgPath = $env:HOVER_OCR_IMG
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod
    })[0]
    $netTask = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
$stream.Dispose()
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = New-Object Windows.Globalization.Language("en-US")
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Output $result.Text
"""
    try:
        import os
        env = os.environ.copy()
        env["HOVER_OCR_IMG"] = str(image_path.resolve())
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_script,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=20,
        )
        if proc.returncode == 0:
            return {
                "text": proc.stdout.strip(),
                "engine": "windows_ocr",
                "error": None,
            }
        return {
            "text": "",
            "engine": "windows_ocr",
            "error": proc.stderr.strip() or f"OCR exited with code {proc.returncode}",
        }
    except Exception as exc:
        logger.warning("Windows OCR failed: %s", exc)
        return {"text": "", "engine": "windows_ocr", "error": str(exc)}


def analyze_screenshot_bytes(
    raw_bytes: bytes,
    prev_screenshot: dict[str, Any] | None = None,
    existing_hashes: list[str] | None = None,
    sensitivity: str = "medium",
) -> dict[str, Any]:
    """Decode image bytes and run OpenCV SSIM + absdiff + dHash slide-change analysis."""
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    phash = compute_dhash(img)
    board_info = detect_digital_board(img)
    preset = SENSITIVITY_PRESETS.get(sensitivity.lower(), SENSITIVITY_PRESETS["medium"])

    is_duplicate = False
    is_slide_change = True
    ssim_score = 0.0
    changed_area = 1.0
    dhash_dist = 64
    slide_score = 1.0

    # Check duplicate against all saved hashes in this lecture (exact/near-identical <= 1 bit)
    for h in existing_hashes or []:
        if hamming_distance(phash, h) <= 1:
            is_duplicate = True
            break

    if prev_screenshot:
        prev_hash = prev_screenshot.get("phash", "")
        dhash_dist = hamming_distance(phash, prev_hash)

        prev_path = Path(prev_screenshot.get("file_path", ""))
        if prev_path.exists():
            with Image.open(prev_path) as prev_img:
                prev_gray = _to_small_gray(prev_img.convert("RGB"))
            curr_gray = _to_small_gray(img)
            ssim_score = compute_ssim_cv(prev_gray, curr_gray)
            changed_area = compute_changed_area_cv(prev_gray, curr_gray)
            slide_score = round(
                0.6 * (1.0 - ssim_score) + 0.4 * min(1.0, changed_area * 3.0),
                4,
            )
            is_slide_change = (
                ssim_score < preset["ssim_max"]
                or (changed_area >= preset["area_min"] and dhash_dist >= preset["dhash_min"])
            )
            if not is_slide_change and dhash_dist <= settings.duplicate_hamming_threshold:
                is_duplicate = True

    return {
        "image": img,
        "phash": phash,
        "is_duplicate": is_duplicate,
        "is_slide_change": is_slide_change,
        "ssim": round(ssim_score, 4),
        "changed_area": round(changed_area, 4),
        "dhash_dist": dhash_dist,
        "slide_score": slide_score,
        "frame_diff": round(changed_area, 4),
        "is_digital_board": board_info["is_digital_board"],
        "board_type": board_info["board_type"],
    }
