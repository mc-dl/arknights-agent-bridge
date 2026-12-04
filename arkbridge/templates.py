"""MAA-style local template matching — fixed flows never need the vision model.

A template is a small crop cut from a verified screenshot (so it is known-good
UI). `locate` finds it in a fresh capture with FFT-based normalized
cross-correlation, which is exact, fast (~0.1-0.3 s at 1920x1080) and needs no
extra dependency beyond numpy.

Flow steps can then say `{"action": "tap-template", "template": "workshop_card"}`
instead of tap coordinates: if the template matches at >= threshold the click
lands on the matched centre, otherwise the flow pauses (fail-closed) — same
safety contract as outline taps, but position-independent.
"""
from __future__ import annotations

import json
from pathlib import Path
import time

import numpy as np
from PIL import Image

INDEX_NAME = 'index.json'


def _dir(config) -> Path:
    path = Path(config.output_dir).parent / 'templates'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path(config) -> Path:
    return _dir(config) / INDEX_NAME


def load_index(config) -> dict:
    path = _index_path(config)
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    return {}


def _save_index(config, index: dict) -> None:
    _index_path(config).write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')


def _gray_array(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert('L'), dtype=np.float64)


def capture_template(config, name: str, box: tuple, observation_id: str | None = None,
                     note: str = '') -> dict:
    """Cut a template out of a registered observation (or a fresh capture)."""
    if not (isinstance(box, (list, tuple)) and len(box) == 4 and all(type(v) is int for v in box)):
        raise ValueError('box must be four integers x1,y1,x2,y2')
    x1, y1, x2, y2 = box
    if not (0 <= x1 < x2 <= 1920 and 0 <= y1 < y2 <= 1080):
        raise ValueError('box out of bounds for 1920x1080')
    if observation_id:
        from .actions import _registry_entry
        record = _registry_entry(config, observation_id)
        image_path = Path(record['image'])
    else:
        from .device import ControllerLease, Device
        device = Device(config.adb_path, config.serial, Path(config.output_dir) / 'observations')
        with ControllerLease(config.output_dir):
            captured = device.capture()
        image_path = Path(captured['image'])
    crop = Image.open(image_path).convert('RGB').crop((x1, y1, x2, y2))
    if crop.width < 12 or crop.height < 12:
        raise ValueError('template too small; use at least 12x12 px')
    out = _dir(config) / f'{name}.png'
    crop.save(out)
    index = load_index(config)
    index[name] = {'file': out.name, 'box': [x1, y1, x2, y2],
                   'width': crop.width, 'height': crop.height,
                   'source_observation': observation_id, 'note': note,
                   'created_at': time.time()}
    _save_index(config, index)
    return index[name]


def _ncc(image: np.ndarray, template: np.ndarray) -> np.ndarray:
    """Normalized cross-correlation map of template over image (valid mode)."""
    ih, iw = image.shape
    th, tw = template.shape
    if th > ih or tw > iw:
        raise ValueError('template larger than image')
    t = template - template.mean()
    t_norm = np.sqrt((t * t).sum())
    if t_norm == 0:
        raise ValueError('template has no variance')

    # Pad so 'same'-size FFT correlation yields a valid-region map.
    fshape = (ih + th - 1, iw + tw - 1)
    img_f = np.fft.rfft2(image, s=fshape)
    tpl_f = np.fft.rfft2(t, s=fshape)
    corr = np.fft.irfft2(img_f * np.conj(tpl_f), s=fshape)[:ih - th + 1, :iw - tw + 1]

    ones = np.zeros(fshape)
    ones[:th, :tw] = 1.0
    ones_f = np.fft.rfft2(ones, s=fshape)
    local_sum = np.fft.irfft2(img_f * np.conj(ones_f), s=fshape)[:ih - th + 1, :iw - tw + 1]
    img_sq = image * image
    sq_f = np.fft.rfft2(img_sq, s=fshape)
    local_sq = np.fft.irfft2(sq_f * np.conj(ones_f), s=fshape)[:ih - th + 1, :iw - tw + 1]

    n = th * tw
    var = np.maximum(local_sq - (local_sum * local_sum) / n, 1e-9)
    return corr / (np.sqrt(var) * t_norm)


