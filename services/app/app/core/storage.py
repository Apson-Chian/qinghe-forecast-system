# -*- coding: utf-8 -*-
"""SQLite 存储层：存储接口抽象的唯一实现（可替换为其他引擎）。

留痕纪律：input_snapshots / audit_log / forecast_series 三张表只提供 INSERT
与 SELECT 方法，代码中不存在 UPDATE/DELETE 路径（由测试断言源码）。
"""
import json
import sqlite3
import time
from contextlib import contextmanager
from functools import wraps
from threading import RLock
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    ingested_at TEXT NOT NULL,
    n_steps INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    t_idx INTEGER NOT NULL,
    time TEXT NOT NULL,
    p_areal_mm REAL,
    em_mm REAL,
    q_obs_cms REAL,
    flags TEXT NOT NULL DEFAULT '[]',
    UNIQUE(event_id, t_idx)
);
CREATE TABLE IF NOT EXISTS qc_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    time TEXT,
    column TEXT,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schemes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    params TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(name, version)
);
CREATE TABLE IF NOT EXISTS forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    scheme_id INTEGER NOT NULL,
    scheme_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    operator TEXT NOT NULL,
    model_version TEXT NOT NULL,
    snapshot_sha256 TEXT NOT NULL,
    metrics TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS forecast_series (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    forecast_id INTEGER NOT NULL,
    t_idx INTEGER NOT NULL,
    time TEXT NOT NULL,
    q_sim_cms REAL NOT NULL,
    q_obs_cms REAL
);
CREATE TABLE IF NOT EXISTS input_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    forecast_id INTEGER NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    forecast_id INTEGER NOT NULL,
    level TEXT NOT NULL,
    threshold_cms REAL NOT NULL,
    peak_cms REAL NOT NULL,
    pushed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ensembles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    scheme_id INTEGER NOT NULL,
    operator TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ensemble_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ensemble_id INTEGER NOT NULL,
    scenario TEXT NOT NULL,
    q_cms TEXT NOT NULL
);
"""


def transactional(fn):
    @wraps(fn)
    def wrapped(self,*args,**kwargs):
        with self.atomic():return fn(self,*args,**kwargs)
    return wrapped


class Storage:
    def __init__(self, db_path: str | Path):
        self._lock = RLock()
        self._depth = 0
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._commit()

    # ---------- 通用 ----------
    def _q(self, sql, args=()):
        with self._lock:
            return self._conn.execute(sql, args)

    def _qm(self, sql, seq):
        with self._lock:
            return self._conn.executemany(sql, seq)

    def close(self):
        self._conn.close()

    @staticmethod
    def _now():
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    # ---------- 观测与质控 ----------
    @transactional
    def upsert_event(self, event_id, n_steps):
        self._q("INSERT INTO events(event_id, ingested_at, n_steps) VALUES(?,?,?) "
                "ON CONFLICT(event_id) DO UPDATE SET ingested_at=excluded.ingested_at, "
                "n_steps=excluded.n_steps", (event_id, self._now(), n_steps))
        # 重入库幂等：观测与质控问题均由数据包重新推导，先清后写
        self._q("DELETE FROM observations WHERE event_id=?", (event_id,))
        self._q("DELETE FROM qc_issues WHERE event_id=?", (event_id,))
        self._commit()

    @transactional
    def insert_observations(self, rows):
        self._qm("INSERT INTO observations(event_id,t_idx,time,p_areal_mm,em_mm,"
                 "q_obs_cms,flags) VALUES(?,?,?,?,?,?,?)",
                 [(r["event_id"], r["t_idx"], r["time"], r["p_areal_mm"],
                   r["em_mm"], r["q_obs_cms"], json.dumps(r.get("flags", [])))
                  for r in rows])
        self._commit()

    @transactional
    def insert_qc_issues(self, issues):
        self._qm("INSERT INTO qc_issues(event_id,kind,time,column,detail,created_at) "
                 "VALUES(?,?,?,?,?,?)",
                 [(i["event_id"], i["kind"], i.get("time"), i.get("column"),
                   i["detail"], self._now()) for i in issues])
        self._commit()

    def get_observations(self, event_id):
        cur = self._q("SELECT * FROM observations WHERE event_id=? ORDER BY t_idx",
                      (event_id,))
        return [dict(r) for r in cur.fetchall()]

    def get_qc_issues(self, event_id=None):
        if event_id:
            cur = self._q("SELECT * FROM qc_issues WHERE event_id=? ORDER BY id",
                          (event_id,))
        else:
            cur = self._q("SELECT * FROM qc_issues ORDER BY id")
        return [dict(r) for r in cur.fetchall()]

    def list_events(self):
        return [dict(r) for r in self._q("SELECT * FROM events ORDER BY event_id")]

    # ---------- 方案 ----------
    @transactional
    def insert_scheme(self, name, version, status, params, note):
        cur = self._q("INSERT INTO schemes(name,version,status,params,note,created_at) "
                      "VALUES(?,?,?,?,?,?)",
                      (name, version, status, json.dumps(params), note, self._now()))
        self._commit()
        return cur.lastrowid

    def get_scheme(self, scheme_id):
        cur = self._q("SELECT * FROM schemes WHERE id=?", (scheme_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def get_scheme_by_name_version(self, name, version):
        cur = self._q("SELECT * FROM schemes WHERE name=? AND version=?",
                      (name, version))
        row = cur.fetchone()
        return dict(row) if row else None

    def list_schemes(self):
        return [dict(r) for r in self._q("SELECT * FROM schemes ORDER BY id")]

    @transactional
    def set_scheme_status(self, scheme_id, status):
        self._q("UPDATE schemes SET status=? WHERE id=?", (status, scheme_id))
        self._commit()

    # ---------- 预报与留痕（append-only 表只 INSERT） ----------
    @transactional
    def insert_snapshot(self, forecast_id, sha256, payload):
        # 内容寻址：同一输入快照只存一份，多次预报可复用（回放依据不变）
        self._q("INSERT OR IGNORE INTO input_snapshots(forecast_id,sha256,payload,"
                "created_at) VALUES(?,?,?,?)",
                (forecast_id, sha256, json.dumps(payload, ensure_ascii=False,
                                                 sort_keys=True), self._now()))
        cur = self._q("SELECT id FROM input_snapshots WHERE sha256=?", (sha256,))
        self._commit()
        return cur.fetchone()["id"]

    def get_snapshot(self, sha256):
        cur = self._q("SELECT * FROM input_snapshots WHERE sha256=?", (sha256,))
        row = cur.fetchone()
        return dict(row) if row else None

    @transactional
    def insert_forecast(self, fc):
        cur = self._q("INSERT INTO forecasts(event_id,scheme_id,scheme_version,status,"
                      "created_at,operator,model_version,snapshot_sha256,metrics,error) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (fc["event_id"], fc["scheme_id"], fc["scheme_version"],
                       fc["status"], fc["created_at"], fc["operator"],
                       fc["model_version"], fc["snapshot_sha256"],
                       json.dumps(fc.get("metrics")) if fc.get("metrics") else None,
                       fc.get("error")))
        self._commit()
        return cur.lastrowid

    @transactional
    def set_forecast_status(self, forecast_id, status):
        self._q("UPDATE forecasts SET status=? WHERE id=?", (status, forecast_id))
        self._commit()

    @transactional
    def insert_series(self, forecast_id, rows):
        self._qm("INSERT INTO forecast_series(forecast_id,t_idx,time,q_sim_cms,q_obs_cms) "
                 "VALUES(?,?,?,?,?)",
                 [(forecast_id, i, r["time"], r["q_sim_cms"], r.get("q_obs_cms"))
                  for i, r in enumerate(rows)])
        self._commit()

    def get_series(self, forecast_id):
        cur = self._q("SELECT * FROM forecast_series WHERE forecast_id=? ORDER BY t_idx",
                      (forecast_id,))
        return [dict(r) for r in cur.fetchall()]

    def get_forecast(self, forecast_id):
        cur = self._q("SELECT * FROM forecasts WHERE id=?", (forecast_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def list_forecasts(self, event_id=None, status=None):
        sql, args = "SELECT * FROM forecasts", []
        conds = []
        if event_id:
            conds.append("event_id=?")
            args.append(event_id)
        if status:
            conds.append("status=?")
            args.append(status)
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY id"
        return [dict(r) for r in self._q(sql, args)]

    # ---------- 审计（append-only） ----------
    @transactional
    def append_audit(self, actor, action, target, detail=None):
        self._q("INSERT INTO audit_log(ts,actor,action,target,detail) VALUES(?,?,?,?,?)",
                (self._now(), actor, action, target,
                 json.dumps(detail or {}, ensure_ascii=False)))
        self._commit()

    def list_audit(self, target=None):
        if target:
            cur = self._q("SELECT * FROM audit_log WHERE target=? ORDER BY id", (target,))
        else:
            cur = self._q("SELECT * FROM audit_log ORDER BY id")
        return [dict(r) for r in cur.fetchall()]

    # ---------- 预警 / 集合 ----------
    @transactional
    def insert_alert(self, forecast_id, level, threshold_cms, peak_cms, pushed):
        cur = self._q("INSERT INTO alerts(forecast_id,level,threshold_cms,peak_cms,"
                      "pushed,created_at) VALUES(?,?,?,?,?,?)",
                      (forecast_id, level, threshold_cms, peak_cms, int(pushed),
                       self._now()))
        self._commit()
        return cur.lastrowid

    def list_alerts(self, forecast_id=None):
        if forecast_id is not None:
            cur = self._q("SELECT * FROM alerts WHERE forecast_id=? ORDER BY id",
                          (forecast_id,))
        else:
            cur = self._q("SELECT * FROM alerts ORDER BY id")
        return [dict(r) for r in cur.fetchall()]

    @transactional
    def insert_ensemble(self, event_id, scheme_id, operator):
        cur = self._q("INSERT INTO ensembles(event_id,scheme_id,operator,created_at) "
                      "VALUES(?,?,?,?)", (event_id, scheme_id, operator, self._now()))
        self._commit()
        return cur.lastrowid

    @transactional
    def insert_ensemble_member(self, ensemble_id, scenario, q_cms):
        self._q("INSERT INTO ensemble_members(ensemble_id,scenario,q_cms) VALUES(?,?,?)",
                (ensemble_id, scenario, json.dumps(q_cms)))
        self._commit()

    def get_ensemble(self, ensemble_id):
        cur = self._q("SELECT * FROM ensembles WHERE id=?", (ensemble_id,))
        row = cur.fetchone()
        if not row:
            return None
        ens = dict(row)
        cur = self._q("SELECT * FROM ensemble_members WHERE ensemble_id=? ORDER BY id",
                      (ensemble_id,))
        ens["members"] = [dict(r) for r in cur.fetchall()]
        return ens


    def _commit(self):
        with self._lock:
            if not self._depth:self._conn.commit()

    @contextmanager
    def atomic(self):
        """同一业务变更统一提交或回滚，跨线程共享连接由 RLock 串行保护。"""
        with self._lock:
            outer = self._depth == 0
            if outer:self._conn.execute('BEGIN IMMEDIATE')
            self._depth += 1
            try:
                yield
                if outer:self._conn.commit()
            except BaseException:
                if outer:self._conn.rollback()
                raise
            finally:self._depth -= 1

    def _migrate(self):
        # v1 的观测列 NOT NULL 不允许保留缺测；仅迁移可订正的观测表。
        columns = self._conn.execute('PRAGMA table_info(observations)').fetchall()
        if any(row['name']=='p_areal_mm' and row['notnull'] for row in columns):
            self._conn.execute('ALTER TABLE observations RENAME TO observations_v1')
            table_sql=SCHEMA.split('CREATE TABLE IF NOT EXISTS observations')[1].split(';')[0]
            self._conn.execute('CREATE TABLE observations'+table_sql)
            self._conn.execute('INSERT INTO observations SELECT * FROM observations_v1')
            self._conn.execute('DROP TABLE observations_v1')
        self._conn.executescript("""
        CREATE TABLE IF NOT EXISTS ingest_sources(event_id TEXT PRIMARY KEY,csv_text TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ingest_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL,
            ts TEXT NOT NULL,n_steps INTEGER NOT NULL,received_steps INTEGER NOT NULL,valid_steps INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS products(forecast_id INTEGER PRIMARY KEY,payload TEXT NOT NULL,
            sha256 TEXT NOT NULL,signed_at TEXT NOT NULL,signed_by TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS publications(forecast_id INTEGER PRIMARY KEY,published_at TEXT NOT NULL,
            published_by TEXT NOT NULL,product_sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS deliveries(id INTEGER PRIMARY KEY AUTOINCREMENT,forecast_id INTEGER,
            ts TEXT NOT NULL,ok INTEGER NOT NULL,detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS inspections(id INTEGER PRIMARY KEY AUTOINCREMENT,ts TEXT NOT NULL,
            issues INTEGER NOT NULL,detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks(task_key TEXT PRIMARY KEY,status TEXT NOT NULL,
            created_at TEXT NOT NULL,forecast_id INTEGER,error TEXT);
        CREATE TABLE IF NOT EXISTS qc_notifications(id INTEGER PRIMARY KEY AUTOINCREMENT,
            issue_key TEXT NOT NULL UNIQUE,payload TEXT NOT NULL,status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,last_attempt_epoch REAL,
            created_at TEXT NOT NULL,delivered_at TEXT,last_error TEXT);
        """)
        for table in ['input_snapshots','forecast_series','audit_log','products','publications','deliveries','inspections','ingest_runs']:
            for action in ['UPDATE','DELETE']:
                self._conn.execute(f'CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action.lower()} '
                    f'BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,"immutable record"); END')
        # 老库若有多个默认方案，迁移时保留最新的一个，后续由唯一索引保证不变式。
        self._conn.execute("UPDATE schemes SET status='available' WHERE status='active' AND id != "
                           "(SELECT MAX(id) FROM schemes WHERE status='active')")
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active_scheme ON schemes(status) WHERE status='active'")
        self._conn.commit()

    def activate_scheme(self, scheme_id, actor):
        with self.atomic():
            sc=self.get_scheme(scheme_id)
            if not sc:raise LookupError('方案不存在')
            if sc['status']=='archived':raise ValueError('已归档方案不可激活；请创建新版本')
            for other in self.list_schemes():
                if other['status']=='active':self.set_scheme_status(other['id'],'available')
            self.set_scheme_status(scheme_id,'active')
            self.append_audit(actor,'scheme.activate',f"{sc['name']}#v{sc['version']}")
        return self.get_scheme(scheme_id)

    @transactional
    def insert_product(self, forecast_id, payload, sha, actor):
        self._q('INSERT INTO products VALUES(?,?,?,?,?)',
                (forecast_id,json.dumps(payload,ensure_ascii=False,allow_nan=False),sha,self._now(),actor))
        self._commit()

    def get_product(self, forecast_id):
        row=self._q('SELECT * FROM products WHERE forecast_id=?',(forecast_id,)).fetchone()
        return dict(row) if row else None

    def get_publication(self, forecast_id):
        row=self._q('SELECT * FROM publications WHERE forecast_id=?',(forecast_id,)).fetchone()
        return dict(row) if row else None

    @transactional
    def publish_product(self, forecast_id, actor, sha):
        self._q('INSERT INTO publications VALUES(?,?,?,?)',(forecast_id,self._now(),actor,sha))
        self._commit()

    @transactional
    def append_delivery(self,forecast_id,ok,detail):
        self._q('INSERT INTO deliveries(forecast_id,ts,ok,detail) VALUES(?,?,?,?)',
                (forecast_id,self._now(),int(ok),detail));self._commit()

    def list_deliveries(self,forecast_id):
        return [dict(r) for r in self._q('SELECT * FROM deliveries WHERE forecast_id=? ORDER BY id',(forecast_id,))]

    @transactional
    def append_inspection(self,issues,detail):
        self._q('INSERT INTO inspections(ts,issues,detail) VALUES(?,?,?)',
                (self._now(),issues,json.dumps(detail,ensure_ascii=False)));self._commit()

    def list_inspections(self):
        return [dict(r) for r in self._q('SELECT * FROM inspections ORDER BY id DESC LIMIT 100')]

    def claim_task(self,key):
        with self.atomic():
            cur=self._q("INSERT OR IGNORE INTO tasks(task_key,status,created_at) VALUES(?,'running',?)",(key,self._now()))
            return cur.rowcount == 1

    @transactional
    def finish_task(self,key,forecast_id=None,error=None):
        self._q('UPDATE tasks SET status=?,forecast_id=?,error=? WHERE task_key=?',
                ('failed' if error else 'success',forecast_id,error,key));self._commit()

    def list_tasks(self):
        return [dict(r) for r in self._q('SELECT * FROM tasks ORDER BY created_at DESC LIMIT 100')]

    @transactional
    def record_ingest(self,event_id,csv_text,sha256,rows):
        self._q('INSERT INTO ingest_sources VALUES(?,?,?) ON CONFLICT(event_id) DO UPDATE SET csv_text=excluded.csv_text,sha256=excluded.sha256',
            (event_id,csv_text,sha256))
        received=sum(all(r[k] is not None for k in ['p_areal_mm','em_mm','q_obs_cms']) for r in rows)
        valid=sum(not r['flags'] for r in rows)
        self._q('INSERT INTO ingest_runs(event_id,ts,n_steps,received_steps,valid_steps) VALUES(?,?,?,?,?)',
            (event_id,self._now(),len(rows),received,valid));self._commit()

    def get_ingest_source(self,event_id):
        row=self._q('SELECT * FROM ingest_sources WHERE event_id=?',(event_id,)).fetchone()
        return dict(row) if row else None

    def list_ingest_runs(self):
        return [dict(r) for r in self._q('SELECT * FROM ingest_runs ORDER BY id')]

    @transactional
    def enqueue_qc_notification(self,key,payload,configured):
        self._q('INSERT OR IGNORE INTO qc_notifications(issue_key,payload,status,created_at) VALUES(?,?,?,?)',
                (key,json.dumps(payload,ensure_ascii=False),'pending' if configured else 'unconfigured',self._now()))
        self._q("UPDATE qc_notifications SET status=?,attempts=0,last_attempt_epoch=NULL,"
                "delivered_at=NULL,last_error=NULL,created_at=? WHERE issue_key=? AND status='resolved'",
                ('pending' if configured else 'unconfigured',self._now(),key))
        return self._q('SELECT id FROM qc_notifications WHERE issue_key=?',(key,)).fetchone()['id']

    def claim_qc_notification(self,nid,retry_interval):
        with self.atomic():
            row=self._q('SELECT * FROM qc_notifications WHERE id=?',(nid,)).fetchone()
            now=time.time()
            if row['status']=='delivered':return False
            if row['last_attempt_epoch'] is not None and now-row['last_attempt_epoch']<retry_interval:return False
            self._q("UPDATE qc_notifications SET status='sending',attempts=attempts+1,last_attempt_epoch=? WHERE id=?",(now,nid))
            return True

    @transactional
    def finish_qc_notification(self,nid,ok,detail):
        self._q('UPDATE qc_notifications SET status=?,delivered_at=?,last_error=? WHERE id=?',
                ('delivered' if ok else 'failed',self._now() if ok else None,None if ok else detail,nid))

    @transactional
    def resolve_qc_notifications(self,current_key):
        self._q("UPDATE qc_notifications SET status='resolved' WHERE status IN ('pending','failed','unconfigured','delivered') "
                'AND (? IS NULL OR issue_key!=?)',(current_key,current_key))

    def list_qc_notifications(self):
        return [dict(r) for r in self._q('SELECT id,issue_key,status,attempts,created_at,delivered_at,last_error '
                                       'FROM qc_notifications ORDER BY id DESC LIMIT 100')]
