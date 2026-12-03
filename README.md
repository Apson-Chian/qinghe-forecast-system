# 青河流域洪水预报系统

基于新安江三水源模型，支持数据入库与质控、预报计算、参数方案管理、历史复算和产品签发。业务服务与模型服务独立运行，通过 HTTP 通信。

## 启动

安装 Docker 和 Compose 后，在项目根目录运行：

```sh
docker compose up --build --wait
```

- 操作页面：http://127.0.0.1:8000/ui/
- 接口文档：http://127.0.0.1:8000/docs

首次启动会创建默认参数方案并导入四场数据，数据库保存在 `forecast_db` 数据卷中。停止服务用 `docker compose down`，数据卷会保留。

也可以使用 Python 3.13.9 在本机运行：

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt
.venv/bin/python scripts/run_local.py
```

该脚本同时启动业务服务和模型服务，按 `Ctrl+C` 停止。Windows 下将 `.venv/bin/python` 换为 `.venv\Scripts\python.exe`。

## 使用

页面需要填写身份令牌，刷新后需重新填写。本地演示提供两种身份：

| 令牌 | 权限 |
| --- | --- |
| `demo-forecaster-key` | 入库、起报、复算、集合预报和巡检 |
| `demo-manager-key` | 以上操作，以及方案维护、签发和发布 |

实际部署时通过 `QH_AUTH_TOKENS` 替换演示令牌，配置方法见[运维手册](docs/运维手册.md)。

1. 选择场次并入库，确认质控通过后起报。存在缺测或其他质控问题时，先订正数据再重新入库。
2. 在预报列表查看指标和模拟、实测过程线，可下载误差 CSV，也可按当时的输入重新计算。
3. 使用签发人令牌审核结果，依次签发、发布，再点击“下载产品”。
4. 在方案区填写完整参数创建新版本，激活前自动用四场冻结数据调用模型回归，通过后用于后续起报；失败保留原默认方案。归档默认方案前，先切换到其他方案。

数据文件缺失或与已入库摘要不一致时禁止新起报，历史复算仍使用冻结快照。

质控通知通过 `QH_QC_NOTIFICATIONS_WEBHOOK_URL` 配置接收地址；重复异常去重、失败按巡检周期重试，监控页展示通知状态。未配置地址时显示 `unconfigured`，不代表已经送达。

默认每 60 秒巡检一次，每天北京时间 08:00 对配置场次定时起报。`event2` 提供 15 个集合情景，可查看均值和经验分位区间。

## 检查

```sh
.venv/bin/python -m pytest services/model/tests -q
.venv/bin/python -m pytest services/app/tests -q
.venv/bin/python scripts/export_contracts.py --check
.venv/bin/python scripts/golden_check.py
```

最后一条命令会创建临时数据库、选择临时端口并启动两个服务，检查四场预报、复算、签发发布、集合及日报。结果写入 `evidence/acceptance.json`；任一场 DC 低于基线减 0.01 时返回失败。

每次推送和提交合并请求都会触发[自动检查](https://github.com/Apson-Chian/qinghe-forecast-system/actions)，包括测试、接口文档检查和容器验收。

## 目录

```text
services/app/       业务服务与操作页面
services/model/     新安江模型服务
shared/             模型请求、响应的公共定义
config/             运行配置和率定参数
data/数据包/        四场事件、初始状态及集合情景
golden/             回归基线与数据摘要
scripts/            启动、备份和检查脚本
docs/               需求、接口、运维及测试文档
```

配置入口为 `config/settings.yaml`，环境变量可覆盖业务配置。日志、数据库、虚拟环境、截图、Word 和打包文件不纳入 Git；正式报告和验收材料单独归档。

## 打包提交

全部修改提交、工作区干净后运行：

```sh
.venv/bin/python scripts/package_submission.py --output ../二期最终提交 --report reports/青河流域洪水预报系统_二期总结报告.docx --evidence-dir evidence/release_20261203
```

打包脚本从当前提交提取源码，附上完整 Git 历史、报告和指定验收材料，并检查文件摘要及历史恢复。输出目录必须在仓库外，已存在的目录不会覆盖。只需要源码和历史时，可以省略报告和验收目录参数。

拿到压缩包后可再次检查：

```sh
.venv/bin/python scripts/package_submission.py --verify ../二期最终提交/青河洪水预报系统_二期提交版.zip
```
