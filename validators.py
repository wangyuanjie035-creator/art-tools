"""
Asset Validators
================
具体验证器实现 — 每个验证器检查资产的某个方面

验证器列表:
1. MeshLODValidator        — LOD 链完整性 + 面数预算
2. MeshPivotValidator      — pivot 原点检查
3. MeshMaterialValidator    — 材质槽数检查
4. TextureResolutionValidator — 纹理分辨率检查
5. TextureCompressionValidator — 纹理压缩格式检查
6. TextureNamingValidator   — 纹理命名规范检查
7. ShaderParameterValidator  — 着色器参数文档检查
8. ShaderMobileVariantValidator — 移动端变体检查
9. VFXParticleCountValidator — 粒子数预算检查
10. VFXOverdrawValidator    — 过绘制检查
11. NamingConventionValidator — 命名规范统一检查
"""

from __future__ import annotations
import re
from pathlib import Path
from typing import Optional

from budget_config import BudgetConfig
from validator_framework import (
    BaseValidator, ValidationResult, Severity,
    MeshInfo, TextureInfo, ShaderInfo, VFXInfo,
)


# ============================================================
#  Mesh Validators
# ============================================================

class MeshLODValidator(BaseValidator):
    """
    验证网格的 LOD 链:
    - LOD 数量是否达标
    - 每个 LOD 面数是否在预算内
    - LOD 之间面数递减比例是否合理 (建议 >40% 削减)
    """

    asset_type = "mesh"

    def validate(self, mesh: MeshInfo) -> list[ValidationResult]:
        results = []

        # 从文件名推断 category / subcategory
        category, subcategory = self._infer_category(mesh.path)
        if not category:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.WARN,
                message="无法从文件名推断资产类别，跳过 LOD 预算检查",
                detail={"filename": mesh.path.name},
                fix_hint="文件名应遵循 category_subcategory_name 格式",
            ))
            return results

        budget = self.config.get_mesh_budget(category, subcategory)
        if not budget:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.WARN,
                message=f"未找到预算定义: {category}/{subcategory}",
                fix_hint=f"在 budget_config.py 中添加 {category}/{subcategory} 的预算",
            ))
            return results

        # 1. LOD 数量检查
        lod_count = len(mesh.tris)
        if lod_count < budget.required_lod_count:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.ERROR,
                message=f"LOD 链不完整: {lod_count} 级, 需要 {budget.required_lod_count} 级",
                detail={"current_lods": lod_count, "required_lods": budget.required_lod_count},
                fix_hint=f"在 DCC 中生成 LOD{lod_count} ~ LOD{budget.required_lod_count - 1}",
            ))
        else:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.PASS,
                message=f"LOD 链完整: {lod_count} 级",
            ))

        # 2. 每个 LOD 面数预算检查
        for i, (tris, lod_spec) in enumerate(zip(mesh.tris, budget.lod_chain)):
            if tris > lod_spec.max_tris:
                over_percent = (tris - lod_spec.max_tris) / lod_spec.max_tris * 100
                results.append(ValidationResult(
                    validator_name=self.name,
                    asset_path=str(mesh.path),
                    severity=Severity.ERROR,
                    message=f"LOD{i} 面数超标: {tris:,} > {lod_spec.max_tris:,} (超出 {over_percent:.0f}%)",
                    detail={
                        "lod_level": i,
                        "actual_tris": tris,
                        "budget_tris": lod_spec.max_tris,
                        "over_percent": round(over_percent, 1),
                    },
                    fix_hint=f"LOD{i} 需要削减 {tris - lod_spec.max_tris:,} 个三角面",
                ))
            else:
                results.append(ValidationResult(
                    validator_name=self.name,
                    asset_path=str(mesh.path),
                    severity=Severity.PASS,
                    message=f"LOD{i} 面数合格: {tris:,} / {lod_spec.max_tris:,}",
                    detail={"lod_level": i, "actual_tris": tris, "budget_tris": lod_spec.max_tris},
                ))

        # 3. LOD 递减比例检查
        for i in range(1, len(mesh.tris)):
            if mesh.tris[i] == 0:
                continue
            reduction = (mesh.tris[i - 1] - mesh.tris[i]) / mesh.tris[i - 1]
            if reduction < 0.4:
                results.append(ValidationResult(
                    validator_name=self.name,
                    asset_path=str(mesh.path),
                    severity=Severity.WARN,
                    message=f"LOD{i} 相比 LOD{i-1} 仅削减 {reduction*100:.0f}%，建议至少 40%",
                    detail={
                        "lod_from": i - 1,
                        "lod_to": i,
                        "reduction_percent": round(reduction * 100, 1),
                    },
                    fix_hint=f"LOD{i} 应进一步减面至 {int(mesh.tris[i-1] * 0.6):,} 以下",
                ))

        return results

    def _infer_category(self, path: Path) -> tuple[Optional[str], Optional[str]]:
        """从文件名推断资产类别"""
        name = path.stem.lower()
        for category in self.config.list_mesh_categories():
            subs = self.config.get_all_mesh_budgets()[category]
            for sub in subs:
                if name.startswith(f"{category}_{sub}"):
                    return category, sub
        return None, None


