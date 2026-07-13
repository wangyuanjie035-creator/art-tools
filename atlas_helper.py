"""
Texture Atlas Optimizer
=======================
纹理图集优化决策工具

功能:
- 扫描目录中的所有小纹理，计算合并到图集的收益
- 生成图集布局建议 (哪些纹理合并到哪个图集)
- 计算节省的 Draw Call 和内存
- 输出引擎导入配置建议

策略/模拟经营游戏特别需要:
- 大量建筑/单位图标 → 合并到共享图集
- UI 纹理 → 合并到 UI Atlas
- 小道具纹理 → 合并到环境图集
"""

from __future__ import annotations
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
import json
import math


@dataclass
class TextureEntry:
    """单个纹理的图集决策信息"""
    path: Path
    name: str
    width: int
    height: int
    file_size_mb: float
    category: str          # "ui", "icon", "props", "buildings", "units"
    channels: int
    should_atlas: bool     # 是否建议合并到图集
    reason: str            # 建议/不建议的理由


@dataclass
class AtlasPlan:
    """图集方案"""
    atlas_name: str
    target_resolution: int      # 图集边长 (如 2048)
    textures: list[TextureEntry]
    estimated_draw_calls_saved: int
    estimated_memory_mb: float
    fill_rate: float             # 利用率 0-1


