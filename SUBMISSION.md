# 交付说明

提交包包含系统源码、Git历史、总结报告、技术文档、演示数据和验收结果。

最终交付版本以 `m4-final` 为准。源码、Git历史、持续集成结果和文件校验清单按同一提交归档；Word报告与验收材料随包提供。

1. 按README执行 `docker compose up --build --wait`，访问 `http://127.0.0.1:8000/ui/`。
2. `docs/SRS.md`说明需求，`docs/openapi.yaml`与`docs/openapi-model.yaml`为双服务接口，`docs/运维手册.md`说明配置、备份和恢复。
3. `docs/测试报告.md`记录测试方法与结果，`docs/验收对照.md`对应课件要求；验收材料包含JUnit、HTTP结果、页面截图和云端检查。
4. 离线恢复仓库：`git clone Git历史.bundle qinghe-restored`。
5. 校验压缩包：`python qinghe-forecast-system/scripts/package_submission.py --verify 压缩包路径`。

演示身份令牌见README。实际使用时配置身份映射和质控通知接收地址。
