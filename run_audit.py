"""
Art Asset Audit CLI
====================
美术资产审计命令行工具 — CI/CD 集成入口

功能:
1. 扫描指定目录中的所有美术资产
2. 提取元数据并运行所有验证器
3. 生成 HTML + JSON + Markdown 报告
4. 返回退出码: 0=通过, 1=有阻断性错误

用法:
    # 审计单个目录
    python run_audit.py --root ./Assets --output ./reports

    # 只检查纹理
    python run_audit.py --root ./Assets --type texture --output ./reports

    # CI 模式 (只输出 JSON，不生成 HTML)
    python run_audit.py --root ./Assets --ci --output ./reports

    # 分析图集优化方案
    python run_audit.py --root ./Assets --atlas-analysis

    # 导出预算配置为 JSON (供引擎侧工具读取)
    python run_audit.py --export-config budgets.json
"""

from __future__ import annotations
import argparse
import sys
import time
from pathlib import Path

# 确保能 import 同目录下的模块
sys.path.insert(0, str(Path(__file__).parent))

from budget_config import BudgetConfig
from validator_framework import (
    ValidatorRegistry, AssetScanner, Severity,
    MeshInfo, TextureInfo, ShaderInfo, VFXInfo,
)
from validators import create_default_registry
from metadata_backend import PillowBackend
from report_generator import ReportGenerator
from atlas_helper import TextureAtlasOptimizer


def run_audit(
    root_dir: str,
    output_dir: str,
    asset_type: str | None = None,
    ci_mode: bool = False,
    project_name: str = "策略/模拟经营游戏",
    verbose: bool = False,
) -> int:
    """
    运行完整审计流程

    Returns:
        退出码: 0=通过, 1=有阻断性错误
    """
    root = Path(root_dir)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    print(f"\n{'=' * 60}")
    print(f"  Art Asset Audit — {project_name}")
    print(f"  Root: {root}")
    print(f"  Output: {output}")
    print(f"{'=' * 60}\n")

    # 1. 初始化
    config = BudgetConfig()
    registry = create_default_registry(config)
    backend = PillowBackend()
    scanner = AssetScanner()

    # 2. 扫描文件
    print("[1/4] Scanning assets...")
    files = scanner.scan(root, asset_type)
    print(f"  Found {len(files)} asset files")

    if not files:
        print("  No assets found. Nothing to audit.")
        return 0

    # 3. 提取元数据
    print("\n[2/4] Extracting metadata...")
    asset_infos = []
    extract_errors = 0

    for path in files:
        asset_type_inferred = scanner.classify(path)
        try:
            if asset_type_inferred == "mesh":
                info = backend.extract_mesh(path)
            elif asset_type_inferred == "texture":
                info = backend.extract_texture(path)
            elif asset_type_inferred == "shader":
                info = backend.extract_shader(path)
            elif asset_type_inferred == "vfx":
                info = backend.extract_vfx(path)
            else:
                continue
            asset_infos.append(info)
            if verbose:
                print(f"  {path.name}: OK")
        except Exception as e:
            print(f"  {path.name}: FAILED - {e}")
            extract_errors += 1

    print(f"  Extracted: {len(asset_infos)} / {len(files)}"
          + (f" ({extract_errors} errors)" if extract_errors else ""))

    # 4. 运行验证
    print("\n[3/4] Running validators...")
    t0 = time.time()
    all_results = registry.validate_all(asset_infos)
    elapsed = time.time() - t0
    print(f"  {len(all_results)} results in {elapsed:.2f}s")

    # 统计
    errors = sum(1 for r in all_results if r.is_blocking)
    warns = sum(1 for r in all_results if r.severity == Severity.WARN)
    passes = sum(1 for r in all_results if r.severity == Severity.PASS)

    print(f"  PASS: {passes}  WARN: {warns}  ERROR: {errors}")

    # 5. 生成报告
    print("\n[4/4] Generating reports...")
    gen = ReportGenerator()

    # JSON (CI 必需)
    json_path = output / "audit_report.json"
    gen.generate_json(all_results, json_path, project_name)
    print(f"  JSON:  {json_path}")

    if not ci_mode:
        # HTML (人工审查)
        html_path = output / "audit_report.html"
        gen.generate_html(all_results, html_path, project_name)
        print(f"  HTML:  {html_path}")

        # Markdown (推送用)
        md_path = output / "audit_report.md"
        gen.generate_markdown(all_results, md_path, project_name)
        print(f"  MD:    {md_path}")

    # 退出码
    exit_code = 1 if errors > 0 else 0
    status = "FAIL" if exit_code else "PASS"
    print(f"\n{'=' * 60}")
    print(f"  Result: {status}")
    print(f"  Exit code: {exit_code}")
    print(f"{'=' * 60}\n")

    return exit_code


def run_atlas_analysis(root_dir: str, output_dir: str):
    """运行纹理图集优化分析"""
    root = Path(root_dir)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    optimizer = TextureAtlasOptimizer()
    print(f"\n{'=' * 60}")
    print(f"  Texture Atlas Optimization Analysis")
    print(f"  Root: {root}")
    print(f"{'=' * 60}\n")

    plans = optimizer.analyze_directory(root)
    optimizer.print_report(plans)

    plan_path = output / "atlas_plan.json"
    optimizer.export_plan(plans, plan_path)
    print(f"\n  Plan exported to: {plan_path}")


def export_budget_config(output_path: str):
    """导出预算配置为 JSON"""
    config = BudgetConfig()
    path = Path(output_path)
    path.write_text(config.to_json(), encoding="utf-8")
    print(f"\nBudget config exported to: {path}")
    print(f"  Size: {path.stat().st_size} bytes")


def main():
    parser = argparse.ArgumentParser(
        description="Art Asset Audit CLI — 美术资产审计命令行工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # 审计整个 Assets 目录
  python run_audit.py --root ./Assets --output ./reports

  # 只检查纹理
  python run_audit.py --root ./Assets --type texture --output ./reports

  # CI 模式
  python run_audit.py --root ./Assets --ci --output ./reports

  # 图集优化分析
  python run_audit.py --root ./Assets --atlas-analysis

  # 导出预算配置
  python run_audit.py --export-config budgets.json
        """,
    )

    parser.add_argument("--root", type=str, help="要审计的资产根目录")
    parser.add_argument("--output", type=str, default="./reports", help="报告输出目录")
    parser.add_argument("--type", type=str, choices=["mesh", "texture", "shader", "vfx"],
                        help="只审计指定类型的资产")
    parser.add_argument("--ci", action="store_true", help="CI 模式: 只输出 JSON，不生成 HTML/MD")
    parser.add_argument("--verbose", "-v", action="store_true", help="详细输出")
    parser.add_argument("--atlas-analysis", action="store_true", help="运行纹理图集优化分析")
    parser.add_argument("--export-config", type=str, help="导出预算配置为 JSON 文件")
    parser.add_argument("--project", type=str, default="策略/模拟经营游戏", help="项目名称")

    args = parser.parse_args()

    # 导出配置
    if args.export_config:
        export_budget_config(args.export_config)
        return

    # 图集分析
    if args.atlas_analysis:
        if not args.root:
            print("Error: --root is required for atlas analysis")
            sys.exit(2)
        run_atlas_analysis(args.root, args.output)
        return

    # 标准审计
    if not args.root:
        parser.print_help()
        sys.exit(2)

    exit_code = run_audit(
        root_dir=args.root,
        output_dir=args.output,
        asset_type=args.type,
        ci_mode=args.ci,
        project_name=args.project,
        verbose=args.verbose,
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
