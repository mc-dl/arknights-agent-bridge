"""Non-secret local configuration. Relative paths are relative to the JSON file."""
from dataclasses import dataclass, fields
import json
from pathlib import Path


@dataclass
class Config:
    dataset_root: Path = Path('external/arknights-dataset')
    maa_project_root: Path = Path('external/maa-arknights-ai-automation')
    mastery_project_root: Path = Path('external/arknights-bluestacks-mastery')
    maa_install_dir: Path = Path('C:/path/to/MAA-win-x64')
    adb_path: Path = Path('C:/Program Files/BlueStacks_nxt/HD-Adb.exe')
    serial: str = '127.0.0.1:5555'
    # LDPlayer 截图增强（MaaCore LDExtras）：安装路径 + 实例编号；留空则只用 ADB 截图
    ldplayer_path: str = ''
    ldplayer_index: int = -1
    game_package: str = 'com.hypergryph.arknights'
    output_dir: Path = Path(__file__).resolve().parent.parent / 'data/runs'
    server: str = 'CN'
    timezone: str = 'Asia/Shanghai'
    reset_hour: int = 4
    vision_base_url: str = ''
    vision_model: str = ''
    vision_api_key_env: str = 'ARK_VISION_API_KEY'
    local_base_url: str = ''
    local_model: str = ''
    local_api_key_env: str = ''

    def __post_init__(self):
        for name in ('dataset_root', 'maa_project_root', 'mastery_project_root',
                     'maa_install_dir', 'adb_path', 'output_dir'):
            setattr(self, name, Path(getattr(self, name)).resolve())
        for name in ('local_base_url', 'local_model', 'local_api_key_env'):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f'{name} must be text')
            setattr(self, name, getattr(self, name).strip())
        if self.ldplayer_path:
            setattr(self, 'ldplayer_path', str(Path(self.ldplayer_path).resolve()))
        if type(self.ldplayer_index) is not int or self.ldplayer_index < -1:
            raise ValueError('ldplayer_index must be -1 or a non-negative integer')
        if type(self.reset_hour) is not int or not 0 <= self.reset_hour <= 23:
            raise ValueError('reset_hour must be in 0..23')
        for name in ('serial', 'server', 'timezone', 'game_package', 'vision_api_key_env'):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f'{name} must be nonempty text')

    @classmethod
    def load(cls, path):
        path = Path(path).resolve()
        values = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(values, dict):
            if not isinstance(values.pop('_comment_local_model', ''), str):
                raise ValueError('_comment_local_model must be text')
        if not isinstance(values, dict) or set(values) - {f.name for f in fields(cls)}:
            raise ValueError('Configuration must contain only documented non-secret fields')
        for name in ('dataset_root', 'maa_project_root', 'mastery_project_root',
                     'maa_install_dir', 'adb_path', 'output_dir'):
            if name in values:
                p = Path(values[name])
                values[name] = p if p.is_absolute() else path.parent / p
        if values.get('ldplayer_path'):
            p = Path(values['ldplayer_path'])
            values['ldplayer_path'] = str(p if p.is_absolute() else path.parent / p)
        return cls(**values)
