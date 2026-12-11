# 恩顿采购跟单工作台 · 项目开发硬性规则

1. **首读交接文档**：每次新开对话开始开发前，先阅读根目录的 `PROJECT_HANDOFF.md` 掌握完整业务与技术上下文。
2. **数据零污染**：`data/` 与 `uploads/` 为运行期生产数据，严禁修改 `.gitignore` 将其纳入 Git，也严禁在测试中直接污染生产数据库（测试必须使用 `tmp_path` 或临时目录）。
3. **品牌禁忌**：对外物料、界面与代码中严禁出现 `WiseGrand` 字样；默认系统名称为 `恩顿采购跟单工作台`（以 `settings.app_title` 为准）。
4. **改完必测再推**：任何涉及 `app/`、`static/`、`desktop/` 的修改，推送到远程仓库前必须先运行 `.venv\Scripts\python.exe -m pytest tests/test_parsers_and_api.py -v` 确保全部通过，然后再 `git push` 触发公司端实时热更新。
5. **代码与依赖约定**：
   - `app/parsers/grid_reader.py` 保持顶层导入 `openpyxl`、`xlrd`、`pypdf` 并及时释放句柄。
   - 新增 Python 第三方库时同步更新 `requirements.txt` 与 `requirements-server.txt`，公司端热更新会自动触发 `pip install`。
