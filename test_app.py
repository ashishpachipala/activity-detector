import csv
import tempfile
import unittest
from pathlib import Path
from app import Store, DEFAULTS
from detector import ActivityCapture, analyze

class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.folder=Path(self.temp.name); self.store=Store(self.folder)
    def tearDown(self):self.store.db.close(); self.temp.cleanup()
    def test_history_review_filter_export_and_reopen(self):
        self.store.add('2026-11-04T00:00:00+00:00','Pattern','regular clicking')
        self.store.add('2026-11-04T00:00:01+00:00','Activity','Scroll activity received')
        rows=self.store.history('CLICK','Pattern'); self.assertEqual(len(rows),1)
        self.store.review([rows[0][0]]); self.assertEqual(self.store.history('click')[0][-1],1)
        path=self.folder/'export.csv'; self.store.export(path)
        with path.open(encoding='utf-8-sig',newline='') as f:self.assertEqual(len(list(csv.DictReader(f))),2)
        self.store.db.close(); self.store=Store(self.folder); self.assertEqual(len(self.store.history()),2)
    def test_settings_validated_and_saved(self):
        values=dict(DEFAULTS,minimum_seconds=15,scroll_reversals=4)
        self.store.save_settings(values); self.assertEqual(self.store.settings(),values)
        with self.assertRaises(ValueError):self.store.save_settings(dict(values,minimum_seconds=0))
        events=[(i*.4,'scroll',(0,1 if i%2 else -1)) for i in range(20)]
        self.assertIsNone(analyze(None,events,values))
    def test_legacy_import_is_idempotent_and_preserves_file(self):
        path=self.folder/'old.csv'
        content='time_utc,status,observed_pattern\n2026-11-04T00:00:00+00:00,activity observed,scroll\n'
        path.write_text(content)
        self.assertEqual(self.store.import_legacy(path),1); self.assertEqual(self.store.import_legacy(path),0)
        self.assertEqual(path.read_text(),content)
    def test_invalid_import_rolls_back(self):
        path=self.folder/'bad.csv'
        path.write_text('time_utc,status,observed_pattern\n2026-11-04T00:00:00+00:00,activity observed,scroll\nbad,activity observed,scroll\n')
        with self.assertRaises(ValueError):self.store.import_legacy(path)
        self.assertEqual(self.store.history(),[])
    def test_database_not_overwritten_by_export(self):
        with self.assertRaises(ValueError):self.store.export(self.store.path)

if __name__=='__main__':unittest.main()
