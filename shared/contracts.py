"""模型服务的请求与响应契约；数值边界为模型数学定义。"""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .configuration import runtime_settings

Nonnegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Fraction = Annotated[float, Field(ge=0, lt=1, allow_inf_nan=False)]

class Params(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    K: Positive
    WUM: Positive
    WLM: Positive
    WDM: Positive
    C: Fraction
    B: Positive
    IM: Fraction
    SM: Positive
    EX: Positive
    KI: Fraction
    KG: Fraction
    CS: Fraction
    CI: Fraction
    CG: Fraction
    KE: Positive
    X: Annotated[float, Field(ge=0, le=0.5)]

    @model_validator(mode='after')
    def source_coefficients(self):
        if self.KI + self.KG > 1:
            raise ValueError('KI+KG 必须不大于 1')
        return self

class State0(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    WU: Nonnegative
    WL: Nonnegative
    WD: Nonnegative
    S: Nonnegative
    QS: Nonnegative = 0.0
    QI: Nonnegative
    QG: Nonnegative

class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    p_mm: list[Nonnegative] = Field(min_length=1)
    em_mm: list[Nonnegative] = Field(min_length=1)
    params: Params
    state0: State0
    basin_area_km2: Positive = Field(default_factory=lambda: runtime_settings()['model']['basin_area_km2'])
    dt_hours: Positive = Field(default_factory=lambda: runtime_settings()['model']['dt_hours'])

    @model_validator(mode='after')
    def coherent_input(self):
        if len(self.p_mm) != len(self.em_mm):
            raise ValueError('P 与 EM 长度必须一致')
        k, x = self.params.KE, self.params.X
        if not k*x <= self.dt_hours/2 <= k*(1-x):
            raise ValueError('马斯京根要求 KE*X <= Δt/2 <= KE*(1-X)')
        return self

class SimulateResponse(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    q_cms: list[Nonnegative]
    q_in_cms: list[Nonnegative]
    qs_cms: list[Nonnegative]
    qi_cms: list[Nonnegative]
    qg_cms: list[Nonnegative]
    state_end: State0
    model_version: str
    model_build: str
    water_balance_max_mm: float