class TextureAtlasOptimizer:
    """
    纹理图集优化器

    决策规则:
    1. 分辨率 <= 256 且同类型的纹理 → 合并到图集
    2. 分辨率 > 512 的纹理 → 保持独立 (过大，合并浪费)
    3. UI 纹理 → 强制合并到 UI Atlas
    4. 图标 → 强制合并到 Icon Atlas
    5. 单个图集不超过 2048x2048 (移动端兼容)

    用法:
        optimizer = TextureAtlasOptimizer()
        plan = optimizer.analyze_directory(Path("Assets/Textures"))
        optimizer.print_report(plan)
        optimizer.export_plan(plan, Path("atlas_plan.json"))
    """

    # 图集大小上限
    ATLAS_MAX_SIZE = 2048
    # 最小可合并尺寸 (小于此尺寸才考虑合并)
    ATLAS_MIN_INDIVIDUAL = 256
    # 每个图集最多容纳的纹理数 (保守估计)
    MAX_TEXTURES_PER_ATLAS = 64

    def analyze_textures(self, textures: list[TextureEntry]) -> list[AtlasPlan]:
        """分析纹理列表，生成图集方案"""
        # 按类别分组
        by_category: dict[str, list[TextureEntry]] = {}
        for tex in textures:
            if tex.should_atlas:
                by_category.setdefault(tex.category, []).append(tex)

        plans = []
        for category, texs in by_category.items():
            # 按 sRGB/channels 分组 (不同色彩空间不能合并到同一图集)
            by_colorspace: dict[bool, list[TextureEntry]] = {}
            for tex in texs:
                key = tex.channels >= 3  # True=颜色空间, False=线性空间
                by_colorspace.setdefault(key, []).append(tex)

            for is_color, group in by_colorspace.items():
                # 按 2048 上限分批
                batches = self._split_into_batches(group)
                for i, batch in enumerate(batches):
                    atlas_name = f"ATLAS_{category}"
                    if len(batches) > 1:
                        atlas_name += f"_{i+1:02d}"
                    if not is_color:
                        atlas_name += "_linear"

                    target_res = self._calculate_atlas_size(batch)
                    fill_rate = self._estimate_fill_rate(batch, target_res)
                    mem = sum(t.file_size_mb for t in batch)

                    plans.append(AtlasPlan(
                        atlas_name=atlas_name,
                        target_resolution=target_res,
                        textures=batch,
                        estimated_draw_calls_saved=max(0, len(batch) - 1),
                        estimated_memory_mb=round(mem, 2),
                        fill_rate=round(fill_rate, 2),
                    ))

        return plans

    def analyze_directory(self, root: Path | str) -> list[AtlasPlan]:
        """扫描目录并分析所有纹理"""
        root = Path(root)
        if not root.exists():
            return []

        entries = []
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            if ext not in (".png", ".tga", ".jpg", ".jpeg"):
                continue

            entry = self._create_entry(path)
            if entry:
                entries.append(entry)

        return self.analyze_textures(entries)

    def _create_entry(self, path: Path) -> Optional[TextureEntry]:
        """从文件创建 TextureEntry"""
        file_size = path.stat().st_size / (1024 * 1024)
        name = path.stem.lower()

        # 推断类别
        category = self._infer_category(name)

        # 读取尺寸
        width, height, channels = self._read_dimensions(path)

        # 决策是否合并
        max_dim = max(width, height) if width > 0 else 9999
        should_atlas = max_dim <= self.ATLAS_MIN_INDIVIDUAL

        if should_atlas:
            reason = f"尺寸 {width}x{height} <= {self.ATLAS_MIN_INDIVIDUAL}，建议合并"
        else:
            reason = f"尺寸 {width}x{height} > {self.ATLAS_MIN_INDIVIDUAL}，保持独立"

        if category in ("ui", "icon"):
            should_atlas = True
            reason = f"{category} 纹理必须合并到图集"

        return TextureEntry(
            path=path,
            name=name,
            width=width,
            height=height,
            file_size_mb=round(file_size, 3),
            category=category,
            channels=channels,
            should_atlas=should_atlas,
            reason=reason,
        )

    def _infer_category(self, name: str) -> str:
        """从文件名推断类别"""
        if "ui_" in name or "_ui" in name or name.startswith("ui"):
            return "ui"
        if "icon_" in name or "_icon" in name or name.startswith("icon"):
            return "icon"
        if "buildings_" in name or "building_" in name:
            return "buildings"
        if "units_" in name or "unit_" in name:
            return "units"
        if "props_" in name or "prop_" in name:
            return "props"
        return "misc"

    def _read_dimensions(self, path: Path) -> tuple[int, int, int]:
        """读取图片尺寸 (优先 Pillow，降级文件头)"""
        try:
            from PIL import Image
            img = Image.open(str(path))
            w, h = img.size
            c = len(img.getbands())
            return w, h, c
        except ImportError:
            pass
        except Exception:
            pass

        # 降级: 从文件名中的分辨率后缀推断
        import re
        m = re.search(r'_(\d+)$', path.stem)
        if m:
            dim = int(m.group(1))
            return dim, dim, 4
        return 256, 256, 4  # 默认假设

    def _split_into_batches(self, textures: list[TextureEntry]) -> list[list[TextureEntry]]:
        """将纹理列表分成不超过 MAX_TEXTURES_PER_ATLAS 的批次"""
        batches = []
        for i in range(0, len(textures), self.MAX_TEXTURES_PER_ATLAS):
            batches.append(textures[i:i + self.MAX_TEXTURES_PER_ATLAS])
        return batches

    def _calculate_atlas_size(self, textures: list[TextureEntry]) -> int:
        """计算图集目标尺寸"""
        total_pixels = sum(t.width * t.height for t in textures)
        # 加 20% 的 padding/浪费
        needed = int(total_pixels * 1.2)

        # 找最小的 2 的幂
        size = 64
        while size * size < needed and size < self.ATLAS_MAX_SIZE:
            size *= 2

        return min(size, self.ATLAS_MAX_SIZE)

    def _estimate_fill_rate(self, textures: list[TextureEntry], atlas_size: int) -> float:
        """估算图集填充率"""
        total_pixels = sum(t.width * t.height for t in textures)
        atlas_pixels = atlas_size * atlas_size
        return min(1.0, total_pixels / atlas_pixels) if atlas_pixels > 0 else 0

    # ========================================
    #  Report
    # ========================================

    def print_report(self, plans: list[AtlasPlan]):
        """打印图集方案报告"""
        print("=" * 70)
        print("  纹理图集优化方案")
        print("=" * 70)

        total_saved = 0
        total_mem = 0.0

        for plan in plans:
            print(f"\n  [{plan.atlas_name}]")
            print(f"    目标尺寸: {plan.target_resolution}x{plan.target_resolution}")
            print(f"    纹理数量: {len(plan.textures)}")
            print(f"    填充率:   {plan.fill_rate*100:.0f}%")
            print(f"    内存:     {plan.estimated_memory_mb:.1f}MB")
            print(f"    节省DC:   {plan.estimated_draw_calls_saved}")
            total_saved += plan.estimated_draw_calls_saved
            total_mem += plan.estimated_memory_mb

            for tex in plan.textures[:5]:  # 只显示前 5 个
                print(f"      - {tex.name} ({tex.width}x{tex.height})")
            if len(plan.textures) > 5:
                print(f"      ... 和其他 {len(plan.textures) - 5} 个纹理")

        print(f"\n  {'=' * 66}")
        print(f"  总计: {len(plans)} 个图集, {total_saved} 个 DC 节省, {total_mem:.1f}MB 合并内存")
        print(f"  {'=' * 66}")

    def export_plan(self, plans: list[AtlasPlan], output_path: Path):
        """导出图集方案为 JSON"""
        output_path = Path(output_path)
        data = {
            "total_atlases": len(plans),
            "total_draw_calls_saved": sum(p.estimated_draw_calls_saved for p in plans),
            "atlases": [
                {
                    "name": p.atlas_name,
                    "target_resolution": p.target_resolution,
                    "texture_count": len(p.textures),
                    "fill_rate": p.fill_rate,
                    "memory_mb": p.estimated_memory_mb,
                    "draw_calls_saved": p.estimated_draw_calls_saved,
                    "textures": [
                        {"name": t.name, "size": f"{t.width}x{t.height}", "category": t.category}
                        for t in p.textures
                    ],
                }
                for p in plans
            ],
        }
        output_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
        return output_path
