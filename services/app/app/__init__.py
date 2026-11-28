"""服务包，定位仓库共享契约。"""
import sys
from pathlib import Path
for parent in Path(__file__).resolve().parents:
    if (parent / 'shared/contracts.py').exists():
        if str(parent) not in sys.path:sys.path.insert(0,str(parent))
        break
