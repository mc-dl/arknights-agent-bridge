"""Isolated native connection/screenshot check. Never appends or starts a task."""
import ctypes
import json
from pathlib import Path
import sys


def main():
    packet = json.load(sys.stdin)
    install = Path(packet['install'])
    user = Path(packet['output'])
    user.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(install / 'Python'))
    from asst.asst import Asst
    from asst.utils import InstanceOptionType
    if not Asst.load(install, user_dir=user):
        raise RuntimeError('MaaCore resource load failed')
    app = Asst()
    try:
        app.set_instance_option(InstanceOptionType.touch_type, 'minitouch')
        connected = app.connect(packet['adb'], packet['serial'], 'BlueStacks')
        result = dict(core_version=app.get_version(), connected=connected,
                      task_started=False, game_input_executed=False)
        if connected:
            # This installed official wrapper exposes get_image but omits the
            # exported C screencap API. Bind that API using the same library and
            # instance as the wrapper, without appending a recognition task.
            library = Asst._Asst__lib
            library.AsstAsyncScreencap.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
            library.AsstAsyncScreencap.restype = ctypes.c_int32
            result['screenshot_requested'] = library.AsstAsyncScreencap(app._Asst__ptr, 1) > 0
            payload = app.get_image(1920 * 1080 * 4)
            result['screenshot_bytes'] = len(payload) if payload else 0
            if payload:
                sys.path.insert(0, packet['runtime'])
                from maacore_screenshot import decode_maacore_image
                frame, source_size = decode_maacore_image(payload, 1920, 1080)
                path = user / 'maacore-frame.png'
                try:
                    frame.save(path)
                finally:
                    frame.close()
                result['native_source_size'] = list(source_size)
                result['saved_size'] = [1920, 1080]
                result['screenshot_path'] = str(path)
        print(json.dumps(result), flush=True)
        return 0 if connected and result.get('screenshot_bytes') else 2
    finally:
        del app


if __name__ == '__main__':
    raise SystemExit(main())