class MeshPivotValidator(BaseValidator):
    """验证网格 pivot 是否在原点"""

    asset_type = "mesh"

    def validate(self, mesh: MeshInfo) -> list[ValidationResult]:
        if mesh.pivot_at_origin:
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.PASS,
                message="Pivot 在原点",
            )]
        return [ValidationResult(
            validator_name=self.name,
            asset_path=str(mesh.path),
            severity=Severity.ERROR,
            message="Pivot 不在原点，会导致实例化偏移错误",
            detail={"bounding_box": mesh.bounding_box_size},
            fix_hint="在 DCC 中将模型 pivot 重置到原点 (Maya: Modify > Center Pivot; Blender: Object > Set Origin)",
        )]


class MeshMaterialValidator(BaseValidator):
    """验证材质槽数"""

    asset_type = "mesh"

    def validate(self, mesh: MeshInfo) -> list[ValidationResult]:
        category, subcategory = self._infer_category(mesh.path)
        if not category:
            return []

        budget = self.config.get_mesh_budget(category, subcategory)
        if not budget:
            return []

        if mesh.material_slots > budget.max_material_count:
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.WARN,
                message=f"材质槽过多: {mesh.material_slots} > {budget.max_material_count}",
                detail={"actual": mesh.material_slots, "budget": budget.max_material_count},
                fix_hint="合并材质或使用纹理图集减少材质槽数",
            )]
        return [ValidationResult(
            validator_name=self.name,
            asset_path=str(mesh.path),
            severity=Severity.PASS,
            message=f"材质槽数合格: {mesh.material_slots} / {budget.max_material_count}",
        )]

    def _infer_category(self, path: Path) -> tuple[Optional[str], Optional[str]]:
        name = path.stem.lower()
        for category in self.config.list_mesh_categories():
            subs = self.config.get_all_mesh_budgets()[category]
            for sub in subs:
                if name.startswith(f"{category}_{sub}"):
                    return category, sub
        return None, None


class MeshUVValidator(BaseValidator):
    """验证 UV 有效性"""

    asset_type = "mesh"

    def validate(self, mesh: MeshInfo) -> list[ValidationResult]:
        results = []

        if mesh.uv_channels < 1:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.ERROR,
                message="缺少 UV 通道",
                fix_hint="在 DCC 中展开 UV 并导出",
            ))
        else:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.PASS,
                message=f"UV 通道: {mesh.uv_channels}",
            ))

        if not mesh.has_normals:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.ERROR,
                message="缺少法线",
                fix_hint="在 DCC 中重新计算法线",
            ))

        if not mesh.has_tangents:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(mesh.path),
                severity=Severity.WARN,
                message="缺少切线，法线贴图将无法正确显示",
                fix_hint="在 DCC 中生成切线 (通常在导出时勾选 Tangents)",
            ))

        return results


# ============================================================
#  Texture Validators
# ============================================================

class TextureResolutionValidator(BaseValidator):
    """验证纹理分辨率是否在预算内"""

    asset_type = "texture"

    def validate(self, tex: TextureInfo) -> list[ValidationResult]:
        results = []

        # 从文件名提取纹理类型
        tex_type = tex.texture_type
        budget = self.config.get_texture_budget(tex_type) if tex_type else None

        if not budget:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.INFO,
                message=f"未识别纹理类型 '{tex_type}'，跳过分辨率预算检查",
                fix_hint="文件名应包含 _albedo/_normal/_roughness 等类型后缀",
            ))
            return results

        max_dim = max(tex.width, tex.height)

        if max_dim > budget.max_resolution:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.ERROR,
                message=f"分辨率超标: {tex.width}x{tex.height} > {budget.max_resolution}",
                detail={"actual": max_dim, "budget_max": budget.max_resolution},
                fix_hint=f"将纹理缩小到 {budget.max_resolution}x{budget.max_resolution} 以内",
            ))
        elif max_dim < budget.min_resolution:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.WARN,
                message=f"分辨率过低: {tex.width}x{tex.height} < {budget.min_resolution}",
                detail={"actual": max_dim, "budget_min": budget.min_resolution},
                fix_hint=f"源文件分辨率应不低于 {budget.min_resolution}",
            ))
        else:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.PASS,
                message=f"分辨率合格: {tex.width}x{tex.height}",
            ))

        # 检查 2 的幂
        if not tex.is_power_of_two and tex_type not in ("ui", "icon"):
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.WARN,
                message=f"非 2 的幂尺寸 ({tex.width}x{tex.height})，可能影响 Mipmap 生成和压缩效率",
                fix_hint="调整为 2/4/8/16/.../4096 等标准尺寸",
            ))

        return results


