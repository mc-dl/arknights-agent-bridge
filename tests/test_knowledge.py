import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from arkbridge.knowledge import Knowledge


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.raw = self.root / 'data/raw/gamedata'
        self.raw.mkdir(parents=True)
        self.write('character_table', {'op': {'name': '测试', 'skills': [{
            'skillId': 'skill', 'unlockCond': {'phase': 'PHASE_1', 'level': 1},
            'levelUpCostCond': [
                {'unlockCond': {'phase': 'PHASE_2','level':1}, 'lvlUpTime': 28800,
                 'levelUpCost': [{'id': 'A','count': 2}]},
                {'unlockCond': {'phase': 'PHASE_2','level':1}, 'lvlUpTime': 57600,
                 'levelUpCost': [{'id': 'A','count': 3}]},
                {'unlockCond': {'phase': 'PHASE_2','level':1}, 'lvlUpTime': 86400,
                 'levelUpCost': [{'id': 'B','count': 2}]}]}]}})
        self.write('item_table', {'items': {'A': {'name':'甲', 'buildingProductList':[{'roomType':'WORKSHOP','formulaId':'1'}]}, 'B':{'name':'乙'}}})
        self.write('building_data', {'workshopFormulas': {'1': {'formulaId':'1','itemId':'A','count':2,'goldCost':10,'apCost':4,'costs':[{'id':'B','count':3}], 'requireRooms':[{'roomLevel':2}], 'extraOutcomeGroup':[{'itemId':'B','itemCount':100}]}}})
        self.k = Knowledge(self.root)

    def tearDown(self): self.tmp.cleanup()
    def write(self, table, value): (self.raw / (table+'.json')).write_text(json.dumps(value), encoding='utf-8')

    def test_exact_lookup_nested_and_caller_cannot_poison_cache(self):
        item = self.k.lookup('item_table','A'); self.assertEqual(item['name'], '甲')
        item['name']='bad'; self.assertEqual(self.k.lookup('item_table','A')['name'],'甲')

    def test_lookup_rejects_traversal_and_missing_entity(self):
        with self.assertRaises(ValueError): self.k.lookup('../character_table','op')
        with self.assertRaises(KeyError): self.k.lookup('character_table','absent')

    def test_stage_costs_accumulate_only_future_mastery_stages(self):
        p=self.k.plan_mastery('op',1,3,1,{'A':100,'B':100})
        self.assertEqual(p['required'], {'A':3,'B':2})
        self.assertEqual([s['target_mastery'] for s in p['stages']],[2,3])
        self.assertEqual(p['base_training_seconds'],144000)
        self.assertEqual(p['skill_unlock_condition'],{'phase':'PHASE_1','level':1})

    def test_reserved_stock_is_unavailable_and_recursion_uses_shared_inventory(self):
        inv={'A':4,'B':5,'4001':20}; reserved={'A':3}
        p=self.k.plan_mastery('op',1,3,0,inv,reserved)
        # Five A needed, only one available: two batches cost 6 B +20 LMD.
        # Two further B are a direct mastery cost; total B shortage =3.
        self.assertEqual(p['leaf_shortages'],{'B':3})
        self.assertEqual(p['crafts'][0]['batches'],2)
        self.assertEqual(p['crafts'][0]['output_count'],4)
        self.assertEqual(inv,{'A':4,'B':5,'4001':20})
        self.assertEqual(reserved,{'A':3})

    def test_recipe_rounding_credits_excess_output_and_ignores_byproduct(self):
        p=self.k.plan_mastery('op',1,1,0,{'A':1,'B':3,'4001':10})
        self.assertEqual(p['leaf_shortages'],{})
        self.assertEqual(p['remaining_available']['A'],1)
        self.assertEqual(p['remaining_available']['B'],0)
        self.assertEqual(p['crafts'][0]['workshop_ap_cost_raw'],4)
        self.assertEqual(p['crafts'][0]['workshop_ap_cost_unit'],'raw_gamedata_apCost')

    def test_missing_recipe_is_leaf_shortage(self):
        p=self.k.plan_mastery('op',1,3,2,{})
        self.assertEqual(p['leaf_shortages'],{'B':2})

    def test_recipe_cycle_is_rejected(self):
        self.write('building_data',{'workshopFormulas':{'1':{'itemId':'A','count':1,'costs':[{'id':'B','count':1}]},'2':{'itemId':'B','count':1,'costs':[{'id':'A','count':1}]}}})
        with self.assertRaisesRegex(ValueError,'cycle'): self.k.plan_mastery('op',1,1,0,{})

    def test_invalid_skill_mastery_and_inventory_are_rejected(self):
        for args in [(0,1,0),(2,1,0),(1,4,0),(1,1,2),(True,1,0)]:
            with self.subTest(args=args),self.assertRaises(ValueError): self.k.plan_mastery('op',*args,{})
        with self.assertRaises(ValueError):self.k.plan_mastery('op',1,1,0,{'B':-1})
        with self.assertRaises(ValueError):self.k.plan_mastery('op',1,1,0,{}, {'B':0.5})

    def test_search_calls_original_query_with_readonly_database_and_truncates(self):
        scripts=self.root/'scripts'; scripts.mkdir()
        scripts.joinpath('search_rag.py').write_text('import sqlite3\ndef query(root,text,limit,include_local=False):\n c=connect(root)\n try:\n  c.execute("CREATE TABLE forbidden(x)")\n except sqlite3.OperationalError:\n  pass\n else:\n  raise AssertionError("connection writable")\n c.close()\n return [{"score":-1,"chunk":{"id":"abc","text":"x"*1200,"source_url":"https://example.org","retrieved_at":"2026-01-01"}}]\n',encoding='utf8')
        p=self.root/'data/index/rag.sqlite';p.parent.mkdir(parents=True);sqlite3.connect(p).close()
        result=self.k.search('材料',1)
        self.assertEqual(len(result[0]['text']),900)
        self.assertEqual(result[0]['id'],'abc')
        self.assertEqual(result[0]['source_url'],'https://example.org')
        self.assertEqual(result[0]['retrieved_at'],'2026-01-01')
        connection=sqlite3.connect(p)
        try:self.assertEqual(len(connection.execute("SELECT name FROM sqlite_master").fetchall()),0)
        finally:connection.close()
        self.assertFalse((scripts/'__pycache__').exists())

    def test_missing_index_is_not_created(self):
        with self.assertRaises(FileNotFoundError):self.k.search('材料')
        self.assertFalse((self.root/'data/index').exists())


if __name__=='__main__': unittest.main()
