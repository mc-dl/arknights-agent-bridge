"""Shared device access and evidence for the operator's event scripts."""
from pathlib import Path
import time
import uuid

from .actions import _identity_and_target_check, _maa_gui_running
from .config import Config
from .device import ControllerLease, Device
from .maa_runner import MaaRunner
from .runs import write_report


class EventBlocked(RuntimeError):
    """The current device state does not allow the requested input."""


def load_event_config(root: Path, path: Path | None = None) -> Config:
    if path is not None:
        return Config.load(path)
    local = root / 'config.local.json'
    return Config.load(local) if local.is_file() else Config()


class EventRun:
    def __init__(self, config, task, *, execute):
        if type(execute) is not bool:
            raise ValueError('execute must be boolean')
        self.config = config
        run_id = 'event_' + uuid.uuid4().hex
        directory = config.output_dir / run_id
        self.path = directory / 'report.json'
        self.device = Device(config.adb_path, config.serial, directory / 'observations')
        self.execute = execute
        self.frame = None
        self._ocr = None
        self.report = dict(schema_version=1, run_id=run_id, record_path=str(self.path),
                           task=task, execute_requested=execute, executed=False,
                           business_verified=False, status='running', actions=[],
                           started_at=time.time())

    def _save(self):
        write_report(self.path, self.report)

    def __enter__(self):
        self.path.parent.mkdir(parents=True)
        self._save()
        return self

    def __exit__(self, error_type, error, traceback):
        if error_type is not None:
            if self.report.get('active_action'):
                self.report['status'] = 'needs_review'
            else:
                self.report['status'] = 'blocked' if isinstance(error, EventBlocked) else 'failed'
            self.report['error'] = str(error) if isinstance(error, EventBlocked) else error_type.__name__
        elif self.report['status'] == 'running':
            self.report['status'] = 'completed' if self.execute else 'preview'
        self.report['finished_at'] = time.time()
        self._save()

    def stop(self, reason):
        self.report.update(status='stopped', reason=reason)

    def capture(self):
        with ControllerLease(self.config.output_dir):
            self.frame = self.device.capture()
        self.report['last_observation'] = self.frame
        self._save()
        return self.frame

    def text(self, *, min_score=0.45):
        from rapidocr_onnxruntime import RapidOCR

        if self._ocr is None:
            self._ocr = RapidOCR()
        frame = self.capture()
        rows, _ = self._ocr(frame['image'])
        matches = []
        for box, label, score in rows or []:
            if float(score) >= min_score:
                xs, ys = zip(*box)
                matches.append((label, (min(xs) + max(xs)) / 2,
                                (min(ys) + max(ys)) / 2, float(score)))
        return matches

    def find(self, text, *, exact=False):
        target = text.casefold()
        for label, x, y, _ in self.text():
            candidate = label.strip().casefold()
            matched = candidate == target if exact else target in candidate
            if matched:
                return x, y, label
        return None

    def _input(self, name, args, send, *, match_target=False):
        if not self.execute:
            raise EventBlocked('Explicit execution is required')
        with ControllerLease(self.config.output_dir):
            if _maa_gui_running(self.config):
                raise EventBlocked('MAA GUI owns the controller')
            frame = self.device.capture()
            if (frame['width'], frame['height']) != (1920, 1080):
                raise EventBlocked('Event scripts require a 1920x1080 guest')
            if match_target:
                if self.frame is None or (self.frame['width'], self.frame['height']) != (1920, 1080):
                    raise EventBlocked('An OCR observation at 1920x1080 is required')
                matched, _ = _identity_and_target_check(self.frame, frame, *args)
                if not matched:
                    raise EventBlocked('The OCR tap target changed before input')
            action = dict(name=name, args=args, before=frame)
            self.report['active_action'] = action
            self._save()
            send(*args)
            self.report['executed'] = True
            self.report['actions'].append(action)
            self.report.pop('active_action')
            self._save()

    def tap(self, x, y, *, match_target=False):
        self._input('tap', [int(x), int(y)], self.device.tap, match_target=match_target)

    def swipe(self, x1, y1, x2, y2, duration):
        self._input('swipe', [x1, y1, x2, y2, duration], self.device.drag)

    def home(self):
        self._input('home', [], self.device.home)

    def copilot(self, job):
        if not self.execute:
            raise EventBlocked('Explicit execution is required')
        action = dict(name='copilot', job=str(job))
        self.report['active_action'] = action
        self._save()
        run = MaaRunner(self.config).run(
            'copilot', execute=True, timeout=300,
            params={'filename': str(job), 'use_sanity_potion': False},
        )
        self.report['executed'] |= run['executed']
        action['result'] = {key: run.get(key) for key in
                            ('run_id', 'status', 'chain_completed', 'business_verified')}
        self.report['actions'].append(action)
        self.report.pop('active_action')
        self._save()
        return run