class TextureCompressionValidator(BaseValidator):
    """验证纹理压缩设置"""

    asset_type = "texture"

    def validate(self, tex: TextureInfo) -> list[ValidationResult]:
        results = []

        tex_type = tex.texture_type
        budget = self.config.get_texture_budget(tex_type) if tex_type else None

        if not budget:
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.INFO,
                message="未识别纹理类型，跳过压缩检查",
            )]

        # 检查 sRGB 设置
        if tex_type in ("normal", "roughness", "metallic", "ao", "mask") and tex.channels >= 3:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.WARN,
                message=f"{tex_type} 纹理应为线性空间 (sRGB=False)，但文件包含 {tex.channels} 通道",
                detail={"expected_srgb": False, "channels": tex.channels},
                fix_hint=f"在引擎导入设置中将 {tex_type} 的 sRGB 关闭",
            ))

        # 检查 Mipmap
        if tex_type in ("ui", "icon") and budget.mipmap:
            # 这些类型不应该有 mipmap
            pass
        elif tex_type not in ("ui", "icon") and not budget.mipmap:
            pass
        elif tex_type not in ("ui", "icon"):
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.PASS,
                message=f"压缩预算: PC={budget.compression_pc}, Mobile={budget.compression_mobile}",
                detail={
                    "compression_pc": budget.compression_pc,
                    "compression_mobile": budget.compression_mobile,
                    "mipmap": budget.mipmap,
                    "srgb": budget.srgb,
                },
            ))

        # UI 纹理不应有 mipmap
        if tex_type in ("ui", "icon") and tex.has_mipmap:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.WARN,
                message=f"{tex_type} 纹理不应生成 Mipmap",
                fix_hint=f"在引擎导入设置中关闭 {tex_type} 的 Mipmap",
            ))

        return results


class TextureFilesizeValidator(BaseValidator):
    """检查纹理文件大小是否合理"""

    asset_type = "texture"

    def validate(self, tex: TextureInfo) -> list[ValidationResult]:
        # 估算未压缩大小 (宽 * 高 * 通道 * 位深 / 8)
        expected_uncompressed_mb = (
            tex.width * tex.height * tex.channels * (tex.bit_depth // 8)
        ) / (1024 * 1024)

        # 如果文件大小远大于预期，可能是未压缩的源文件
        if tex.file_size_mb > expected_uncompressed_mb * 1.1:
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.WARN,
                message=f"文件偏大 ({tex.file_size_mb:.1f}MB)，建议检查是否为未压缩源文件",
                detail={
                    "file_size_mb": round(tex.file_size_mb, 2),
                    "estimated_uncompressed_mb": round(expected_uncompressed_mb, 2),
                },
                fix_hint="确认是否已应用引擎压缩格式 (BC7/ASTC)",
            )]

        return [ValidationResult(
            validator_name=self.name,
            asset_path=str(tex.path),
            severity=Severity.PASS,
            message=f"文件大小合理: {tex.file_size_mb:.1f}MB",
        )]


# ============================================================
#  Shader Validators
# ============================================================

