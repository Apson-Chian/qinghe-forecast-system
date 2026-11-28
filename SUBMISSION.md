# 交付说明

项目仓库保存源码、测试、锁定依赖、部署定义、示例配置、冻结数据、SRS、完整OpenAPI和运维文档。

1. 按README选择Docker或Python原生路径启动，访问 `/ui/`，接口文档为 `/docs`。
2. 运行测试和 `scripts/golden_check.py` 生成当前提交的验收证据；CI结果在仓库Actions中查看。
3. `evidence/` 中的运行结果及 `reports/` 中的Word和图表由Git忽略，作为提交材料另行归档。Word报告仍保留在本机，目录在前、摘要在后。
4. 完整版本记录由Git保存；离线交付可用 `git bundle create qinghe-history.bundle --all` 导出全部分支和标签，并用 `git bundle verify` 校验。
5. 提交压缩包应排除虚拟环境、运行数据库、缓存和认证文件；正式文档及必要验收证据按课程要求另行加入。

教学身份令牌在README公开，仅用于本机演示。实际共享部署需替换身份映射。原M1 Mock保留为早期演示资料，当前验收使用真实双服务。
