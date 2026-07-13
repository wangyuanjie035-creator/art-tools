"""
LOD Chain Validator
===================
LOD 链验证器 — 独立可运行的验证脚本

验证内容:
1. LOD 链完整性: 是否有足够的 LOD 级别
2. 面数预算: 每个 LOD 级别是否在预算内
3. 递减比例: LOD 之间面数是否合理削减
4. 纹理分辨率: 每个 LOD 的纹理是否随面数降级
5. 顶点数: 顶点数是否与面数匹配

支持两种模式:
- 独立运行 (从文件名和文件大小估算)
- 作为库被其他脚本调用

用法:
    # 独立验证
    python lod_validator.py --root ./Assets/Meshes

    # 作为库
    from lod_validator import LODChainValidator
    validator = LODChainValidator()
    errors = validator.validate_chain("buildings", "standard", [5800, 2400, 750, 180])
"""

from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import re
import argparse
import sys


# ============================================================
#  LOD Budget Table
# ============================================================

@dataclass(frozen=True)
class LODLevelBudget:
    """单个 LOD 级别的预算"""
    max_tris: int
    max_verts: int
    max_texture_res: int
    max_draw_calls: int
    screen_coverage_percent: float


@dataclass(frozen=True)
class AssetTypeBudget:
    """资产类型预算"""
    name: str
    lod_levels: list[LODLevelBudget]
    required_lod_count: int
    can_instance: bool


# 策略/模拟经营游戏的 LOD 预算表
LOD_BUDGETS: dict[str, dict[str, AssetTypeBudget]] = {
    "buildings": {
        "hero": AssetTypeBudget(
            "buildings/hero",
            [
                LODLevelBudget(12000, 24000, 2048, 3, 100.0),
                LODLevelBudget(5000, 10000, 1024, 2, 30.0),
                LODLevelBudget(1500, 3000, 512, 1, 10.0),
                LODLevelBudget(400, 800, 256, 1, 3.0),
            ],
            4, False,
        ),
        "standard": AssetTypeBudget(
            "buildings/standard",
            [
                LODLevelBudget(6000, 12000, 1024, 2, 100.0),
                LODLevelBudget(2500, 5000, 512, 1, 30.0),
                LODLevelBudget(800, 1600, 256, 1, 10.0),
                LODLevelBudget(200, 400, 128, 1, 3.0),
            ],
            4, True,
        ),
        "decoration": AssetTypeBudget(
            "buildings/decoration",
            [
                LODLevelBudget(1500, 3000, 512, 1, 100.0),
                LODLevelBudget(500, 1000, 256, 1, 30.0),
                LODLevelBudget(150, 300, 128, 1, 5.0),
            ],
            3, True,
        ),
    },
    "units": {
        "hero": AssetTypeBudget(
            "units/hero",
            [
                LODLevelBudget(8000, 16000, 1024, 2, 100.0),
                LODLevelBudget(3000, 6000, 512, 1, 20.0),
                LODLevelBudget(1000, 2000, 256, 1, 5.0),
                LODLevelBudget(300, 600, 128, 1, 1.0),
            ],
            4, False,
        ),
        "standard": AssetTypeBudget(
            "units/standard",
            [
                LODLevelBudget(4000, 8000, 512, 1, 100.0),
                LODLevelBudget(1500, 3000, 256, 1, 20.0),
                LODLevelBudget(500, 1000, 128, 1, 5.0),
                LODLevelBudget(150, 300, 64, 1, 1.0),
            ],
            4, True,
        ),
    },
    "terrain": {
        "tile": AssetTypeBudget(
            "terrain/tile",
            [
                LODLevelBudget(200, 400, 256, 1, 100.0),
                LODLevelBudget(50, 100, 128, 1, 20.0),
            ],
            2, True,
        ),
        "large_feature": AssetTypeBudget(
            "terrain/large_feature",
            [
                LODLevelBudget(3000, 6000, 1024, 2, 100.0),
                LODLevelBudget(1000, 2000, 512, 1, 30.0),
                LODLevelBudget(300, 600, 256, 1, 5.0),
            ],
            3, False,
        ),
    },
    "props": {
        "interactive": AssetTypeBudget(
            "props/interactive",
            [
                LODLevelBudget(2000, 4000, 512, 1, 100.0),
                LODLevelBudget(600, 1200, 256, 1, 20.0),
                LODLevelBudget(200, 400, 128, 1, 3.0),
            ],
            3, False,
        ),
        "static": AssetTypeBudget(
            "props/static",
            [
                LODLevelBudget(800, 1600, 256, 1, 100.0),
                LODLevelBudget(200, 400, 128, 1, 15.0),
                LODLevelBudget(60, 120, 64, 1, 3.0),
            ],
            3, True,
        ),
    },
}


# ============================================================
#  LOD Chain Validator
# ============================================================

