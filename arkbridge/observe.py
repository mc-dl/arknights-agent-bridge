"""One fresh observation helper: capture and return the registered record."""
from .device import ControllerLease, Device


def fresh_observation(config) -> str:
    device = Device(config.adb_path, config.serial, config.output_dir / 'observations')
    with ControllerLease(config.output_dir):
        result = device.capture()
        result['observation_id'] = result['id']
        directory = config.output_dir / 'observation_registry'
        directory.mkdir(parents=True, exist_ok=True)
        import json
        (directory / (result['id'] + '.json')).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result['id']
