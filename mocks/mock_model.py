# -*- coding: utf-8 -*-
"""模型服务 Mock（M1 契约评审用）：按 openapi-model.yaml 返回假过程线。

用法：python mocks/mock_model.py   （端口取配置 model_service.port）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "app"))

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.core.config import get_settings

app = FastAPI(title="model-mock")
MODEL_VERSION = "mock-0.1.0"


class SimReq(BaseModel):
    p_mm: list[float]
    em_mm: list[float]
    params: dict
    state0: dict


@app.get("/health")
def health():
    return {"status": "ok", "version": MODEL_VERSION, "model": "xaj-3source-mock"}


@app.post("/v1/simulate")
def simulate(req: SimReq):
    if len(req.p_mm) != len(req.em_mm) or not req.p_mm:
        raise HTTPException(422, "p_mm 与 em_mm 必须等长且非空")
    n = len(req.p_mm)
    # 假水文响应：降雨的指数平滑，仅用于链路联调
    q = []
    s = 0.0
    for p in req.p_mm:
        s = 0.6 * s + 2.0 * p
        q.append(round(s, 3))
    zero = [0.0] * n
    return {
        "q_cms": q,
        "q_in_cms": q,
        "qs_cms": q,
        "qi_cms": zero,
        "qg_cms": zero,
        "state_end": dict(req.state0),
        "model_version": MODEL_VERSION,
    }


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()["model_service"]
    uvicorn.run(app, host=cfg["host"], port=cfg["port"])