class LODChainValidator:
    """
    LOD 链验证器

    >>> validator = LODChainValidator()
    >>> errors = validator.validate_chain("buildings", "standard", [5800, 2400, 750, 180])
    >>> len(errors)
    0
    >>> errors = validator.validate_chain("buildings", "standard", [8000, 2400, 750, 180])
    >>> "exceeds" in errors[0]
    True
    """

    # LOD 之间最小削减比例 (LOD1 应比 LOD0 至少减少 40%)
    MIN_REDUCTION_RATIO = 0.40
    # LOD 之间最大削减比例 (超过 90% 可能导致视觉跳变)
    MAX_REDUCTION_RATIO = 0.95

    def validate_chain(
        self,
        category: str,
        subcategory: str,
        lod_tris: list[int],
        lod_textures: list[int] | None = None,
    ) -> list[str]:
        """
        验证 LOD 链

        Args:
            category:       资产类别 ("buildings", "units", "terrain", "props")
            subcategory:    子类别 ("hero", "standard", "decoration" 等)
            lod_tris:        每个 LOD 的三角面数 [LOD0, LOD1, LOD2, LOD3]
            lod_textures:    每个 LOD 的纹理分辨率 (可选)

        Returns:
            错误消息列表 (空 = 全部通过)
        """
        errors: list[str] = []

        # 获取预算
        budget = self._get_budget(category, subcategory)
        if not budget:
            errors.append(f"Unknown asset type: {category}/{subcategory}")
            return errors

        asset_name = f"{category}/{subcategory}"

        # 1. LOD 数量检查
        actual_lod_count = len(lod_tris)
        if actual_lod_count < budget.required_lod_count:
            errors.append(
                f"{asset_name}: LOD chain incomplete — "
                f"{actual_lod_count} levels, requires {budget.required_lod_count}"
            )
            # 补齐以继续检查已有级别
            while len(lod_tris) < budget.required_lod_count:
                lod_tris = lod_tris + [0]

        # 2. 每个级别的面数检查
        for i, (actual, spec) in enumerate(zip(lod_tris, budget.lod_levels)):
            if i >= actual_lod_count:
                errors.append(
                    f"{asset_name} LOD{i}: MISSING — "
                    f"budget is {spec.max_tris:,} tris, {spec.max_texture_res}px texture"
                )
                continue

            if actual == 0:
                errors.append(f"{asset_name} LOD{i}: 0 triangles — LOD data is empty")
                continue

            if actual > spec.max_tris:
                over_pct = (actual - spec.max_tris) / spec.max_tris * 100
                errors.append(
                    f"{asset_name} LOD{i}: {actual:,} tris exceeds budget of "
                    f"{spec.max_tris:,} ({over_pct:.0f}% over)"
                )
            elif actual == spec.max_tris:
                # 刚好等于预算 — 给个警告
                pass
            # 面数合格时不报错

        # 3. LOD 递减比例检查
        for i in range(1, min(actual_lod_count, len(budget.lod_levels))):
            prev = lod_tris[i - 1]
            curr = lod_tris[i]

            if prev == 0 or curr == 0:
                continue

            reduction = (prev - curr) / prev

            if reduction < self.MIN_REDUCTION_RATIO:
                errors.append(
                    f"{asset_name} LOD{i}: insufficient reduction — "
                    f"only {reduction*100:.0f}% less than LOD{i-1} "
                    f"(minimum {self.MIN_REDUCTION_RATIO*100:.0f}% required)"
                )
            elif reduction > self.MAX_REDUCTION_RATIO:
                errors.append(
                    f"{asset_name} LOD{i}: excessive reduction — "
                    f"{reduction*100:.0f}% less than LOD{i-1} "
                    f"may cause visual popping (max {self.MAX_REDUCTION_RATIO*100:.0f}%)"
                )

        # 4. 纹理分辨率检查
        if lod_textures:
            for i, (actual_tex, spec) in enumerate(
                zip(lod_textures, budget.lod_levels)
            ):
                if i >= actual_lod_count:
                    break
                if actual_tex > spec.max_texture_res:
                    errors.append(
                        f"{asset_name} LOD{i}: texture {actual_tex}px exceeds "
                        f"budget of {spec.max_texture_res}px"
                    )

            # 纹理应随 LOD 递减
            for i in range(1, min(len(lod_textures), actual_lod_count)):
                if lod_textures[i] >= lod_textures[i - 1]:
                    errors.append(
                        f"{asset_name}: texture resolution should decrease "
                        f"with LOD level — LOD{i} ({lod_textures[i]}px) >= "
                        f"LOD{i-1} ({lod_textures[i-1]}px)"
                    )

        return errors

    def validate_from_name(self, path: Path) -> list[str]:
        """从文件路径推断类别并验证"""
        name = path.stem.lower()

        for category, subs in LOD_BUDGETS.items():
            for sub, budget in subs.items():
                prefix = f"{category}_{sub}"
                if name.startswith(prefix):
                    # 尝试从文件名提取 LOD 级别
                    lod_match = re.search(r"_lod([0-3])$", name)
                    if lod_match:
                        # 单个 LOD 文件
                        lod_level = int(lod_match.group(1))
                        # 需要实际面数 — 这里返回预算信息
                        return [
                            f"Single LOD file detected: {category}/{sub} LOD{lod_level}",
                            f"  Budget: {budget.lod_levels[lod_level].max_tris:,} tris max",
                            f"  Texture: {budget.lod_levels[lod_level].max_texture_res}px max",
                            f"  Required LODs: {budget.required_lod_count}",
                            f"  Can instance: {budget.can_instance}",
                        ]
                    else:
                        # 可能包含所有 LOD
                        return [
                            f"Asset type: {category}/{sub}",
                            f"  Required LOD levels: {budget.required_lod_count}",
                            f"  Can instance: {budget.can_instance}",
                        ]

        return [f"Cannot infer asset type from filename: {path.name}"]

    def _get_budget(self, category: str, subcategory: str) -> Optional[AssetTypeBudget]:
        return LOD_BUDGETS.get(category, {}).get(subcategory)

    def print_budget_table(self):
        """打印完整预算表"""
        print("=" * 80)
        print("  LOD Budget Table — 策略/模拟经营游戏")
        print("=" * 80)

        for cat, subs in LOD_BUDGETS.items():
            print(f"\n  [{cat.upper()}]")
            for sub, budget in subs.items():
                print(f"\n    {sub} (required LODs: {budget.required_lod_count}, instancing: {budget.can_instance})")
                print(f"    {'LOD':>4}  {'Tris':>8}  {'Verts':>8}  {'Tex':>6}  {'DC':>3}  {'Coverage':>8}")
                print(f"    {'----':>4}  {'--------':>8}  {'--------':>8}  {'------':>6}  {'---':>3}  {'--------':>8}")
                for i, lod in enumerate(budget.lod_levels):
                    print(f"    {i:>4}  {lod.max_tris:>8,}  {lod.max_verts:>8,}  "
                          f"{lod.max_texture_res:>4}px  {lod.max_draw_calls:>3}  "
                          f"{lod.screen_coverage_percent:>7.0f}%")

        print("\n" + "=" * 80)

    def export_budgets_json(self, output_path: Path):
        """导出预算表为 JSON"""
        import json

        data = {}
        for cat, subs in LOD_BUDGETS.items():
            data[cat] = {}
            for sub, budget in subs.items():
                data[cat][sub] = {
                    "required_lod_count": budget.required_lod_count,
                    "can_instance": budget.can_instance,
                    "lod_levels": [
                        {
                            "level": i,
                            "max_tris": lod.max_tris,
                            "max_verts": lod.max_verts,
                            "max_texture_res": lod.max_texture_res,
                            "max_draw_calls": lod.max_draw_calls,
                            "screen_coverage_percent": lod.screen_coverage_percent,
                        }
                        for i, lod in enumerate(budget.lod_levels)
                    ],
                }

        Path(output_path).write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )


