"""装配入口；独立 QC 巡检与预报调度，所有后台任务均留痕。"""
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from .api.routes import router
from .core.config import REPO_ROOT, get_settings
from .core.storage import Storage
WEB_DIR=Path(__file__).resolve().parents[1]/'web'


def _cron_kwargs(expr):
    minute,hour,day,month,dow=expr.split()
    return dict(minute=minute,hour=hour,day=day,month=month,day_of_week=dow)


def _start_scheduler(app):
    from apscheduler.schedulers.background import BackgroundScheduler
    from .services import pipeline
    settings=get_settings();cfg=settings['scheduler']
    sched=BackgroundScheduler(timezone=cfg['timezone'])
    interval=float(settings['qc']['inspection_interval_s'])
    app.state.qc_running=interval>0
    if interval>0:
        def inspect():
            try:pipeline.inspect_data(app.state.storage)
            except Exception as e:app.state.storage.append_audit('scheduler','qc.failed','inspection',{'error':str(e)})
        sched.add_job(inspect,'interval',seconds=interval,max_instances=1,coalesce=True,id='qc')
    if cfg['enabled']:
        def job():
            bucket=datetime.now(ZoneInfo(cfg['timezone'])).strftime('%Y%m%d%H%M')
            for ev in cfg['events']:pipeline.scheduled_forecast(app.state.storage,ev,f'cron:{bucket}:{ev}')
        sched.add_job(job,'cron',**_cron_kwargs(cfg['cron']),max_instances=1,coalesce=True,id='forecast')
    if sched.get_jobs():sched.start();app.state.scheduler=sched
    return bool(cfg['enabled'])


@asynccontextmanager
async def lifespan(app):
    p=Path(get_settings()['app']['db_path'])
    app.state.storage=Storage(p if p.is_absolute() else REPO_ROOT/p)
    try:
        app.state.scheduler_running=_start_scheduler(app)
        yield
    finally:
        sched=getattr(app.state,'scheduler',None)
        if sched:sched.shutdown(wait=True)
        app.state.storage.close()


app=FastAPI(title=get_settings()['app']['title'],version='2.1.0',lifespan=lifespan,
    description='教学版：入库质控、HTTP 模型调用、签发发布和不可变快照复算。')
app.include_router(router)
app.mount('/ui',StaticFiles(directory=str(WEB_DIR),html=True),name='ui')
