"""
Asset Budget Configuration System
=================================
策略/模拟经营游戏的资产技术预算配置中心

所有验证器、导入器、CI 脚本统一读取此文件。
修改预算只需改这一处，全管线自动同步。

Usage:
    from budget_config import BudgetConfig
    config = BudgetConfig()
    budget = config.get_budget("buildings", "standard")
    lod0_limit = budget.lod[0].max_tris  # 6000
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
import json


# ============================================================
#  Data Models
# ============================================================

@dataclass(frozen=True)
class LODSpec:
    """单个 LOD 级别的预算规格"""
    level: int
    max_tris: int
    max_verts: int
    texture_resolution: int          # 最大纹理边长 (e.g. 1024 = 1024x1024)
    max_texture_count: int           # 该 LOD 允许的材质/纹理槽数
    max_draw_calls: int             # 该 LOD 最大 Draw Call 数
    screen_coverage_percent: float   # 建议的屏幕占比切换阈值 (用于设置 LOD 距离)


@dataclass(frozen=True)
class AssetBudget:
    """单个资产类别的完整预算"""
    category: str          # e.g. "buildings"
    subcategory: str       # e.g. "standard"
    lod_chain: list[LODSpec]
    max_total_texture_mb: float       # 所有 LOD 纹理合计内存上限
    max_material_count: int           # 整体材质数上限
    required_lod_count: int           # 最低 LOD 链深度
    can_instance: bool                # 是否支持 GPU Instancing
    supports_srp_batcher: bool        # 是否兼容 SRP Batcher
    notes: str = ""


@dataclass(frozen=True)
class TextureBudget:
    """纹理规格"""
    asset_type: str
    max_resolution: int
    min_resolution: int
    compression_pc: str       # BC7, BC5, BC4
    compression_mobile: str   # ASTC 6x6, ASTC 8x8, ASTC 4x4
    compression_console: str
    mipmap: bool
    srgb: bool                # 颜色纹理=True, 法线/蒙版=False
    notes: str = ""


@dataclass(frozen=True)
class VFXBudget:
    """特效预算"""
    effect_class: str          # "ambient" | "gameplay" | "cinematic"
    max_particles_mobile: int
    max_particles_pc: int
    max_overdraw_layers_mobile: int
    max_overdraw_layers_pc: int
    max_texture_resolution: int
    max_gpu_time_ms: float     # 单个特效最坏情况 GPU 耗时
    alpha_clip_required_mobile: bool
    notes: str = ""


@dataclass(frozen=True)
class GlobalBudget:
    """全局渲染预算"""
    target_fps_mobile: int
    target_fps_pc: int
    max_draw_calls_mobile: int
    max_draw_calls_pc: int
    max_texture_memory_mb_mobile: int
    max_texture_memory_mb_pc: int
    max_tris_per_frame_mobile: int    # 场景总三角面
    max_tris_per_frame_pc: int


# ============================================================
#  Budget Definitions — 策略/模拟经营游戏专用
# ============================================================

def _lod(tris, tex, tex_count, draws, coverage) -> LODSpec:
    """快捷构造 LOD 规格, verts 取 tris * 2 的经验值"""
    return LODSpec(
        level=0,  # 在链中被覆盖
        max_tris=tris,
        max_verts=int(tris * 2),
        texture_resolution=tex,
        max_texture_count=tex_count,
        max_draw_calls=draws,
        screen_coverage_percent=coverage,
    )


MESH_BUDGETS: dict[str, dict[str, AssetBudget]] = {

    # -------------------------------------------------------
    #  建筑 — 模拟经营核心资产，屏幕上会有大量实例
    # -------------------------------------------------------
    "buildings": {
        "hero": AssetBudget(
            category="buildings", subcategory="hero",
            lod_chain=[
                LODSpec(0, 12000, 24000, 2048, 3, 3, 100.0),
                LODSpec(1,  5000, 10000, 1024, 2, 2,  30.0),
                LODSpec(2,  1500,  3000,  512, 1, 1,  10.0),
                LODSpec(3,   400,   800,  256, 1, 1,   3.0),
            ],
            max_total_texture_mb=24.0,
            max_material_count=3,
            required_lod_count=4,
            can_instance=False,
            supports_srp_batcher=True,
            notes="地标性建筑，允许较高面数和独立纹理",
        ),
        "standard": AssetBudget(
            category="buildings", subcategory="standard",
            lod_chain=[
                LODSpec(0, 6000, 12000, 1024, 2, 2, 100.0),
                LODSpec(1, 2500,  5000,  512, 1, 1,  30.0),
                LODSpec(2,  800,  1600,  256, 1, 1,  10.0),
                LODSpec(3,  200,   400,  128, 1, 1,   3.0),
            ],
            max_total_texture_mb=8.0,
            max_material_count=2,
            required_lod_count=4,
            can_instance=True,
            supports_srp_batcher=True,
            notes="常规建筑，屏幕上可能同时存在 50+ 个实例，必须走 Instancing",
        ),
        "decoration": AssetBudget(
            category="buildings", subcategory="decoration",
            lod_chain=[
                LODSpec(0, 1500, 3000, 512, 1, 1, 100.0),
                LODSpec(1,  500, 1000, 256, 1, 1,  30.0),
                LODSpec(2,  150,  300, 128, 1, 1,   5.0),
            ],
            max_total_texture_mb=2.0,
            max_material_count=1,
            required_lod_count=3,
            can_instance=True,
            supports_srp_batcher=True,
            notes="装饰小物件，合并到共享图集",
        ),
    },

    # -------------------------------------------------------
    #  单位 — 策略游戏会有大量同屏单位
    # -------------------------------------------------------
    "units": {
        "hero": AssetBudget(
            category="units", subcategory="hero",
            lod_chain=[
                LODSpec(0, 8000, 16000, 1024, 2, 2, 100.0),
                LODSpec(1, 3000,  6000,  512, 1, 1,  20.0),
                LODSpec(2, 1000,  2000,  256, 1, 1,   5.0),
                LODSpec(3,  300,   600,  128, 1, 1,   1.0),
            ],
            max_total_texture_mb=12.0,
            max_material_count=2,
            required_lod_count=4,
            can_instance=False,
            supports_srp_batcher=True,
            notes="英雄/精英单位",
        ),
        "standard": AssetBudget(
            category="units", subcategory="standard",
            lod_chain=[
                LODSpec(0, 4000,  8000,  512, 1, 1, 100.0),
                LODSpec(1, 1500,  3000,  256, 1, 1,  20.0),
                LODSpec(2,  500,  1000,  128, 1, 1,   5.0),
                LODSpec(3,  150,   300,   64, 1, 1,   1.0),
            ],
            max_total_texture_mb=3.0,
            max_material_count=1,
            required_lod_count=4,
            can_instance=True,
            supports_srp_batcher=True,
            notes="常规单位，屏幕上可能 100+ 个，必须 GPU Instancing + 共享材质",
        ),
    },

    # -------------------------------------------------------
    #  地形/地块 — 策略游戏的网格化地块
    # -------------------------------------------------------
    "terrain": {
        "tile": AssetBudget(
            category="terrain", subcategory="tile",
            lod_chain=[
                LODSpec(0,  200,  400, 256, 1, 1, 100.0),
                LODSpec(1,   50,  100, 128, 1, 1,  20.0),
            ],
            max_total_texture_mb=0.5,
            max_material_count=1,
            required_lod_count=2,
            can_instance=True,
            supports_srp_batcher=True,
            notes="单个地块极低面数，通过 Instancing 绘制成百上千个",
        ),
        "large_feature": AssetBudget(
            category="terrain", subcategory="large_feature",
            lod_chain=[
                LODSpec(0, 3000, 6000, 1024, 2, 2, 100.0),
                LODSpec(1, 1000, 2000,  512, 1, 1,  30.0),
                LODSpec(2,  300,  600,  256, 1, 1,   5.0),
            ],
            max_total_texture_mb=6.0,
            max_material_count=2,
            required_lod_count=3,
            can_instance=False,
            supports_srp_batcher=True,
            notes="大型地形特征（山脉、河流段等）",
        ),
    },

    # -------------------------------------------------------
    #  道具/资源点 — 采集点、可交互物件
    # -------------------------------------------------------
    "props": {
        "interactive": AssetBudget(
            category="props", subcategory="interactive",
            lod_chain=[
                LODSpec(0, 2000, 4000, 512, 1, 1, 100.0),
                LODSpec(1,  600, 1200, 256, 1, 1,  20.0),
                LODSpec(2,  200,  400, 128, 1, 1,   3.0),
            ],
            max_total_texture_mb=2.0,
            max_material_count=1,
            required_lod_count=3,
            can_instance=False,
            supports_srp_batcher=True,
            notes="可交互道具（宝箱、资源点等）",
        ),
        "static": AssetBudget(
            category="props", subcategory="static",
            lod_chain=[
                LODSpec(0,  800, 1600, 256, 1, 1, 100.0),
                LODSpec(1,  200,  400, 128, 1, 1,  15.0),
                LODSpec(2,   60,  120,  64, 1, 1,   3.0),
            ],
            max_total_texture_mb=0.5,
            max_material_count=1,
            required_lod_count=3,
            can_instance=True,
            supports_srp_batcher=True,
            notes="静态环境道具，合并到共享图集",
        ),
    },
}


# -------------------------------------------------------
#  纹理压缩规格
# -------------------------------------------------------
TEXTURE_BUDGETS: dict[str, TextureBudget] = {
    "albedo":     TextureBudget("albedo",     4096, 32,  "BC7", "ASTC_6x6", "BC7", True,  True,  "颜色贴图"),
    "normal":     TextureBudget("normal",     4096, 32,  "BC5", "ASTC_6x6", "BC5", True,  False, "法线贴图，sRGB 必须关闭"),
    "roughness":  TextureBudget("roughness",  2048, 32,  "BC4", "ASTC_8x8", "BC4", True,  False, "粗糙度/金属度，单通道"),
    "metallic":   TextureBudget("metallic",   2048, 32,  "BC4", "ASTC_8x8", "BC4", True,  False, "金属度，单通道"),
    "ao":         TextureBudget("ao",         2048, 32,  "BC4", "ASTC_8x8", "BC4", True,  False, "环境光遮蔽"),
    "emissive":   TextureBudget("emissive",   2048, 32,  "BC7", "ASTC_6x6", "BC7", True,  True,  "自发光贴图"),
    "ui":         TextureBudget("ui",         2048, 16,  "BC7", "ASTC_4x4", "BC7", False, True,  "UI 纹理，关闭 Mipmap"),
    "icon":       TextureBudget("icon",        256, 16,  "BC7", "ASTC_4x4", "BC7", False, True,  "图标纹理，必须合并到图集"),
    "lightmap":   TextureBudget("lightmap",   1024, 64,  "BC7", "ASTC_6x6", "BC7", True,  False, "光照贴图"),
    "mask":       TextureBudget("mask",       2048, 16,  "BC4", "ASTC_8x8", "BC4", True,  False, "蒙版贴图，R/G/B/A 四通道复用"),
}


# -------------------------------------------------------
#  特效预算
# -------------------------------------------------------
VFX_BUDGETS: dict[str, VFXBudget] = {
    "ambient": VFXBudget(
        "ambient", 150, 500, 2, 4, 256, 0.5, True,
        "环境特效（火焰、烟囱等持续性效果）",
    ),
    "gameplay": VFXBudget(
        "gameplay", 300, 1000, 3, 6, 256, 1.5, True,
        "游戏玩法特效（技能、爆炸、建造等）",
    ),
    "cinematic": VFXBudget(
        "cinematic", 800, 2000, 5, 8, 512, 3.0, False,
        "过场动画特效，仅限 PC/Console，移动端自动降级",
    ),
}


# -------------------------------------------------------
#  全局渲染预算
# -------------------------------------------------------
GLOBAL_BUDGET = GlobalBudget(
    target_fps_mobile=30,
    target_fps_pc=60,
    max_draw_calls_mobile=500,
    max_draw_calls_pc=3000,
    max_texture_memory_mb_mobile=256,
    max_texture_memory_mb_pc=2048,
    max_tris_per_frame_mobile=300000,
    max_tris_per_frame_pc=3000000,
)


# ============================================================
#  Naming Conventions
# ============================================================

NAMING_CONVENTIONS: dict[str, dict] = {
    "mesh": {
        "pattern": r"^(?P<category>\w+)_(?P<subcategory>\w+)_(?P<name>\w+)(?:_lod(?P<lod>[0-3]))?$",
        "example": "buildings_standard_house_lod0",
        "rules": [
            "全小写，下划线分隔",
            "必须包含 category 和 subcategory",
            "LOD 级别用 _lod0 ~ _lod3 后缀",
            "禁止使用中文、空格、连字符",
        ],
    },
    "texture": {
        "pattern": r"^(?P<category>\w+)_(?P<subcategory>\w+)_(?P<name>\w+)(?:_(?P<type>albedo|normal|roughness|metallic|ao|emissive|mask|ui|icon))?(?:_(?P<resolution>\d+))?$",
        "example": "buildings_standard_house_albedo_1024",
        "rules": [
            "PBR 纹理必须包含贴图类型后缀 (_albedo, _normal, _roughness 等)",
            "UI/Icon 纹理可省略类型后缀 (如 ui_buttons_mainmenu_256)",
            "分辨率作为数字后缀（不含 x，如 1024 而非 1024x1024）",
            "法线贴图后缀必须为 _normal",
        ],
    },
    "material": {
        "pattern": r"^MAT_(?P<category>\w+)_(?P<name>\w+)$",
        "example": "MAT_buildings_house01",
        "rules": ["MAT_ 前缀", "与对应网格的 category 对齐"],
    },
    "texture_atlas": {
        "pattern": r"^ATLAS_(?P<category>\w+)_(?P<name>\w+)_(?P<resolution>\d+)$",
        "example": "ATLAS_props_environment_1024",
        "rules": ["ATLAS_ 前缀", "图集分辨率作为后缀"],
    },
}


# ============================================================
#  Public API
# ============================================================

class BudgetConfig:
    """
    统一预算查询入口

    >>> cfg = BudgetConfig()
    >>> budget = cfg.get_mesh_budget("buildings", "standard")
    >>> budget.lod_chain[0].max_tris
    6000
    >>> cfg.get_texture_budget("albedo").compression_pc
    'BC7'
    """

    def __init__(self):
        self._mesh = MESH_BUDGETS
        self._texture = TEXTURE_BUDGETS
        self._vfx = VFX_BUDGETS
        self._global = GLOBAL_BUDGET
        self._naming = NAMING_CONVENTIONS

    # --- Mesh budgets ---
    def get_mesh_budget(self, category: str, subcategory: str) -> Optional[AssetBudget]:
        return self._mesh.get(category, {}).get(subcategory)

    def get_all_mesh_budgets(self) -> dict[str, dict[str, AssetBudget]]:
        return self._mesh

    def list_mesh_categories(self) -> list[str]:
        return list(self._mesh.keys())

    # --- Texture budgets ---
    def get_texture_budget(self, texture_type: str) -> Optional[TextureBudget]:
        return self._texture.get(texture_type)

    def get_all_texture_budgets(self) -> dict[str, TextureBudget]:
        return self._texture

    # --- VFX budgets ---
    def get_vfx_budget(self, effect_class: str) -> Optional[VFXBudget]:
        return self._vfx.get(effect_class)

    def get_all_vfx_budgets(self) -> dict[str, VFXBudget]:
        return self._vfx

    # --- Global ---
    def get_global_budget(self) -> GlobalBudget:
        return self._global

    # --- Naming ---
    def get_naming_rules(self, asset_kind: str) -> Optional[dict]:
        return self._naming.get(asset_kind)

    # --- Export for CI / docs ---
    def to_dict(self) -> dict:
        return {
            "global": {
                "target_fps_mobile": self._global.target_fps_mobile,
                "target_fps_pc": self._global.target_fps_pc,
                "max_draw_calls_mobile": self._global.max_draw_calls_mobile,
                "max_draw_calls_pc": self._global.max_draw_calls_pc,
                "max_texture_memory_mb_mobile": self._global.max_texture_memory_mb_mobile,
                "max_texture_memory_mb_pc": self._global.max_texture_memory_mb_pc,
                "max_tris_per_frame_mobile": self._global.max_tris_per_frame_mobile,
                "max_tris_per_frame_pc": self._global.max_tris_per_frame_pc,
            },
            "mesh_budgets": {
                cat: {sub: {
                    "lod_chain": [{
                        "level": l.level,
                        "max_tris": l.max_tris,
                        "max_verts": l.max_verts,
                        "texture_resolution": l.texture_resolution,
                        "max_texture_count": l.max_texture_count,
                        "max_draw_calls": l.max_draw_calls,
                        "screen_coverage_percent": l.screen_coverage_percent,
                    } for l in b.lod_chain],
                    "max_total_texture_mb": b.max_total_texture_mb,
                    "max_material_count": b.max_material_count,
                    "required_lod_count": b.required_lod_count,
                    "can_instance": b.can_instance,
                    "supports_srp_batcher": b.supports_srp_batcher,
                    "notes": b.notes,
                } for sub, b in subs.items()}
                for cat, subs in self._mesh.items()
            },
            "texture_budgets": {
                k: {
                    "max_resolution": v.max_resolution,
                    "min_resolution": v.min_resolution,
                    "compression_pc": v.compression_pc,
                    "compression_mobile": v.compression_mobile,
                    "compression_console": v.compression_console,
                    "mipmap": v.mipmap,
                    "srgb": v.srgb,
                    "notes": v.notes,
                } for k, v in self._texture.items()
            },
            "vfx_budgets": {
                k: {
                    "max_particles_mobile": v.max_particles_mobile,
                    "max_particles_pc": v.max_particles_pc,
                    "max_overdraw_layers_mobile": v.max_overdraw_layers_mobile,
                    "max_overdraw_layers_pc": v.max_overdraw_layers_pc,
                    "max_texture_resolution": v.max_texture_resolution,
                    "max_gpu_time_ms": v.max_gpu_time_ms,
                    "alpha_clip_required_mobile": v.alpha_clip_required_mobile,
                    "notes": v.notes,
                } for k, v in self._vfx.items()
            },
            "naming_conventions": self._naming,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)


# ============================================================
#  CLI self-test
# ============================================================

if __name__ == "__main__":
    cfg = BudgetConfig()

    print("=" * 60)
    print("  Asset Budget Configuration — 策略/模拟经营游戏")
    print("=" * 60)

    print("\n[Global]")
    g = cfg.get_global_budget()
    print(f"  Target FPS:     Mobile {g.target_fps_mobile} / PC {g.target_fps_pc}")
    print(f"  Max Draw Calls: Mobile {g.max_draw_calls_mobile} / PC {g.max_draw_calls_pc}")
    print(f"  Max Tris/Frame: Mobile {g.max_tris_per_frame_mobile:,} / PC {g.max_tris_per_frame_pc:,}")

    print("\n[Mesh Budgets]")
    for cat, subs in cfg.get_all_mesh_budgets().items():
        for sub, budget in subs.items():
            lods = " -> ".join(f"LOD{l.level}:{l.max_tris:,}" for l in budget.lod_chain)
            inst = " [Instancing]" if budget.can_instance else ""
            print(f"  {cat}/{sub:15s}  {lods}{inst}")

    print("\n[Texture Compression]")
    for t, b in cfg.get_all_texture_budgets().items():
        print(f"  {t:12s}  PC:{b.compression_pc:8s}  Mobile:{b.compression_mobile:10s}  Mipmap:{b.mipmap}")

    print("\n[VFX Budgets]")
    for k, v in cfg.get_all_vfx_budgets().items():
        print(f"  {k:12s}  Particles Mobile:{v.max_particles_mobile:5d} / PC:{v.max_particles_pc:5d}  "
              f"Overdraw M:{v.max_overdraw_layers_mobile} / P:{v.max_overdraw_layers_pc}")

    print("\n[Naming Examples]")
    for kind, rules in cfg._naming.items():
        print(f"  {kind:15s}  e.g. {rules['example']}")

    print(f"\nJSON export: {len(cfg.to_json())} chars")
    print("\nAll budgets loaded successfully.")
