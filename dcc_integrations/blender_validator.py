"""
Blender Export Validator
========================
Blender Python 脚本 — 在导出前自动验证资产

使用方法:
1. 将此文件放入 Blender 的 scripts/addons/ 目录
2. 或在 Blender 脚本编辑器中直接运行

功能:
- 导出前检查网格面数是否符合 LOD 预算
- 检查 UV 通道是否完整
- 检查 pivot 是否在原点
- 检查命名是否规范
- 生成验证报告 (JSON)

注意: 此脚本需要在 Blender 环境中运行 (bpy 模块)
"""

# This script is designed to run inside Blender
# It uses the bpy module which is only available in Blender's Python

try:
    import bpy
    BLENDER_AVAILABLE = True
except ImportError:
    BLENDER_AVAILABLE = False
    print("Warning: bpy module not found. This script must run inside Blender.")

import json
import re
import sys
from pathlib import Path
from datetime import datetime

# 预算配置 — 与 budget_config.py 保持一致
# 如果在 Blender 中运行，可以将 budget_config.py 的配置内联
LOD_BUDGETS = {
    "buildings": {
        "hero":       [12000, 5000, 1500, 400],
        "standard":   [6000, 2500, 800, 200],
        "decoration": [1500, 500, 150],
    },
    "units": {
        "hero":     [8000, 3000, 1000, 300],
        "standard": [4000, 1500, 500, 150],
    },
    "terrain": {
        "tile":         [200, 50],
        "large_feature": [3000, 1000, 300],
    },
    "props": {
        "interactive": [2000, 600, 200],
        "static":      [800, 200, 60],
    },
}

NAMING_PATTERN = re.compile(
    r"^(?P<category>\w+)_(?P<subcategory>\w+)_(?P<name>\w+)(?:_lod(?P<lod>[0-3]))?$"
)


def validate_mesh(obj):
    """验证单个网格对象"""
    results = []

    if obj.type != 'MESH':
        return [{"severity": "info", "message": f"Object '{obj.name}' is not a mesh, skipped"}]

    mesh = obj.data
    tris = sum(len(p.vertices) - 2 for p in mesh.polygons)
    verts = len(mesh.vertices)

    # 1. 命名检查
    name_match = NAMING_PATTERN.match(obj.name.lower())
    if not name_match:
        results.append({
            "severity": "error",
            "object": obj.name,
            "check": "naming",
            "message": f"命名不符合规范: {obj.name}",
            "fix": "应为 category_subcategory_name 格式",
        })
    else:
        category = name_match.group("category")
        subcategory = name_match.group("subcategory")
        results.append({
            "severity": "pass",
            "object": obj.name,
            "check": "naming",
            "message": f"命名合格: {category}/{subcategory}",
        })

        # 2. 面数预算检查
        budget = LOD_BUDGETS.get(category, {}).get(subcategory)
        if budget:
            # 判断 LOD 级别
            lod_level = int(name_match.group("lod") or 0)
            if lod_level < len(budget):
                limit = budget[lod_level]
                if tris > limit:
                    over_pct = (tris - limit) / limit * 100
                    results.append({
                        "severity": "error",
                        "object": obj.name,
                        "check": "tri_count",
                        "message": f"面数超标: {tris} > {limit} (LOD{lod_level}, 超出 {over_pct:.0f}%)",
                        "fix": f"需要削减 {tris - limit} 个三角面",
                    })
                else:
                    results.append({
                        "severity": "pass",
                        "object": obj.name,
                        "check": "tri_count",
                        "message": f"面数合格: {tris} / {limit} (LOD{lod_level})",
                    })

    # 3. UV 检查
    if len(mesh.uv_layers) == 0:
        results.append({
            "severity": "error",
            "object": obj.name,
            "check": "uv",
            "message": "缺少 UV 通道",
            "fix": "在 UV Editing 工作区中展开 UV",
        })
    else:
        results.append({
            "severity": "pass",
            "object": obj.name,
            "check": "uv",
            "message": f"UV 通道: {len(mesh.uv_layers)}",
        })

    # 4. Pivot 检查
    loc = obj.location
    if abs(loc.x) > 0.001 or abs(loc.y) > 0.001 or abs(loc.z) > 0.001:
        results.append({
            "severity": "error",
            "object": obj.name,
            "check": "pivot",
            "message": f"Pivot 不在原点: ({loc.x:.3f}, {loc.y:.3f}, {loc.z:.3f})",
            "fix": "Object > Set Origin > Origin to 3D Cursor (cursor at 0,0,0)",
        })
    else:
        results.append({
            "severity": "pass",
            "object": obj.name,
            "check": "pivot",
            "message": "Pivot 在原点",
        })

    # 5. 法线检查
    if not mesh.use_auto_smooth and not any(v.normal for v in mesh.vertices[:1]):
        results.append({
            "severity": "warn",
            "object": obj.name,
            "check": "normals",
            "message": "法线可能未计算",
            "fix": "Mesh > Normals > Recalculate Outside",
        })

    # 6. 非流形几何检查
    non_manifold = sum(1 for e in mesh.edges if len(e.link_faces) != 2)
    if non_manifold > 0:
        results.append({
            "severity": "warn",
            "object": obj.name,
            "check": "manifold",
            "message": f"发现 {non_manifold} 条非流形边",
            "fix": "Edit Mode > Select All > Mesh > Cleanup > Make Manifold",
        })

    return results


