"""
Metadata Extractor — Pillow Backend
====================================
基于 Pillow 的纹理元数据提取器

需要安装: pip install Pillow

对于网格和着色器，此 backend 提供基于文件名和文件大小的
估算实现。生产环境应替换为引擎原生 API 的 backend。
"""

from __future__ import annotations
from pathlib import Path
import struct
import re
import os

from validator_framework import (
    MeshInfo, TextureInfo, ShaderInfo, VFXInfo,
    MetadataBackend, compute_file_hash,
)


class PillowBackend(MetadataBackend):
    """
    使用 Pillow 读取纹理元数据 + 基于文件名的网格/着色器估算

    纹理: 精确读取 (Pillow)
    网格: 估算 (文件大小 → 面数估算)
    着色器: 文本解析 (正则提取参数)
    特效: 估算 (文件名 → 类型推断)
    """

    def __init__(self):
        self._pil = None
        try:
            from PIL import Image
            self._pil = Image
        except ImportError:
            pass

    # ========================================
    #  Texture (精确)
    # ========================================

    def extract_texture(self, path: Path) -> TextureInfo:
        file_size = path.stat().st_size / (1024 * 1024)
        file_hash = compute_file_hash(path)

        if self._pil is None:
            # Pillow 不可用时的降级方案 — 尝试从文件头读取
            return self._extract_texture_fallback(path, file_size, file_hash)

        try:
            img = self._pil.open(str(path))
            width, height = img.size
            channels = len(img.getbands())
            bit_depth = 8 if img.mode in ("L", "RGB", "RGBA", "P") else 16

            is_pot = self._is_power_of_two(width) and self._is_power_of_two(height)
            has_mipmap = path.suffix.lower() == ".dds"

            tex_type = self._infer_texture_type(path)

            return TextureInfo(
                path=path,
                file_format=path.suffix.lower().lstrip("."),
                file_size_mb=round(file_size, 3),
                width=width,
                height=height,
                channels=channels,
                is_power_of_two=is_pot,
                bit_depth=bit_depth,
                has_mipmap=has_mipmap,
                texture_type=tex_type,
                file_hash=file_hash,
            )
        except Exception as e:
            return TextureInfo(
                path=path,
                file_format=path.suffix.lower().lstrip("."),
                file_size_mb=round(file_size, 3),
                width=0, height=0, channels=0,
                is_power_of_two=False,
                bit_depth=8,
                has_mipmap=False,
                texture_type=self._infer_texture_type(path),
                file_hash=file_hash,
            )

    def _extract_texture_fallback(self, path: Path, file_size: float, file_hash: str) -> TextureInfo:
        """Pillow 不可用时的降级 — 从文件名和大小估算"""
        # 尝试从 PNG/TGA 文件头读取尺寸
        width, height = self._read_image_header_fallback(path)
        return TextureInfo(
            path=path,
            file_format=path.suffix.lower().lstrip("."),
            file_size_mb=round(file_size, 3),
            width=width,
            height=height,
            channels=4,
            is_power_of_two=self._is_power_of_two(width) and self._is_power_of_two(height),
            bit_depth=8,
            has_mipmap=path.suffix.lower() == ".dds",
            texture_type=self._infer_texture_type(path),
            file_hash=file_hash,
        )

    def _read_image_header_fallback(self, path: Path) -> tuple[int, int]:
        """从文件头读取图片尺寸 (PNG/JPG)"""
        try:
            with open(path, "rb") as f:
                header = f.read(32)
                ext = path.suffix.lower()

                if ext == ".png" and header[:8] == b"\x89PNG\r\n\x1a\n":
                    width = struct.unpack(">I", header[16:20])[0]
                    height = struct.unpack(">I", header[20:24])[0]
                    return width, height

                if ext in (".jpg", ".jpeg"):
                    f.seek(0)
                    data = f.read()
                    idx = data.find(b"\xff\xc0")
                    if idx >= 0:
                        height = struct.unpack(">H", data[idx + 5:idx + 7])[0]
                        width = struct.unpack(">H", data[idx + 7:idx + 9])[0]
                        return width, height
        except Exception:
            pass
        return 0, 0

    def _infer_texture_type(self, path: Path) -> str:
        """从文件名推断纹理类型"""
        name = path.stem.lower()
        for t in ("albedo", "normal", "roughness", "metallic", "ao", "emissive", "mask", "ui", "icon"):
            # 直接用正则匹配完整词，支持类型在文件名任意位置
            if re.search(rf"(?:^|_){t}(?:_|$)", name):
                return t
        # 尝试常见缩写
        if "_nrm" in name or "_nor" in name:
            return "normal"
        if "_col" in name or "_dif" in name or "_base" in name or "_basecolor" in name:
            return "albedo"
        if "_rgh" in name or "_rough" in name:
            return "roughness"
        if "_met" in name or "_mtl" in name:
            return "metallic"
        return "unknown"

    def _is_power_of_two(self, n: int) -> bool:
        if n <= 0:
            return False
        return (n & (n - 1)) == 0

    # ========================================
    #  Mesh (估算)
    # ========================================

    def extract_mesh(self, path: Path) -> MeshInfo:
        """
        估算网格元数据 — 基于 FBX 文件大小

        注意: 这是粗略估算。生产环境应使用:
        - trimesh (Python, 支持 glb/obj)
        - FBX SDK (Python, 支持 fbx)
        - 引擎原生 API (Unity: AssetPostprocessor, Unreal: Editor Utility)
        """
        file_size = path.stat().st_size / (1024 * 1024)
        file_hash = compute_file_hash(path)

        # FBX 面数估算经验公式: ~200 bytes per triangle (含 LOD + 骨骼)
        # 这是非常粗略的估算，仅用于无 SDK 环境下的预检
        estimated_tris = int(file_size * 1024 * 1024 / 200) if file_size > 0 else 0

        # 如果文件名包含 LOD 信息，尝试拆分
        lod_tris = self._parse_lod_from_name(path, estimated_tris)

        return MeshInfo(
            path=path,
            file_format=path.suffix.lower().lstrip("."),
            file_size_mb=round(file_size, 3),
            tris=lod_tris,
            verts=[int(t * 2) for t in lod_tris],
            uv_channels=1,
            has_tangents=True,
            has_normals=True,
            has_vertex_colors=False,
            material_slots=1,
            skeleton_bones=0,
            blend_shapes=0,
            bounding_box_size=(1.0, 1.0, 1.0),
            pivot_at_origin=True,
            file_hash=file_hash,
        )

    def _parse_lod_from_name(self, path: Path, base_tris: int) -> list[int]:
        """如果文件名含 LOD 信息，按经验比例拆分"""
        name = path.stem.lower()

        # 如果是 LOD0 文件，估算完整 LOD 链
        if re.search(r"_lod0$|^lod0_", name):
            return [
                base_tris,
                int(base_tris * 0.45),
                int(base_tris * 0.15),
                int(base_tris * 0.05),
            ]
        # 如果是单文件包含所有 LOD
        else:
            return [base_tris, int(base_tris * 0.45), int(base_tris * 0.15), int(base_tris * 0.05)]

    # ========================================
    #  Shader (文本解析)
    # ========================================

    def extract_shader(self, path: Path) -> ShaderInfo:
        """通过正则解析着色器文件"""
        file_size = path.stat().st_size / (1024 * 1024)
        file_hash = compute_file_hash(path)

        content = ""
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            pass

        # 提取参数 (Unity ShaderLab 格式)
        params = []
        param_pattern = re.compile(
            r'(?:_(\w+)\s*\(\s*"[^"]*"\s*,\s*)(\w+)\s*\)\s*=\s*([^\n,]+)'
        )
        for m in param_pattern.finditer(content):
            params.append({
                "name": m.group(1),
                "type": m.group(2),
                "default": m.group(3).strip(),
                "range": None,
                "tooltip": "",  # 从注释行提取
            })

        # 从注释提取 tooltip
        tooltip_pattern = re.compile(r'//\s*TOOLTIP:\s*(\w+)\s*[:\-]\s*(.+)')
        for m in tooltip_pattern.finditer(content):
            param_name = m.group(1)
            tooltip = m.group(2).strip()
            for p in params:
                if p["name"] == param_name:
                    p["tooltip"] = tooltip

        # 统计 multi_compile / shader_feature
        variant_keywords = re.findall(
            r'#pragma\s+(?:multi_compile|shader_feature)\s+(\w+)', content
        )
        variant_count = 1
        for kw in variant_keywords:
            if kw.startswith("_"):
                variant_count *= 2  # 每个关键字约 2x 变体

        has_mobile = bool(re.search(r'#pragma\s+(?:multi_compile|shader_feature).*MOBILE', content))
        uses_grab = "GrabPass" in content
        uses_custom = "CustomPass" in content or "CommandBuffer" in content

        # 估算 ALU 复杂度 (粗略：统计数学操作出现次数)
        math_ops = len(re.findall(r'\b(sin|cos|tan|pow|exp|log|sqrt|normalize|cross|dot|reflect|refract)\s*\(', content))
        estimated_complexity = math_ops * 8  # 粗略估算

        engine = "unity_urp"
        if "HDRP" in content or "RenderPipeline" in content:
            engine = "unity_hdrp"
        elif ".usf" in path.suffix or ".ush" in path.suffix:
            engine = "unreal"
        elif "godotshader" in path.suffix:
            engine = "godot"

        return ShaderInfo(
            path=path,
            file_format=path.suffix.lower().lstrip("."),
            engine_target=engine,
            exposed_parameters=params,
            variant_count=variant_count,
            has_mobile_variant=has_mobile,
            estimated_complexity=estimated_complexity,
            uses_grab_pass=uses_grab,
            uses_custom_pass=uses_custom,
            file_hash=file_hash,
        )

    # ========================================
    #  VFX (估算)
    # ========================================

    def extract_vfx(self, path: Path) -> VFXInfo:
        """估算特效元数据"""
        file_size = path.stat().st_size / (1024 * 1024)
        file_hash = compute_file_hash(path)

        content = ""
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            pass

        # 统计 Emitter 数量
        emitter_count = len(re.findall(r'(?:Emitter|emitter|ParticleSystem|NiagaraComponent)', content))

        # 提取 Max Particles
        max_particles_matches = re.findall(r'(?:maxParticles|MaxParticles|max_particles|ParticleCount)\s*[=:]\s*(\d+)', content, re.IGNORECASE)
        max_particles = sum(int(m) for m in max_particles_matches) if max_particles_matches else 100

        uses_additive = "Additive" in content or "additive" in content
        uses_alpha = "AlphaBlend" in content or "alpha_blend" in content or "Alpha" in content

        # 估算 GPU 耗时 (非常粗略)
        est_gpu = max_particles * 0.002  # ~0.002ms per particle

        return VFXInfo(
            path=path,
            file_format=path.suffix.lower().lstrip("."),
            engine_target="unity_urp",
            emitter_count=max(1, emitter_count),
            max_particles_total=max_particles,
            uses_additive=uses_additive,
            uses_alpha_blend=uses_alpha,
            texture_slots=1,
            estimated_gpu_time_ms=round(est_gpu, 2),
            file_hash=file_hash,
        )
