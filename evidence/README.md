# 运行证据目录

测试和验收脚本在此写入原始结果。日志、JUnit、验收JSON、截图和本机文档校样属于运行产物，不纳入源码版本；本目录说明文件保留在Git中。

本机复现：

```sh
python -m pytest services/model/tests -q --junitxml=evidence/model-junit.xml
python -m pytest services/app/tests -q --junitxml=evidence/app-junit.xml
python scripts/export_contracts.py --check
python scripts/golden_check.py
```

`golden_check.py` 默认生成 `evidence/acceptance.json`，使用空临时库和临时端口，不依赖现有运行库。页面验收脚本另生成 `ui-smoke.json` 与 `ui-*.png`。

GitHub Actions会将本次运行结果上传为工作流产物。验收结论应注明对应提交、执行环境和工作流链接；需要归档的正式结果随提交材料另行保存。

`reports/` 下的Word和图表作为本地交付材料保留，由Git忽略。冻结输入及摘要仍由 `data/数据包/`、`config/params_calibrated_v1.csv` 和 `golden/manifest.json` 版本管理。
