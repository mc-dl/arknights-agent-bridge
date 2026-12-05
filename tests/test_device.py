import hashlib
import importlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib


def png(width=2, height=3):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))
            + chunk(b'IDAT',zlib.compress((b'\x00'+b'\x00'*(width*3))*height)) + chunk(b'IEND',b''))


class DeviceTests(unittest.TestCase):
    def setUp(self):
        try:
            self.module=importlib.import_module('arkbridge.device')
        except ModuleNotFoundError:
            self.fail('Device module is not implemented')
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

    def test_capture_preserves_binary_png_and_provenance(self):
        content=png()
        with patch('arkbridge.device.subprocess.run',return_value=subprocess.CompletedProcess([],0,content,b'')) as run:
            device=self.module.Device('adb.exe','127.0.0.1:5555',self.temporary.name)
            record=device.capture()
        self.assertEqual(Path(record['image']).read_bytes(),content)
        self.assertTrue(Path(record['image']).is_absolute())
        self.assertEqual((record['width'],record['height']),(2,3))
        self.assertEqual(record['sha256'],hashlib.sha256(content).hexdigest())
        self.assertEqual(record['coordinate_frame'],'android_guest_pixels')
        self.assertIn('captured_at',record)
        self.assertEqual(run.call_args.args[0],['adb.exe','-s','127.0.0.1:5555','exec-out','screencap','-p'])
        self.assertFalse(run.call_args.kwargs.get('shell',False))
        self.assertGreater(run.call_args.kwargs['timeout'],0)

    def test_capture_rejects_malformed_or_truncated_png(self):
        device=self.module.Device('adb','serial',self.temporary.name)
        for payload in [b'not png',png()[:24],png()[:-6]]:
            with self.subTest(payload=len(payload)),patch('arkbridge.device.subprocess.run',return_value=subprocess.CompletedProcess([],0,payload,b'')):
                with self.assertRaises(ValueError):device.capture()
        self.assertEqual(list(Path(self.temporary.name).glob('*.png')),[])

    def test_input_requires_capture_and_bounds(self):
        device=self.module.Device('adb','serial',self.temporary.name)
        with self.assertRaises(ValueError):device.tap(0,0)
        with patch('arkbridge.device.subprocess.run',return_value=subprocess.CompletedProcess([],0,png(),b'')):
            device.capture()
        for xy in [(-1,0),(2,0),(0,3),(True,1),(1.5,1)]:
            with self.subTest(xy=xy),self.assertRaises(ValueError):device.tap(*xy)
        with self.assertRaises(ValueError):device.drag(0,0,2,2,200)
        with self.assertRaises(ValueError):device.drag(0,0,1,2,0)
        with patch('arkbridge.device.subprocess.run',return_value=subprocess.CompletedProcess([],0,b'',b'')) as run:
            device.tap(1,2)
            self.assertEqual(run.call_args.args[0][-4:],['input','tap','1','2'])
            device.drag(0,0,1,2,200)
            self.assertEqual(run.call_args.args[0][-8:],['input','touchscreen','swipe','0','0','1','2','200'])

    def test_controller_lock_rejects_concurrency_and_retains_other_owner(self):
        path=Path(self.temporary.name)/'controller.lock'
        with self.module.ControllerLock(path):
            self.assertTrue(path.exists())
            with self.assertRaises(FileExistsError):
                with self.module.ControllerLock(path):pass
            other={'pid':1,'token':'different-owner'}
            path.write_text(json.dumps(other),encoding='utf-8')
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')),other)

    def test_controller_lock_cleans_own_lock_even_after_error(self):
        path=Path(self.temporary.name)/'controller.lock'
        with self.assertRaisesRegex(RuntimeError,'test'):
            with self.module.ControllerLock(path):raise RuntimeError('test')
        self.assertFalse(path.exists())

    def test_existing_stale_lock_is_not_removed(self):
        path=Path(self.temporary.name)/'controller.lock'
        path.write_text('{"pid":-1,"token":"stale"}',encoding='utf-8')
        with self.assertRaises(FileExistsError):
            with self.module.ControllerLock(path):pass
        self.assertTrue(path.exists())

    def test_controller_lease_excludes_different_output_directories(self):
        host=Path(self.temporary.name)/'host'
        first=Path(self.temporary.name)/'first'
        second=Path(self.temporary.name)/'second'
        with patch('tempfile.gettempdir',return_value=str(host)):
            with self.module.ControllerLease(first):
                with self.assertRaises(FileExistsError):
                    with self.module.ControllerLease(second):pass
                self.assertFalse((second/'controller.lock').exists())
            with self.module.ControllerLease(second):
                self.assertTrue((second/'controller.lock').exists())

    def test_controller_lease_releases_host_lock_when_local_acquisition_fails(self):
        host=Path(self.temporary.name)/'host'
        local=Path(self.temporary.name)/'local'
        local.mkdir()
        (local/'controller.lock').write_text('{"token":"other"}',encoding='utf-8')
        with patch('tempfile.gettempdir',return_value=str(host)):
            with self.assertRaises(FileExistsError):
                with self.module.ControllerLease(local):pass
            self.assertFalse((host/'arknights-agent-bridge'/'controller.lock').exists())
            self.assertTrue((local/'controller.lock').exists())

    def test_lease_paths_are_inspectable_without_creating_directories(self):
        host=Path(self.temporary.name)/'host'
        local=Path(self.temporary.name)/'local'
        with patch('tempfile.gettempdir',return_value=str(host)):
            lease=self.module.ControllerLease(local)
            self.assertEqual(lease.host_lock_path,host/'arknights-agent-bridge'/'controller.lock')
            self.assertEqual(lease.local_lock_path,local/'controller.lock')
        self.assertFalse(host.exists())
        self.assertFalse(local.exists())

    def test_retain_lease_preserves_both_owned_locks_after_unknown_worker_exit(self):
        host=Path(self.temporary.name)/'host'
        local=Path(self.temporary.name)/'local'
        with patch('tempfile.gettempdir',return_value=str(host)):
            with self.assertRaisesRegex(RuntimeError,'unknown worker exit'):
                with self.module.ControllerLease(local) as lease:
                    host_before=lease.host_lock_path.read_bytes()
                    local_before=lease.local_lock_path.read_bytes()
                    lease.retain()
                    raise RuntimeError('unknown worker exit')
            self.assertEqual(lease.host_lock_path.read_bytes(),host_before)
            self.assertEqual(lease.local_lock_path.read_bytes(),local_before)
            with self.assertRaises(FileExistsError):
                with self.module.ControllerLease(Path(self.temporary.name)/'other'):pass

    def test_retain_controller_lock_preserves_owner_record(self):
        path=Path(self.temporary.name)/'retain.lock'
        with self.module.ControllerLock(path) as lock:
            before=path.read_bytes()
            lock.retain()
        self.assertEqual(path.read_bytes(),before)

    def test_capture_context_is_recorded_when_set(self):
        content = png()
        with patch('arkbridge.device.subprocess.run', return_value=subprocess.CompletedProcess([], 0, content, b'')):
            device = self.module.Device('adb.exe', '127.0.0.1:5555', self.temporary.name)
            device.set_capture_context(stage='DS-1', turn=3, battle_index=None)
            record = device.capture()
        self.assertEqual(record['context'], {'stage': 'DS-1', 'turn': 3})
        self.assertNotIn('battle_index', record['context'])

    def test_capture_context_can_come_from_environment(self):
        content = png()
        with patch('arkbridge.device.subprocess.run', return_value=subprocess.CompletedProcess([], 0, content, b'')), \
             patch.dict('os.environ', {'ARK_CAPTURE_STAGE': 'act56side_05', 'ARK_CAPTURE_TURN': '12'}):
            device = self.module.Device('adb.exe', '127.0.0.1:5555', self.temporary.name)
            record = device.capture()
        self.assertEqual(record['context'], {'stage': 'act56side_05', 'turn': '12'})

    def test_capture_without_context_has_no_context_key(self):
        content = png()
        with patch('arkbridge.device.subprocess.run', return_value=subprocess.CompletedProcess([], 0, content, b'')):
            device = self.module.Device('adb.exe', '127.0.0.1:5555', self.temporary.name)
            record = device.capture()
        self.assertNotIn('context', record)

