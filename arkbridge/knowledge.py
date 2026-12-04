"""Read-only knowledge retrieval and deterministic mastery material planning.

Game data is a versioned-by-hash snapshot, not a source of account state.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from types import ModuleType


TABLES = frozenset({
    'character_table', 'skill_table', 'item_table', 'stage_table', 'building_data',
    'uniequip_table', 'gacha_table', 'range_table', 'char_patch_table',
    'battle_equip_table', 'handbook_info_table', 'handbook_team_table',
    'activity_table', 'char_meta_table', 'enemy_handbook_table', 'zone_table',
})
NESTED = {
    'item_table': ('items',), 'stage_table': ('stages',),
    'building_data': ('workshopFormulas', 'manufactFormulas', 'shopFormulas', 'chars', 'buffs', 'rooms'),
    'uniequip_table': ('equipDict',), 'handbook_info_table': ('handbookDict',),
    'enemy_handbook_table': ('enemyData',), 'zone_table': ('zones',),
    'activity_table': ('basicInfo',), 'char_patch_table': ('patchChars',),
}


class Knowledge:
    def __init__(self, dataset_root: Path):
        self.root = Path(dataset_root).resolve()
        self._cache: dict[str, dict] = {}
        self._search_module = None

    def _table(self, table: str) -> dict:
        if table not in TABLES:
            raise ValueError(f'unsupported table: {table}')
        if table not in self._cache:
            p = self.root / 'data/raw/gamedata' / (table + '.json')
            value = json.loads(p.read_text(encoding='utf-8-sig'))
            if not isinstance(value, dict):
                raise ValueError(f'table must be an object: {table}')
            self._cache[table] = value
        return self._cache[table]

    def lookup(self, table: str, entity_id: str) -> dict:
        """Return an exact ID match, with a defensive copy of the cached entity."""
        data = self._table(table)
        if entity_id in data:
            value = data[entity_id]
        else:
            matches = [data[group][entity_id] for group in NESTED.get(table, ())
                       if isinstance(data.get(group), dict) and entity_id in data[group]]
            if not matches:
                raise KeyError(f'{table}: entity not found: {entity_id}')
            if len(matches) > 1:
                raise ValueError(f'{table}: ambiguous nested entity: {entity_id}')
            value = matches[0]
        if not isinstance(value, dict):
            raise ValueError(f'{table}: entity is not an object: {entity_id}')
        return deepcopy(value)

    def search(self, query: str, limit: int = 3) -> list:
        """Reuse the dataset's query implementation with a strictly read-only index."""
        if not isinstance(query, str):
            raise ValueError('query must be a string')
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError('limit must be an integer in 1..20')
        db = self.root / 'data/index/rag.sqlite'
        if not db.is_file():
            raise FileNotFoundError(f'existing retrieval index required: {db}')
        if self._search_module is None:
            source = self.root / 'scripts/search_rag.py'
            # Compile trusted local project code directly to avoid writing __pycache__
            # into the read-only source dataset as importlib would normally do.
            module = ModuleType('_arkbridge_dataset_search')
            module.__file__ = str(source)
            exec(compile(source.read_text(encoding='utf-8-sig'), str(source), 'exec'), module.__dict__)
            # query() calls connect(); replace it on this private module instance only.
            # The original script, index and dataset files are never changed.
            def readonly_connect(root):
                path = Path(root).resolve() / 'data/index/rag.sqlite'
                connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
                connection.execute('PRAGMA query_only=ON')
                return connection
            module.connect = readonly_connect
            self._search_module = module
        rows = self._search_module.query(self.root, query, limit, include_local=False)
        results = []
        for row in rows:
            chunk = row['chunk']
            result = {key: deepcopy(chunk[key]) for key in (
                'id', 'document_id', 'title', 'source_url', 'source_type',
                'source_version', 'retrieved_at', 'license', 'license_url',
                'source_file_sha256', 'char_start', 'char_end',
            ) if key in chunk}
            text = str(chunk.get('text') or chunk.get('content') or '')
            result.update(text=text[:900], score=row.get('score'), truncated=len(text)>900)
            results.append(result)
        return results

    @staticmethod
    def _counts(values: dict, label: str) -> Counter:
        if not isinstance(values, dict):
            raise ValueError(f'{label} must be an item_id/count object')
        result = Counter()
        for key, count in values.items():
            if not isinstance(key, str) or type(count) is not int or count < 0:
                raise ValueError(f'{label} requires string IDs and nonnegative integer counts')
            result[key] = count
        return result

    def plan_mastery(self, operator_id, skill_index: int, target_mastery: int,
                     current_mastery: int, inventory: dict, reserved: dict | None = None) -> dict:
        """Plan sequential costs; uncraftable deficits remain acquisition leaves.

        Results describe a hypothetical plan, never execute crafting, spend currency,
        assume room/stage unlocks, or treat random workshop outcomes as guaranteed.
        """
        if type(skill_index) is not int or not 1 <= skill_index <= 3:
            raise ValueError('skill_index must be in 1..3')
        if any(type(v) is not int or not 0 <= v <= 3 for v in (current_mastery, target_mastery)):
            raise ValueError('mastery levels must be integers in 0..3')
        if current_mastery >= target_mastery:
            raise ValueError('target_mastery must advance current_mastery')
        owned = self._counts(inventory, 'inventory')
        held = self._counts({} if reserved is None else reserved, 'reserved')
        stock = Counter({key: max(0, owned[key]-held[key]) for key in owned.keys() | held.keys()})
        operator = self.lookup('character_table', operator_id)
        skills = operator.get('skills') or []
        if skill_index > len(skills):
            raise ValueError('selected skill does not exist for this operator')
        skill = skills[skill_index-1]
        conditions = skill.get('levelUpCostCond') or []
        if len(conditions) < target_mastery:
            raise ValueError('mastery stages missing or unsupported for this skill')
        stages, total = [], Counter()
        for index in range(current_mastery, target_mastery):
            condition = conditions[index]
            costs = condition.get('levelUpCost')
            if not isinstance(costs, list):
                raise ValueError('mastery cost data missing')
            for cost in costs:
                total.update(self._counts({cost['id']: cost['count']}, 'stage cost'))
            stages.append({'from_mastery': index, 'target_mastery': index+1,
                           'costs': deepcopy(costs), 'unlock_condition': deepcopy(condition.get('unlockCond')),
                           'base_training_seconds': condition.get('lvlUpTime')})
        building = self._table('building_data')
        formulas = building.get('workshopFormulas', {})
        items = self._table('item_table').get('items', {})
        recipes = {}
        for key, formula in sorted(formulas.items()):
            output = formula.get('itemId')
            if output:
                recipes.setdefault(output, []).append((key, formula))
        leaf, crafts, warnings = Counter(), [], []

        def acquire(item_id, quantity, stack):
            consumed = min(stock[item_id], quantity)
            stock[item_id] -= consumed
            missing = quantity-consumed
            if not missing:
                return
            if item_id in stack:
                raise ValueError('recipe cycle: ' + ' -> '.join((*stack, item_id)))
            candidates = recipes.get(item_id, [])
            references = {str(r['formulaId']) for r in items.get(item_id, {}).get('buildingProductList', [])
                          if r.get('roomType') == 'WORKSHOP'}
            preferred = [r for r in candidates if r[0] in references]
            candidates = preferred or candidates
            if not candidates:
                leaf[item_id] += missing
                return
            if len(candidates)>1:
                warnings.append(f'multiple recipes for {item_id}; selected {candidates[0][0]} deterministically, not optimized')
            key, recipe = candidates[0]
            output_count = recipe.get('count')
            if type(output_count) is not int or output_count <= 0:
                raise ValueError(f'invalid recipe yield: {key}')
            batches = (missing+output_count-1)//output_count
            costs = Counter()
            for cost in recipe.get('costs', []):
                costs.update(self._counts({cost['id']:cost['count']*batches}, 'recipe cost'))
            gold = recipe.get('goldCost', 0)
            if type(gold) is not int or gold<0:
                raise ValueError(f'invalid gold cost: {key}')
            costs['4001'] += gold*batches
            for child, count in sorted(costs.items()):
                if count:
                    acquire(child, count, (*stack, item_id))
            stock[item_id] += batches*output_count-missing
            crafts.append({'formula_id': key, 'item_id': item_id, 'batches': batches,
                           'output_count': batches*output_count, 'costs': dict(+costs),
                           'workshop_ap_cost_raw': recipe.get('apCost', 0)*batches,
                           'workshop_ap_cost_unit': 'raw_gamedata_apCost',
                           'require_rooms': deepcopy(recipe.get('requireRooms', [])),
                           'require_stages': deepcopy(recipe.get('requireStages', []))})

        for item, count in sorted(total.items()):
            acquire(item, count, ())
        times = [s['base_training_seconds'] for s in stages]
        return {'operator_id': operator_id, 'operator_name': operator.get('name'),
                'skill_index': skill_index, 'skill_id': skill.get('skillId'),
                'current_mastery': current_mastery, 'target_mastery': target_mastery,
                'skill_unlock_condition': deepcopy(skill.get('unlockCond', skill.get('skillUnlockCond'))),
                'stages': stages, 'required': dict(total),
                'base_training_seconds': sum(times) if all(type(t) is int for t in times) else None,
                'crafts': crafts, 'leaf_shortages': dict(+leaf),
                'remaining_available': dict(stock), 'reserved': dict(held),
                'can_fund_plan': not bool(+leaf), 'warnings': warnings,
                'assumptions': ['Caller-supplied inventory and current mastery are not account-verified.',
                    'Workshop prerequisites and skill level 7 must be verified in game.',
                    'Training seconds are raw table base times; no assistant speed bonuses applied.',
                    'workshop_ap_cost_raw retains game-data apCost units; it is not displayed operator morale and no conversion ratio is assumed.',
                    'Workshop byproducts are excluded. Recipe choice is deterministic, not globally optimal.',
                    'Crafts are hypothetical prerequisite order; leaf shortages must be acquired first.'],
                'source': {'dataset_root': str(self.root), 'tables': ['character_table','building_data','item_table'],
                           'snapshot': 'local cached game-data snapshot; not live account state'}}
