"""Bounded local composition; no automatic retry or inferred game completion.

DEPRECATED (2026-11-30): this module overlaps with the task layer
(``arkbridge/tasks.py`` + ``python -m arkbridge mcp``). It is kept for
compatibility for one release; new integrations must use the task/MCP entry.
"""
import time
import uuid

from .maa_runner import MaaRunner
from .runs import write_report
from .unified import smoke, scan


def run_workflow(config, *, modules=None, execute=False, timeout=180):
    modules = ['inventory', 'awards'] if modules is None else list(modules)
    if not modules or len(modules) != len(set(modules)) or set(modules) - {'inventory', 'awards'}:
        raise ValueError('Choose unique tasks from inventory and awards')
    if type(execute) is not bool:
        raise ValueError('execute must be boolean')
    runner = MaaRunner(config)
    report = dict(schema_version=1, run_id='workflow_' + uuid.uuid4().hex,
                  started_at=time.time(), status='preview', executed=False,
                  business_verified=False, plans=[runner.run(m, timeout=timeout) for m in modules],
                  results=[], scope='Bounded warehouse recognition and mission awards; not legacy V146 full daily',
                  resource_policy={'battles': False, 'crafting': False, 'mastery': False,
                                   'gacha': False, 'sanity_potions': False, 'originium': False})
    if not execute:
        return report
    directory = config.output_dir / report['run_id']
    directory.mkdir(parents=True)
    target = directory / 'report.json'
    report.update(report_path=str(target), record_path=str(target))

    def save():
        write_report(target, report)

    try:
        # Do not close/stop another GUI controller. Both preflight and every
        # MaaRunner task acquire/check their own existing controller boundary.
        if runner._gui_running():
            report['status'] = 'blocked_gui_running'
            return report
        report['status'] = 'checking'
        save()
        report['preflight'] = smoke(config)
        if not report['preflight']['ok']:
            report['status'] = 'blocked_preflight'
            return report
        for module in modules:
            report['status'] = 'running'
            report['active_module'] = module
            save()
            result = runner.run(module, execute=True, timeout=timeout)
            report['results'].append(result)
            report['executed'] |= result.get('executed', False)
            save()
            if result['status'] != 'chain_completed' or not result['chain_completed']:
                report['status'] = 'stopped_at_task'
                return report
            if module == 'inventory':
                from .inventory import export_inventory
                result['inventory_snapshot'] = export_inventory(result['run_dir'])
            # Reuse sealed before/after images; OCR failure never replays a
            # game effect. Text candidates do not certify material accuracy.
            observations = result.get('observations', {})
            result['ocr_evidence'] = {}
            for label, observation in observations.items():
                result['ocr_evidence'][label] = scan(config, observation['image'])
            if not {'before', 'after'} <= observations.keys():
                report['status'] = 'needs_evidence_review'
                return report
            save()
        report['status'] = 'chains_completed_needs_review'
        report.pop('active_module', None)
        return report
    except (KeyboardInterrupt, SystemExit):
        report['status'] = 'interrupted_needs_review'
        raise
    except Exception as exc:
        report.update(status='failed_needs_review', error=type(exc).__name__, detail=str(exc))
        return report
    finally:
        report['finished_at'] = time.time()
        save()
