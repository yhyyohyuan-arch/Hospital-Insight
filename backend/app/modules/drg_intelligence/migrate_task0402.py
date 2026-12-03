"""
Lossless, rollback-capable SQLite migration for Task 04.0.2:
1. Adds DB-level partial unique index `uq_drg_intel_case_current_group` on `drg_intel_case_groupings(case_id) WHERE is_current = 1`.
2. Migrates monetary columns in `drg_intel_groups`, `drg_intel_settlements`, and `drg_intel_expense_items` from FLOAT to NUMERIC(14, 2) via safe table rebuild WITHOUT deleting or regenerating existing data.

Usage:
  python -m app.modules.drg_intelligence.migrate_task0402           # run migration
  python -m app.modules.drg_intelligence.migrate_task0402 --rollback # restore from backup
"""

import shutil
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

from app.core.config import PROJECT_ROOT

DB_PATH = PROJECT_ROOT / "data" / "hospital_insight.db"
BACKUP_PATH = PROJECT_ROOT / "data" / "hospital_insight.db.bak.task0402"


def _snapshot_metrics(conn: sqlite3.Connection) -> dict:
    return {
        "drg_intel_groups": conn.execute("SELECT COUNT(*) FROM drg_intel_groups").fetchone()[0],
        "drg_intel_cases": conn.execute("SELECT COUNT(*) FROM drg_intel_cases").fetchone()[0],
        "drg_intel_case_groupings": conn.execute("SELECT COUNT(*) FROM drg_intel_case_groupings").fetchone()[0],
        "drg_intel_settlements": conn.execute("SELECT COUNT(*) FROM drg_intel_settlements").fetchone()[0],
        "drg_intel_expense_items": conn.execute("SELECT COUNT(*) FROM drg_intel_expense_items").fetchone()[0],
        "expense_items_sum": str(sum(Decimal(str(r[0])) for r in conn.execute("SELECT raw_amount FROM drg_intel_expense_items").fetchall())),
        "settlements_cost_sum": str(sum(Decimal(str(r[0])) for r in conn.execute("SELECT actual_total_cost FROM drg_intel_settlements WHERE actual_total_cost IS NOT NULL").fetchall())),
        "settlements_payable_sum": str(sum(Decimal(str(r[0])) for r in conn.execute("SELECT drg_payable FROM drg_intel_settlements WHERE drg_payable IS NOT NULL").fetchall())),
    }


def rollback_from_backup(db_path: Path = DB_PATH, backup_path: Path = BACKUP_PATH) -> None:
    if not backup_path.exists():
        raise FileNotFoundError(f"未找到备份文件：{backup_path}")
    shutil.copy2(backup_path, db_path)
    print(f"ROLLBACK_SUCCESS: restored {db_path} from {backup_path}")