class ShaderParameterValidator(BaseValidator):
    """验证着色器参数是否有文档"""

    asset_type = "shader"

    def validate(self, shader: ShaderInfo) -> list[ValidationResult]:
        results = []

        for param in shader.exposed_parameters:
            name = param.get("name", "unnamed")
            has_tooltip = bool(param.get("tooltip", "").strip())
            has_range = "range" in param or "default" in param

            if not has_tooltip:
                results.append(ValidationResult(
                    validator_name=self.name,
                    asset_path=str(shader.path),
                    severity=Severity.WARN,
                    message=f"参数 '{name}' 缺少 tooltip 文档",
                    detail={"param_name": name},
                    fix_hint=f"为参数 {name} 添加 tooltip 说明其用途和有效范围",
                ))

            if not has_range:
                results.append(ValidationResult(
                    validator_name=self.name,
                    asset_path=str(shader.path),
                    severity=Severity.INFO,
                    message=f"参数 '{name}' 没有范围限制",
                    detail={"param_name": name},
                    fix_hint=f"为参数 {name} 添加 Range 或默认值约束",
                ))

        if not results:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(shader.path),
                severity=Severity.PASS,
                message=f"所有 {len(shader.exposed_parameters)} 个参数均有文档",
            ))

        return results


class ShaderMobileVariantValidator(BaseValidator):
    """验证着色器是否有移动端安全变体"""

    asset_type = "shader"

    def validate(self, shader: ShaderInfo) -> list[ValidationResult]:
        results = []

        if shader.has_mobile_variant:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(shader.path),
                severity=Severity.PASS,
                message="已包含移动端变体",
            ))
        else:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(shader.path),
                severity=Severity.ERROR,
                message="缺少移动端安全变体 — 移动平台必须降级",
                detail={"has_mobile_variant": False},
                fix_hint="添加 #pragma multi_compile 或 Shader Variant，移除移动端不支持的操作",
            ))

        # 检查变体数
        if shader.variant_count > 128:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(shader.path),
                severity=Severity.WARN,
                message=f"着色器变体数过多: {shader.variant_count} > 128",
                detail={"variant_count": shader.variant_count},
                fix_hint="减少 multi_compile 关键字，使用 Shader Variant Collection 控制编译",
            ))

        # 检查 Grab Pass (移动端性能杀手)
        if shader.uses_grab_pass:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(shader.path),
                severity=Severity.ERROR,
                message="使用了 Grab Pass — 移动端严重性能问题",
                detail={"uses_grab_pass": True},
                fix_hint="用 Scene Color 节点或自定义 RT 替代 Grab Pass",
            ))

        return results


# ============================================================
#  VFX Validators
# ============================================================

class VFXParticleCountValidator(BaseValidator):
    """验证特效粒子数是否在预算内"""

    asset_type = "vfx"

    def validate(self, vfx: VFXInfo) -> list[ValidationResult]:
        results = []

        # 从文件名推断特效类型
        effect_class = self._infer_effect_class(vfx.path)

        if not effect_class:
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(vfx.path),
                severity=Severity.INFO,
                message="无法推断特效类型 (ambient/gameplay/cinematic)，使用默认预算",
                detail={"max_particles": vfx.max_particles_total},
            )]

        budget = self.config.get_vfx_budget(effect_class)
        if not budget:
            return []

        if vfx.max_particles_total > budget.max_particles_mobile:
            over = vfx.max_particles_total - budget.max_particles_mobile
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(vfx.path),
                severity=Severity.ERROR,
                message=f"移动端粒子数超标: {vfx.max_particles_total} > {budget.max_particles_mobile}",
                detail={
                    "actual": vfx.max_particles_total,
                    "budget_mobile": budget.max_particles_mobile,
                    "over": over,
                },
                fix_hint=f"将 Max Particles 降至 {budget.max_particles_mobile}，或减少 Emitter 数量",
            ))
        else:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(vfx.path),
                severity=Severity.PASS,
                message=f"移动端粒子数合格: {vfx.max_particles_total} / {budget.max_particles_mobile}",
            ))

        # GPU 耗时检查
        if vfx.estimated_gpu_time_ms > budget.max_gpu_time_ms:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(vfx.path),
                severity=Severity.WARN,
                message=f"估算 GPU 耗时偏高: {vfx.estimated_gpu_time_ms:.1f}ms > {budget.max_gpu_time_ms:.1f}ms",
                detail={
                    "estimated_ms": vfx.estimated_gpu_time_ms,
                    "budget_ms": budget.max_gpu_time_ms,
                },
                fix_hint="减少粒子数、降低纹理分辨率、或简化着色器",
            ))

        return results

    def _infer_effect_class(self, path: Path) -> Optional[str]:
        name = path.stem.lower()
        if "ambient" in name or "env" in name:
            return "ambient"
        if "cinema" in name or "cutscene" in name:
            return "cinematic"
        return "gameplay"


