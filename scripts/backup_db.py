"""使用 SQLite backup API，包含 WAL 中已提交记录，不直接复制运行中的 .db。"""
import argparse
import sqlite3
from pathlib import Path

def backup(source,destination):
    source=Path(source).resolve();destination=Path(destination).resolve()
    if source==destination:raise ValueError('源与目标不能相同')
    if destination.exists():raise FileExistsError('备份目标已存在，请换一个文件名')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(destination) as dst:
        src.backup(dst)
        if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('备份完整性失败')
    print(f'备份完成：{destination}')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('destination');a=p.parse_args();backup(a.source,a.destination)
