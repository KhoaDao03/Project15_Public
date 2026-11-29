#!/usr/bin/env python3
"""Bot-only migration: cap stored display trades, never the accounting ledger."""
import argparse
import json
import os
from pathlib import Path
import sqlite3

LIMIT = 100


def install(db):
    """Caller owns transaction. Both future INSERT/REPLACE and UPDATE are covered."""
    for event, suffix in (('INSERT', 'insert'), ('UPDATE OF v', 'update')):
        db.execute(f'''
        CREATE TRIGGER IF NOT EXISTS discord_pnl_summary_cap_{suffix}
        AFTER {event} ON meta
        WHEN NEW.k = 'pnl' AND json_valid(NEW.v)
         AND json_type(NEW.v, '$.trades') = 'array'
         AND (SELECT count(DISTINCT json_extract(value, '$.ticker'))
              FROM json_each(NEW.v, '$.trades')) > {LIMIT}
        BEGIN
          UPDATE meta SET v = json_set(NEW.v, '$.trades', json((
            SELECT json_group_array(json(value)) FROM (
              SELECT value FROM json_each(NEW.v, '$.trades')
              WHERE json_extract(value, '$.ticker') IN (
                SELECT json_extract(value, '$.ticker') FROM json_each(NEW.v, '$.trades')
                GROUP BY json_extract(value, '$.ticker')
                ORDER BY max(CAST(key AS INTEGER)) DESC LIMIT {LIMIT}
              ) ORDER BY CAST(key AS INTEGER)
            )
          ))) WHERE k = 'pnl';
        END''')
    # Apply the same rule to the existing snapshot immediately.
    db.execute("UPDATE meta SET v=v WHERE k='pnl'")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--backup', required=True)
    args=parser.parse_args()
    database=Path(args.database).resolve(); backup=Path(args.backup).resolve()
    if not database.is_file() or backup.exists() or database==backup:
        raise SystemExit('Existing database and a new separate backup path required')
    os.umask(0o077)
    with sqlite3.connect(f'file:{database}?mode=rw',uri=True,timeout=5) as db:
        with sqlite3.connect(backup) as destination:
            db.backup(destination)
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT v FROM meta WHERE k='pnl'").fetchone()
        before=json.loads(row[0]) if row else {}
        install(db)
        row=db.execute("SELECT v FROM meta WHERE k='pnl'").fetchone()
        after=json.loads(row[0]) if row else {}
        count=len({t['ticker'] for t in after.get('trades',[])})
        if count > LIMIT or {k:v for k,v in before.items() if k!='trades'} != {k:v for k,v in after.items() if k!='trades'}:
            raise RuntimeError('Summary validation failed; migration rolled back')
        db.commit()
        print(json.dumps({'retained_markets':count,'other_summary_fields_unchanged':True,'backup':str(backup)}))


if __name__=='__main__':main()