class VFXOverdrawValidator(BaseValidator):
    """验证特效过绘制风险"""

    asset_type = "vfx"

    def validate(self, vfx: VFXInfo) -> list[ValidationResult]:
        results = []

        if vfx.uses_additive:
            budget = self.config.get_vfx_budget("gameplay")
            if budget and vfx.max_particles_total > 200 and not vfx.uses_alpha_blend:
                results.append(ValidationResult(
                    validator_name=self.name,
                    asset_path=str(vfx.path),
                    severity=Severity.WARN,
                    message=f"大量粒子 ({vfx.max_particles_total}) 使用 Additive 混合 — 过绘制风险高",
                    detail={
                        "particles": vfx.max_particles_total,
                        "blending": "additive",
                    },
                    fix_hint="对远景粒子使用 Alpha Clip 替代 Additive，或降低粒子数",
                ))

        if vfx.uses_additive and vfx.uses_alpha_blend:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(vfx.path),
                severity=Severity.INFO,
                message="同时使用 Additive 和 Alpha Blend — 需要在引擎过绘制视图中验证",
                fix_hint="在 Overdraw 视图模式下检查最坏情况",
            ))

        if not results:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(vfx.path),
                severity=Severity.PASS,
                message="过绘制风险可接受",
            ))

        return results


# ============================================================
#  Naming Convention Validator (通用)
# ============================================================

class NamingConventionValidator(BaseValidator):
    """
    验证文件名是否符合命名规范
    适用于所有资产类型 — 通过子类设置 asset_type 来覆盖不同的资产
    """

    asset_type = "mesh"

    def validate(self, asset_info) -> list[ValidationResult]:
        path = asset_info.path
        ext = path.suffix.lower()

        # 判断资产类型
        mesh_exts = {".fbx", ".glb", ".gltf", ".obj", ".blend"}
        tex_exts = {".png", ".tga", ".exr", ".dds", ".jpg", ".jpeg", ".hdr", ".tif", ".tiff"}
        shader_exts = {".shader", ".shadergraph", ".glsl", ".hlsl", ".usf"}

        if ext in mesh_exts:
            return self._check_naming(path, "mesh")
        elif ext in tex_exts:
            return self._check_naming(path, "texture")
        elif ext in shader_exts:
            return self._check_naming(path, "shader")
        else:
            return []

    def _check_naming(self, path: Path, kind: str) -> list[ValidationResult]:
        rules = self.config.get_naming_rules(kind)
        if not rules or not rules.get("pattern"):
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(path),
                severity=Severity.INFO,
                message=f"无 {kind} 命名规则定义，跳过检查",
            )]

        pattern = re.compile(rules["pattern"])
        name = path.stem.lower()

        if pattern.match(name):
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(path),
                severity=Severity.PASS,
                message=f"命名符合规范: {path.name}",
                detail={"pattern": rules["pattern"]},
            )]
        else:
            return [ValidationResult(
                validator_name=self.name,
                asset_path=str(path),
                severity=Severity.ERROR,
                message=f"命名不符合规范: {path.name}",
                detail={
                    "filename": path.name,
                    "pattern": rules["pattern"],
                    "example": rules.get("example", ""),
                    "rules": rules.get("rules", []),
                },
                fix_hint=f"应遵循格式: {rules.get('example', '参见规范文档')}",
            )]


class TextureNamingValidator(NamingConventionValidator):
    """纹理命名规范验证器 — 注册到 texture 类型"""
    asset_type = "texture"


class ShaderNamingValidator(NamingConventionValidator):
    """着色器命名规范验证器 — 注册到 shader 类型"""
    asset_type = "shader"


# ============================================================
#  Validator Factory — 便捷注册
# ============================================================

def create_default_registry(config: BudgetConfig):
    """创建包含所有默认验证器的注册表"""
    from validator_framework import ValidatorRegistry

    registry = ValidatorRegistry(config)

    # Mesh validators
    registry.register(MeshLODValidator)
    registry.register(MeshPivotValidator)
    registry.register(MeshMaterialValidator)
    registry.register(MeshUVValidator)

    # Texture validators
    registry.register(TextureResolutionValidator)
    registry.register(TextureCompressionValidator)
    registry.register(TextureFilesizeValidator)

    # Shader validators
    registry.register(ShaderParameterValidator)
    registry.register(ShaderMobileVariantValidator)

    # VFX validators
    registry.register(VFXParticleCountValidator)
    registry.register(VFXOverdrawValidator)

    # Naming — 每种资产类型都需要命名检查
    registry.register(NamingConventionValidator)
    registry.register(TextureNamingValidator)
    registry.register(ShaderNamingValidator)

    return registry
