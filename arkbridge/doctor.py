"""Read-only installation, device, index and optional local model catalog checks."""
import os
import sqlite3
import subprocess

from .maa import admission_report
from .model import ModelConfig, probe_local_models


def doctor(config):
    result = {'mode': 'read_only', 'api_called': False, 'game_input_executed': False,
              'paths': {name: {'path': str(getattr(config, name)), 'exists': getattr(config, name).exists()}
                        for name in ('dataset_root', 'maa_project_root', 'mastery_project_root', 'adb_path')},
              'maa': admission_report(config),
              'model': {'model_id': os.environ.get('ARK_MODEL_ID', 'deepseek-flash'),
                        'DEEPSEEK_API_KEY_present': bool(os.environ.get('DEEPSEEK_API_KEY')),
                        'vision_configured': bool(config.vision_base_url and config.vision_model)}}
    if config.local_base_url or os.environ.get('ARK_LOCAL_MODEL_BASE_URL') or os.environ.get('ARK_MODEL_PROVIDER') == 'local':
        local_config = ModelConfig.from_provider(config, 'local')
        result['model']['local'] = probe_local_models(local_config)
    index = config.dataset_root / 'data/index/rag.sqlite'
    if index.is_file():
        try:
            db = sqlite3.connect(index.as_uri() + '?mode=ro', uri=True)
            try:
                db.execute('PRAGMA query_only=ON')
                result['rag'] = {'index': str(index), 'chunks': db.execute('SELECT COUNT(*) FROM chunks').fetchone()[0], 'read_only': True}
            finally:
                db.close()
        except sqlite3.Error as exc:
            result['rag'] = {'error': type(exc).__name__}
    else:
        result['rag'] = {'error': 'index_missing'}
    if config.adb_path.is_file():
        try:
            device_list = subprocess.run([str(config.adb_path), 'devices'], capture_output=True, check=True, timeout=15)
            lines = device_list.stdout.decode('utf-8', errors='replace').splitlines()
            devices = [line.split()[0] for line in lines if len(line.split()) == 2 and line.split()[1] == 'device']
            result['adb'] = {'connected_serials': devices, 'requested_serial': config.serial, 'target_connected': config.serial in devices}
            if config.serial in devices:
                pid = subprocess.run([str(config.adb_path), '-s', config.serial, 'shell', 'pidof', config.game_package], capture_output=True, timeout=10)
                result['adb']['game_process_present'] = bool(pid.returncode == 0 and pid.stdout.strip())
        except (OSError, subprocess.SubprocessError) as exc:
            result['adb'] = {'error': type(exc).__name__}
    return result