def locate(config, name: str, threshold: float = 0.85, roi: tuple | None = None,
           image_path: str | None = None, scale: float = 0.25, refine: int = 2) -> dict:
    """Two-stage search: coarse NCC on a downscaled frame, then full-res refinement.

    Coarse pass keeps the FFT work small (~40x fewer pixels), the refinement then
    re-scores a small window around the best candidate at full resolution, so the
    reported centre is exact while the whole call stays well under half a second.
    """
    index = load_index(config)
    if name not in index:
        raise KeyError(f'unknown template: {name}')
    entry = index[name]
    tpl_path = _dir(config) / entry['file']
    started = time.time()
    if image_path:
        frame = Image.open(image_path)
    else:
        from .device import ControllerLease, Device
        device = Device(config.adb_path, config.serial, Path(config.output_dir) / 'observations')
        with ControllerLease(config.output_dir):
            captured = device.capture()
        frame = Image.open(captured['image'])
    template_image = Image.open(tpl_path)
    image = _gray_array(frame)
    offset_x = offset_y = 0
    if roi:
        x1, y1, x2, y2 = roi
        image = image[y1:y2, x1:x2]
        offset_x, offset_y = x1, y1

    th, tw = template_image.height, template_image.width
    coarse_scores = _ncc(_downscale(image, scale), _downscale(_gray_array(template_image), scale))
    peaks = _top_peaks(coarse_scores, count=refine)
    best = None
    for score, cy, cx in peaks:
        gy = int(cy / scale)
        gx = int(cx / scale)
        pad = max(4, int(2 / scale))
        y0 = max(0, gy - pad)
        x0 = max(0, gx - pad)
        y1 = min(image.shape[0], gy + pad + th)
        x1 = min(image.shape[1], gx + pad + tw)
        window = image[y0:y1, x0:x1]
        if window.shape[0] < th or window.shape[1] < tw:
            continue
        local = _ncc(window, _gray_array(template_image))
        yy, xx = divmod(int(np.argmax(local)), local.shape[1])
        value = float(local[yy, xx])
        candidate = (value, x0 + xx, y0 + yy)
        if best is None or candidate[0] > best[0]:
            best = candidate
    if best is None:
        raise RuntimeError('refinement failed; template larger than frame?')
    score, x, y = best
    return {'template': name, 'score': round(score, 4), 'matched': score >= threshold,
            'threshold': threshold,
            'center': [int(x + offset_x + tw // 2), int(y + offset_y + th // 2)],
            'box': [int(x + offset_x), int(y + offset_y), int(x + offset_x + tw), int(y + offset_y + th)],
            'elapsed_ms': round((time.time() - started) * 1000, 1)}


def _downscale(array: np.ndarray, scale: float) -> np.ndarray:
    if scale >= 1.0:
        return array
    img = Image.fromarray(array.astype(np.uint8))
    size = (max(8, int(img.width * scale)), max(8, int(img.height * scale)))
    return np.asarray(img.resize(size, Image.BILINEAR), dtype=np.float64)


def _top_peaks(scores: np.ndarray, count: int = 2, min_sep: int = 4) -> list:
    """Return up to `count` local maxima as (score, y, x), highest first."""
    peaks = []
    work = scores.copy()
    for _ in range(count):
        idx = int(np.argmax(work))
        y, x = divmod(idx, work.shape[1])
        peaks.append((float(work[y, x]), y, x))
        work[max(0, y - min_sep):y + min_sep + 1, max(0, x - min_sep):x + min_sep + 1] = -2.0
    return peaks


def list_templates(config) -> dict:
    return load_index(config)