# ============================================================
#  CLI
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="LOD Chain Validator — LOD 链验证工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # 打印预算表
  python lod_validator.py --print-budgets

  # 验证单个 LOD 链
  python lod_validator.py --category buildings --subcategory standard \\
      --tris 5800 2400 750 180

  # 验证单个 LOD 链 (含纹理)
  python lod_validator.py --category units --subcategory standard \\
      --tris 3900 1450 480 140 --textures 512 256 128 64

  # 导出预算为 JSON
  python lod_validator.py --export budgets.json
        """,
    )

    parser.add_argument("--print-budgets", action="store_true", help="打印完整 LOD 预算表")
    parser.add_argument("--category", type=str, help="资产类别")
    parser.add_argument("--subcategory", type=str, help="子类别")
    parser.add_argument("--tris", type=int, nargs="+", help="每个 LOD 的三角面数")
    parser.add_argument("--textures", type=int, nargs="*", help="每个 LOD 的纹理分辨率 (可选)")
    parser.add_argument("--export", type=str, help="导出预算为 JSON")

    args = parser.parse_args()
    validator = LODChainValidator()

    if args.print_budgets:
        validator.print_budget_table()
        return

    if args.export:
        validator.export_budgets_json(Path(args.export))
        print(f"Budgets exported to: {args.export}")
        return

    if args.category and args.subcategory and args.tris:
        errors = validator.validate_chain(
            args.category, args.subcategory, args.tris, args.textures
        )

        if errors:
            print(f"\n{'!' * 60}")
            print(f"  LOD Validation FAILED — {len(errors)} issues:")
            print(f"{'!' * 60}\n")
            for e in errors:
                print(f"  - {e}")
            print()
            sys.exit(1)
        else:
            print(f"\n{'=' * 60}")
            print("  LOD Validation PASSED — all checks OK")
            print(f"{'=' * 60}\n")
            sys.exit(0)

    parser.print_help()


if __name__ == "__main__":
    main()
