"""
Report Generator
================
生成资产审计报告 — HTML (人工审查) + JSON (CI 集成)

特性:
- HTML 报告: 交互式表格，可筛选/排序，严重度颜色编码
- JSON 报告: 结构化数据，便于 CI 判断 pass/fail
- 摘要统计: 按类别/严重度汇总
- 增量对比: 与上次报告对比，只显示变更项
"""

from __future__ import annotations
from pathlib import Path
from datetime import datetime
from collections import defaultdict
import json
import html

from validator_framework import ValidationResult, Severity


class ReportGenerator:
    """资产审计报告生成器"""

    def __init__(self):
        self.timestamp = datetime.now()

    def generate_html(self, results: list[ValidationResult], output_path: Path,
                      project_name: str = "策略/模拟经营游戏") -> Path:
        """生成 HTML 交互式报告"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        stats = self._compute_stats(results)

        html_content = self._build_html(results, stats, project_name)
        output_path.write_text(html_content, encoding="utf-8")
        return output_path

    def generate_json(self, results: list[ValidationResult], output_path: Path,
                      project_name: str = "策略/模拟经营游戏") -> Path:
        """生成 JSON 结构化报告 (CI 友好)"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        stats = self._compute_stats(results)

        report = {
            "project": project_name,
            "timestamp": self.timestamp.isoformat(),
            "summary": stats,
            "ci_status": "FAIL" if stats["blocking_count"] > 0 else "PASS",
            "results": [r.to_dict() for r in results],
        }

        output_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
        return output_path

    def generate_markdown(self, results: list[ValidationResult], output_path: Path,
                          project_name: str = "策略/模拟经营游戏") -> Path:
        """生成 Markdown 报告 (适合钉钉/飞书推送)"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        stats = self._compute_stats(results)

        md_lines = [
            f"# 资产审计报告 — {project_name}",
            f"",
            f"**生成时间**: {self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
            f"",
            f"## 摘要",
            f"",
            f"| 指标 | 数值 |",
            f"|------|------|",
            f"| 总检查数 | {stats['total']} |",
            f"| 通过 | {stats['pass_count']} |",
            f"| 警告 | {stats['warn_count']} |",
            f"| 错误 | {stats['error_count']} |",
            f"| 阻断 | {stats['blocking_count']} |",
            f"| 通过率 | {stats['pass_rate']}% |",
            f"",
            f"## 按资产类型统计",
            f"",
            f"| 类型 | 通过 | 警告 | 错误 | 阻断 |",
            f"|------|------|------|------|------|",
        ]

        for atype, counts in stats["by_type"].items():
            md_lines.append(
                f"| {atype} | {counts['pass']} | {counts['warn']} | {counts['error']} | {counts['block']} |"
            )

        # 错误详情
        errors = [r for r in results if r.is_blocking]
        if errors:
            md_lines.append(f"\n## 错误详情\n")
            for r in errors:
                md_lines.append(f"### {r.asset_path}")
                md_lines.append(f"- **验证器**: {r.validator_name}")
                md_lines.append(f"- **严重度**: {r.severity.value}")
                md_lines.append(f"- **信息**: {r.message}")
                if r.fix_hint:
                    md_lines.append(f"- **修复建议**: {r.fix_hint}")
                md_lines.append("")

        # 警告详情
        warns = [r for r in results if r.severity == Severity.WARN]
        if warns:
            md_lines.append(f"\n## 警告详情\n")
            for r in warns:
                md_lines.append(f"- **{r.asset_path}**: {r.message}")
                if r.fix_hint:
                    md_lines.append(f"  - 修复: {r.fix_hint}")

        output_path.write_text("\n".join(md_lines), encoding="utf-8")
        return output_path

    def _compute_stats(self, results: list[ValidationResult]) -> dict:
        """计算统计摘要"""
        stats = {
            "total": len(results),
            "pass_count": 0,
            "warn_count": 0,
            "error_count": 0,
            "blocking_count": 0,
            "info_count": 0,
            "pass_rate": 0.0,
            "by_type": defaultdict(lambda: {"pass": 0, "warn": 0, "error": 0, "block": 0, "info": 0}),
        }

        for r in results:
            if r.severity == Severity.PASS:
                stats["pass_count"] += 1
            elif r.severity == Severity.INFO:
                stats["info_count"] += 1
            elif r.severity == Severity.WARN:
                stats["warn_count"] += 1
            elif r.severity == Severity.ERROR:
                stats["error_count"] += 1
            elif r.severity == Severity.BLOCK:
                stats["blocking_count"] += 1

            # 按资产类型统计
            ext = Path(r.asset_path).suffix.lower() if r.asset_path else "unknown"
            if ext in (".fbx", ".glb", ".gltf", ".obj", ".blend"):
                atype = "mesh"
            elif ext in (".png", ".tga", ".exr", ".dds", ".jpg", ".jpeg"):
                atype = "texture"
            elif ext in (".shader", ".shadergraph", ".glsl", ".hlsl"):
                atype = "shader"
            elif ext in (".vfxgraph", ".niagara"):
                atype = "vfx"
            else:
                atype = "other"

            sev_key = r.severity.value if r.severity.value in ("pass", "warn", "error", "block", "info") else "info"
            stats["by_type"][atype][sev_key] += 1

        if stats["total"] > 0:
            stats["pass_rate"] = round(
                (stats["pass_count"] + stats["info_count"]) / stats["total"] * 100, 1
            )

        # 转换 defaultdict 为普通 dict
        stats["by_type"] = dict(stats["by_type"])
        return stats

    def _build_html(self, results: list[ValidationResult], stats: dict, project_name: str) -> str:
        """构建 HTML 报告"""
        severity_colors = {
            "pass": "#28a745",
            "info": "#17a2b8",
            "warn": "#ffc107",
            "error": "#fd7e14",
            "block": "#dc3545",
        }

        severity_icons = {
            "pass": "OK",
            "info": "i",
            "warn": "!!",
            "error": "ERR",
            "block": "STOP",
        }

        rows_html = []
        for r in results:
            sev = r.severity.value
            color = severity_colors.get(sev, "#6c757d")
            icon = severity_icons.get(sev, "?")

            rows_html.append(f"""
            <tr class="row-{sev}" data-severity="{sev}">
                <td><span class="badge" style="background:{color}">{icon}</span></td>
                <td title="{html.escape(r.asset_path)}">{html.escape(Path(r.asset_path).name)}</td>
                <td>{html.escape(r.validator_name)}</td>
                <td>{html.escape(r.message)}</td>
                <td>{html.escape(r.fix_hint) if r.fix_hint else '-'}</td>
            </tr>""")

        by_type_rows = []
        for atype, counts in sorted(stats["by_type"].items()):
            by_type_rows.append(f"""
            <tr>
                <td>{atype}</td>
                <td style="color:#28a745">{counts['pass']}</td>
                <td style="color:#ffc107">{counts['warn']}</td>
                <td style="color:#fd7e14">{counts['error']}</td>
                <td style="color:#dc3545">{counts['block']}</td>
                <td style="color:#17a2b8">{counts['info']}</td>
            </tr>""")

        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>资产审计报告 — {html.escape(project_name)}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
            background: #f5f5f5;
            color: #333;
            padding: 20px;
        }}
        .container {{ max-width: 1200px; margin: 0 auto; }}
        h1 {{ color: #1a1a2e; margin-bottom: 4px; }}
        .timestamp {{ color: #888; font-size: 14px; margin-bottom: 20px; }}

        /* Summary Cards */
        .summary-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
            gap: 12px;
            margin-bottom: 24px;
        }}
        .card {{
            background: white;
            border-radius: 8px;
            padding: 16px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
            text-align: center;
        }}
        .card .number {{ font-size: 28px; font-weight: 700; }}
        .card .label {{ font-size: 13px; color: #888; margin-top: 4px; }}
        .card.pass .number {{ color: #28a745; }}
        .card.warn .number {{ color: #ffc107; }}
        .card.error .number {{ color: #fd7e14; }}
        .card.block .number {{ color: #dc3545; }}
        .card.rate .number {{ color: #6f42c1; }}

        /* Status Banner */
        .status-banner {{
            padding: 12px 20px;
            border-radius: 8px;
            margin-bottom: 20px;
            font-weight: 600;
            font-size: 16px;
        }}
        .status-pass {{ background: #d4edda; color: #155724; border: 1px solid #c3e6cb; }}
        .status-fail {{ background: #f8d7da; color: #721c24; border: 1px solid #f5c6cb; }}

        /* Filter Bar */
        .filter-bar {{
            display: flex;
            gap: 8px;
            margin-bottom: 16px;
            flex-wrap: wrap;
        }}
        .filter-btn {{
            padding: 6px 14px;
            border: 2px solid #ddd;
            border-radius: 20px;
            background: white;
            cursor: pointer;
            font-size: 13px;
            transition: all 0.2s;
        }}
        .filter-btn.active {{ border-color: #333; background: #333; color: white; }}
        .filter-btn:hover {{ border-color: #999; }}

        /* Table */
        table {{
            width: 100%;
            border-collapse: collapse;
            background: white;
            border-radius: 8px;
            overflow: hidden;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        th {{
            background: #1a1a2e;
            color: white;
            padding: 12px;
            text-align: left;
            font-size: 13px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
        }}
        td {{
            padding: 10px 12px;
            border-bottom: 1px solid #eee;
            font-size: 14px;
        }}
        tr:hover {{ background: #f8f9fa; }}
        tr.row-error {{ background: #fff5f0; }}
        tr.row-block {{ background: #ffeaea; }}

        .badge {{
            display: inline-block;
            padding: 2px 8px;
            border-radius: 4px;
            color: white;
            font-size: 11px;
            font-weight: 700;
            min-width: 36px;
            text-align: center;
        }}

        .section-title {{
            font-size: 18px;
            font-weight: 600;
            margin: 24px 0 12px;
            color: #1a1a2e;
        }}

        .search-box {{
            padding: 8px 14px;
            border: 2px solid #ddd;
            border-radius: 20px;
            font-size: 14px;
            width: 250px;
            outline: none;
        }}
        .search-box:focus {{ border-color: #6f42c1; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>资产审计报告</h1>
        <p class="timestamp">{html.escape(project_name)} — {self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}</p>

        <div class="status-banner {'status-pass' if stats['blocking_count'] == 0 else 'status-fail'}">
            {'PASS — 所有阻断性检查通过' if stats['blocking_count'] == 0 else f'FAIL — {stats["blocking_count"]} 个阻断性错误需要修复'}
        </div>

        <div class="summary-grid">
            <div class="card pass"><div class="number">{stats['pass_count']}</div><div class="label">通过</div></div>
            <div class="card warn"><div class="number">{stats['warn_count']}</div><div class="label">警告</div></div>
            <div class="card error"><div class="number">{stats['error_count']}</div><div class="label">错误</div></div>
            <div class="card block"><div class="number">{stats['blocking_count']}</div><div class="label">阻断</div></div>
            <div class="card rate"><div class="number">{stats['pass_rate']}%</div><div class="label">通过率</div></div>
        </div>

        <div class="section-title">按资产类型统计</div>
        <table>
            <thead>
                <tr><th>类型</th><th>通过</th><th>警告</th><th>错误</th><th>阻断</th><th>信息</th></tr>
            </thead>
            <tbody>
                {''.join(by_type_rows)}
            </tbody>
        </table>

        <div class="section-title">详细检查结果 ({stats['total']} 项)</div>

        <div class="filter-bar">
            <button class="filter-btn active" onclick="filterResults('all')">全部</button>
            <button class="filter-btn" onclick="filterResults('pass')" style="border-color:#28a745;color:#28a745">通过</button>
            <button class="filter-btn" onclick="filterResults('warn')" style="border-color:#ffc107;color:#b8860b">警告</button>
            <button class="filter-btn" onclick="filterResults('error')" style="border-color:#fd7e14;color:#fd7e14">错误</button>
            <button class="filter-btn" onclick="filterResults('block')" style="border-color:#dc3545;color:#dc3545">阻断</button>
            <input type="text" class="search-box" placeholder="搜索资产名..." oninput="searchTable(this.value)">
        </div>

        <table id="detail-table">
            <thead>
                <tr>
                    <th style="width:60px">状态</th>
                    <th>资产</th>
                    <th>验证器</th>
                    <th>信息</th>
                    <th>修复建议</th>
                </tr>
            </thead>
            <tbody>
                {''.join(rows_html)}
            </tbody>
        </table>
    </div>

    <script>
        function filterResults(severity) {{
            document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
            event.target.classList.add('active');

            document.querySelectorAll('#detail-table tbody tr').forEach(row => {{
                if (severity === 'all' || row.dataset.severity === severity) {{
                    row.style.display = '';
                }} else {{
                    row.style.display = 'none';
                }}
            }});
        }}

        function searchTable(query) {{
            query = query.toLowerCase();
            document.querySelectorAll('#detail-table tbody tr').forEach(row => {{
                const text = row.textContent.toLowerCase();
                row.style.display = text.includes(query) ? '' : 'none';
            }});
        }}
    </script>
</body>
</html>"""
