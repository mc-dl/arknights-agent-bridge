"""MAA admission information; does not load a DLL, attach a device or start tasks."""
from pathlib import Path


def admission_report(config):
    root = Path(config.maa_project_root)
    entry = root / 'skill/runtime/run_daily_v146.py'
    install = Path(config.maa_install_dir)
    return {
        'mode': 'admission_only', 'executed': False, 'execution_ready': False,
        'finite_adapter': {'implemented': True, 'modules': ['inventory', 'awards'],
                           'default_mode': 'preview', 'real_dll_execution_verified': False,
                           'verification_scope': 'Admission checks do not inspect or certify any execution run; see run-scoped reports.'},
        'legacy_entry_exists': entry.is_file(), 'legacy_entry': str(entry),
        'maa_install_dir': str(install),
        'maa_exe_exists': (install / 'MAA.exe').is_file(),
        'maa_core_exists': (install / 'MaaCore.dll').is_file(),
        'python_wrapper_exists': (install / 'Python/asst/asst.py').is_file(),
        'target': {'emulator': 'BlueStacks', 'adb': str(config.adb_path), 'serial': config.serial},
        'blockers': [
            'Legacy run_daily uses MuMu environment contracts; BlueStacks adaptation is not verified.',
            'Existing MAA GUI activity and control handoff must be checked before any execution.',
            'Full daily budgets, event/mastery/crafting workflows and business verification are not connected in this phase.'
        ],
        'recommended_adapter': 'Dedicated MaaCore subprocess with explicit BlueStacks config, isolated user_dir and shared controller lease.',
        'cooperation_reply_actions': ['recheck', 'stop'],
        'references': [str(root / 'skill/references/receiver-integration.md'),
                       str(root / 'ark_host/cooperation_v1.py')],
    }