def validate_all_objects():
    """验证场景中所有网格对象"""
    if not BLENDER_AVAILABLE:
        print("Error: This script must run inside Blender")
        return []

    all_results = []
    for obj in bpy.data.objects:
        if obj.type == 'MESH':
            all_results.extend(validate_mesh(obj))

    return all_results


def export_report(results, output_path):
    """导出验证报告"""
    report = {
        "timestamp": datetime.now().isoformat(),
        "blender_version": bpy.app.version_string if BLENDER_AVAILABLE else "unknown",
        "total_checks": len(results),
        "errors": sum(1 for r in results if r["severity"] == "error"),
        "warnings": sum(1 for r in results if r["severity"] == "warn"),
        "passes": sum(1 for r in results if r["severity"] == "pass"),
        "results": results,
    }

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    return report


# ============================================================
#  Blender Operator (如果作为插件安装)
# ============================================================

if BLENDER_AVAILABLE:
    class ART_OT_validate_assets(bpy.types.Operator):
        """验证场景中所有美术资产"""
        bl_idname = "art.validate_assets"
        bl_label = "Validate Art Assets"

        def execute(self, context):
            results = validate_all_objects()

            errors = sum(1 for r in results if r["severity"] == "error")
            warns = sum(1 for r in results if r["severity"] == "warn")

            if errors > 0:
                self.report({'ERROR'}, f"Found {errors} errors, {warns} warnings")
            elif warns > 0:
                self.report({'WARNING'}, f"Found {warns} warnings (no errors)")
            else:
                self.report({'INFO'}, "All assets passed validation")

            # 导出到文件
            output = bpy.path.abspath("//art_validation_report.json")
            export_report(results, output)

            return {'FINISHED'}

    def register():
        bpy.utils.register_class(ART_OT_validate_assets)
        print("Art Validator registered. Search for 'Validate Art Assets' in F3 menu.")

    def unregister():
        bpy.utils.unregister_class(ART_OT_validate_assets)

    if __name__ == "__main__":
        # 直接在脚本编辑器中运行
        results = validate_all_objects()

        print("\n" + "=" * 60)
        print("  Art Asset Validation Report")
        print("=" * 60)

        for r in results:
            icon = {"pass": "OK", "warn": "!!", "error": "XX"}[r["severity"]]
            print(f"  [{icon}] {r.get('object', '?'):30s} {r['message']}")

        errors = sum(1 for r in results if r["severity"] == "error")
        warns = sum(1 for r in results if r["severity"] == "warn")
        passes = sum(1 for r in results if r["severity"] == "pass")

        print(f"\n  Total: {len(results)}  Pass: {passes}  Warn: {warns}  Error: {errors}")
        print("=" * 60 + "\n")
else:
    print("\nThis script is designed to run inside Blender.")
    print("Open Blender > Scripting tab > New > paste this script > Run")
