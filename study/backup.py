
import os
import sqlite3


def backup_database(db_path, backup_path):
    """备份 SQLite 数据库。"""

    if not os.path.exists(db_path):
        raise FileNotFoundError(f"数据库不存在：{db_path}")

    if os.path.abspath(db_path) == os.path.abspath(backup_path):
        raise ValueError("备份路径不能与原数据库路径相同")

    backup_dir = os.path.dirname(os.path.abspath(backup_path))
    os.makedirs(backup_dir, exist_ok=True)

    source_conn = sqlite3.connect(db_path)
    backup_conn = sqlite3.connect(backup_path)

    try:
        source_conn.backup(backup_conn)
    finally:
        backup_conn.close()
        source_conn.close()


def restore_database(backup_path, db_path):
    """从备份文件恢复 SQLite 数据库。"""

    if not os.path.exists(backup_path):
        raise FileNotFoundError(f"备份文件不存在：{backup_path}")

    if os.path.abspath(db_path) == os.path.abspath(backup_path):
        raise ValueError("恢复路径不能与备份路径相同")

    restore_dir = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(restore_dir, exist_ok=True)

    backup_conn = sqlite3.connect(backup_path)
    target_conn = sqlite3.connect(db_path)

    try:
        backup_conn.backup(target_conn)
    finally:
        target_conn.close()
        backup_conn.close()
