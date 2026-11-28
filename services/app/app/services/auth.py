"""服务端令牌绑定身份；X-Operator-Role 不能授予权限。默认令牌仅供本地教学。"""
import secrets
from fastapi import HTTPException, Request
from ..core.config import get_settings


def identity(request:Request):
    raw=request.headers.get('Authorization','')
    token=raw[7:] if raw.startswith('Bearer ') else ''
    for expected,principal in get_settings()['auth']['tokens'].items():
        if token and secrets.compare_digest(token,expected):return principal
    raise HTTPException(401,'需要有效的 Bearer 令牌',headers={'WWW-Authenticate':'Bearer'})


def require_role(request:Request,roles=None):
    who=identity(request)
    if roles is not None and who['role'] not in roles:raise HTTPException(403,'当前身份无此操作权限')
    return who['actor']