def run_migration(db_path: Path = DB_PATH, backup_path: Path = BACKUP_PATH) -> dict:
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在：{db_path}")

    if not backup_path.exists():
        shutil.copy2(db_path, backup_path)

    conn = sqlite3.connect(str(db_path))
    conn.isolation_level = None
    try:
        # 1. Pre-check duplicate current groupings (MUST abort if any exist)
        dups = conn.execute(
            "SELECT case_id, COUNT(*) FROM drg_intel_case_groupings WHERE is_current = 1 GROUP BY case_id HAVING COUNT(*) > 1"
        ).fetchall()
        if dups:
            raise RuntimeError(f"检出 {len(dups)} 例重复当前分组，已中止迁移：{dups[:5]}")

        before = _snapshot_metrics(conn)

        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")

        # 2. Create DB-level partial unique index for current grouping
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_drg_intel_case_current_group
            ON drg_intel_case_groupings (case_id)
            WHERE is_current = 1
            """
        )

        # 3. Lossless rebuild of drg_intel_groups (benchmark_rate -> NUMERIC(14, 2))
        conn.execute(
            """
            CREATE TABLE drg_intel_groups_new (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                drg_code VARCHAR(32) NOT NULL,
                drg_name VARCHAR(160) NOT NULL,
                drg_version VARCHAR(32) NOT NULL,
                mdc_code VARCHAR(16) NOT NULL,
                department_id INTEGER NOT NULL,
                base_weight FLOAT NOT NULL,
                benchmark_rate NUMERIC(14, 2) NOT NULL,
                benchmark_los INTEGER NOT NULL,
                is_surgical BOOLEAN NOT NULL,
                is_active BOOLEAN NOT NULL,
                CONSTRAINT uq_drg_intel_code_ver UNIQUE (drg_code, drg_version),
                FOREIGN KEY(department_id) REFERENCES departments (id)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO drg_intel_groups_new
            SELECT id, drg_code, drg_name, drg_version, mdc_code, department_id,
                   base_weight, ROUND(benchmark_rate, 2), benchmark_los, is_surgical, is_active
            FROM drg_intel_groups
            """
        )
        conn.execute("DROP TABLE drg_intel_groups")
        conn.execute("ALTER TABLE drg_intel_groups_new RENAME TO drg_intel_groups")
        conn.execute("CREATE INDEX ix_drg_intel_groups_drg_code ON drg_intel_groups (drg_code)")
        conn.execute("CREATE INDEX ix_drg_intel_groups_department_id ON drg_intel_groups (department_id)")

        # 4. Lossless rebuild of drg_intel_settlements (drg_payable, actual_total_cost, drg_balance -> NUMERIC(14, 2))
        conn.execute(
            """
            CREATE TABLE drg_intel_settlements_new (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL UNIQUE,
                drg_payable NUMERIC(14, 2),
                actual_total_cost NUMERIC(14, 2),
                drg_balance NUMERIC(14, 2),
                surplus_ratio_pct FLOAT,
                settlement_status VARCHAR(32) NOT NULL,
                calc_rule_version VARCHAR(32) NOT NULL,
                source_dataset VARCHAR(64) NOT NULL,
                data_version VARCHAR(32) NOT NULL,
                FOREIGN KEY(case_id) REFERENCES drg_intel_cases (id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            INSERT INTO drg_intel_settlements_new
            SELECT id, case_id,
                   CASE WHEN drg_payable IS NULL THEN NULL ELSE ROUND(drg_payable, 2) END,
                   CASE WHEN actual_total_cost IS NULL THEN NULL ELSE ROUND(actual_total_cost, 2) END,
                   CASE WHEN drg_balance IS NULL THEN NULL ELSE ROUND(drg_balance, 2) END,
                   surplus_ratio_pct, settlement_status, calc_rule_version, source_dataset, data_version
            FROM drg_intel_settlements
            """
        )
        conn.execute("DROP TABLE drg_intel_settlements")
        conn.execute("ALTER TABLE drg_intel_settlements_new RENAME TO drg_intel_settlements")
        conn.execute("CREATE UNIQUE INDEX ix_drg_intel_settlements_case_id ON drg_intel_settlements (case_id)")

        # 5. Lossless rebuild of drg_intel_expense_items (raw_amount, unit_price -> NUMERIC(14, 2))
        conn.execute(
            """
            CREATE TABLE drg_intel_expense_items_new (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                raw_item_name VARCHAR(160) NOT NULL,
                raw_subject VARCHAR(64) NOT NULL,
                raw_amount NUMERIC(14, 2) NOT NULL,
                unit_price NUMERIC(14, 2) NOT NULL,
                quantity FLOAT NOT NULL,
                occurred_date DATE,
                standard_category VARCHAR(64) NOT NULL,
                sub_category VARCHAR(64) NOT NULL,
                is_unclassified BOOLEAN NOT NULL,
                classification_rule_version VARCHAR(32) NOT NULL,
                source_dataset VARCHAR(64) NOT NULL,
                source_record_id VARCHAR(64) NOT NULL,
                data_version VARCHAR(32) NOT NULL,
                created_at DATETIME NOT NULL,
                FOREIGN KEY(case_id) REFERENCES drg_intel_cases (id) ON DELETE CASCADE,
                FOREIGN KEY(category_id) REFERENCES drg_intel_expense_categories (id)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO drg_intel_expense_items_new
            SELECT id, case_id, category_id, raw_item_name, raw_subject,
                   ROUND(raw_amount, 2), ROUND(unit_price, 2), quantity, occurred_date,
                   standard_category, sub_category, is_unclassified,
                   classification_rule_version, source_dataset, source_record_id, data_version, created_at
            FROM drg_intel_expense_items
            """
        )
        conn.execute("DROP TABLE drg_intel_expense_items")
        conn.execute("ALTER TABLE drg_intel_expense_items_new RENAME TO drg_intel_expense_items")
        conn.execute("CREATE INDEX ix_drg_intel_expense_items_case_id ON drg_intel_expense_items (case_id)")
        conn.execute("CREATE INDEX ix_drg_intel_expense_items_category_id ON drg_intel_expense_items (category_id)")
        conn.execute("CREATE INDEX ix_drg_intel_expense_items_standard_category ON drg_intel_expense_items (standard_category)")
        conn.execute("CREATE INDEX ix_drg_intel_expense_items_is_unclassified ON drg_intel_expense_items (is_unclassified)")

        # 6. Verify FK integrity and lossless totals before committing
        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise RuntimeError(f"外键校验失败：{fk_errors[:5]}")

        after = _snapshot_metrics(conn)
        if before != after:
            raise RuntimeError(f"迁移前后数据核对不一致！before={before}, after={after}")

        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys=ON")
        return {"status": "migrated_losslessly", "before": before, "after": after}
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    if "--rollback" in sys.argv:
        rollback_from_backup()
    else:
        res = run_migration()
        print("MIGRATION_RESULT:", res)
