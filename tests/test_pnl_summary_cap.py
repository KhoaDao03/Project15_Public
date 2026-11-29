import importlib.util
import json
from pathlib import Path
import sqlite3
import unittest

spec=importlib.util.spec_from_file_location('cap',Path(__file__).parents[1]/'deploy/discord/cap_pnl_summary.py')
cap=importlib.util.module_from_spec(spec);spec.loader.exec_module(cap)

class SummaryRetentionTests(unittest.TestCase):
    def test_existing_and_future_reports_preserve_accounting_fields(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT NOT NULL)')
            db.execute('CREATE TABLE orders(id TEXT PRIMARY KEY,body TEXT)')
            db.execute("INSERT INTO orders VALUES ('old-order','untouched')")
            db.execute('PRAGMA recursive_triggers=ON')
            report=dict(trades=[dict(ticker=f'M{i}',realized_net='1') for i in range(105)],
                        all_time_realized_net='105',daily_realized_net='3',day_low='-51',
                        coverage={'old-order':{'filled':'1'}},order_pnl={'old-order':'1'},pending_settlements=['M0'])
            # Multiple scopes of the same retained market must all remain.
            report['trades'].insert(50,dict(ticker='M104',realized_net='2'))
            original=json.dumps(report)
            db.execute("INSERT INTO meta VALUES ('pnl',?)",(original,))
            cap.install(db)
            for write in (None, 'INSERT OR REPLACE INTO meta VALUES (\'pnl\',?)', "UPDATE meta SET v=? WHERE k='pnl'"):
                if write: db.execute(write,(original,))
                stored=json.loads(db.execute("SELECT v FROM meta WHERE k='pnl'").fetchone()[0])
                self.assertEqual(len({t['ticker'] for t in stored['trades']}),100)
                self.assertEqual(sum(t['ticker']=='M104' for t in stored['trades']),2)
                self.assertNotIn('M4',{t['ticker'] for t in stored['trades']})
                self.assertEqual({k:v for k,v in stored.items() if k!='trades'},{k:v for k,v in report.items() if k!='trades'})
                self.assertEqual(db.execute('SELECT * FROM orders').fetchall(),[('old-order','untouched')])
            db.execute("INSERT INTO meta VALUES ('other',?)",(original,))
            self.assertEqual(db.execute("SELECT v FROM meta WHERE k='other'").fetchone()[0],original)
            db.execute("UPDATE meta SET v=? WHERE k='pnl'",(json.dumps({'complete':False}),))
            self.assertEqual(json.loads(db.execute("SELECT v FROM meta WHERE k='pnl'").fetchone()[0]),{'complete':False})
            cap.install(db)  # Idempotent, including unavailable summaries.
