"""
Asset Validation Framework
==========================
可扩展的资产验证框架 — 所有验证器的基础设施

核心概念:
- ValidationResult:  单条验证结果 (pass/warn/error)
- AssetInfo:         从文件中提取的资产元数据
- BaseValidator:     所有验证器的基接口
- ValidatorRegistry: 验证器注册与查找

引擎无关设计 — 通过 backend 插件支持不同 DCC/引擎的资产读取。
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, Callable
import hashlib
import json


# ============================================================
#  Validation Result Model
# ============================================================

class Severity(Enum):
    """验证严重等级"""
    PASS = "pass"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"
    BLOCK = "block"     # 阻断性错误，CI 必须失败


@dataclass
class ValidationResult:
    """单条验证结果"""
    validator_name: str          # 验证器名称
    asset_path: str              # 被验证的资产路径
    severity: Severity
    message: str                  # 人类可读信息
    detail: dict = field(default_factory=dict)  # 机器可读详情
    fix_hint: str = ""           # 修复建议

    @property
    def passed(self) -> bool:
        return self.severity in (Severity.PASS, Severity.INFO)

    @property
    def is_blocking(self) -> bool:
        return self.severity in (Severity.ERROR, Severity.BLOCK)

    def to_dict(self) -> dict:
        return {
            "validator": self.validator_name,
            "asset": self.asset_path,
            "severity": self.severity.value,
            "message": self.message,
            "detail": self.detail,
            "fix_hint": self.fix_hint,
        }


# ============================================================
#  Asset Info — 从文件提取的元数据
# ============================================================

@dataclass
class MeshInfo:
    """网格资产元数据"""
    path: Path
    file_format: str               # "fbx", "glb", "obj"
    file_size_mb: float
    tris: list[int]                # 每个 LOD 的三角面数 [LOD0_tris, LOD1_tris, ...]
    verts: list[int]               # 每个 LOD 的顶点数
    uv_channels: int               # UV 通道数
    has_tangents: bool
    has_normals: bool
    has_vertex_colors: bool
    material_slots: int            # 材质槽数
    skeleton_bones: int            # 骨骼数 (0 = 无骨骼)
    blend_shapes: int
    bounding_box_size: tuple[float, float, float]   # (x, y, z) in meters
    pivot_at_origin: bool          # pivot 是否在原点
    file_hash: str                 # 文件内容 hash，用于增量构建


@dataclass
class TextureInfo:
    """纹理资产元数据"""
    path: Path
    file_format: str               # "png", "tga", "exr", "dds", "jpg"
    file_size_mb: float
    width: int
    height: int
    channels: int                  # 1=灰度, 3=RGB, 4=RGBA
    is_power_of_two: bool          # 宽高是否都是 2 的幂
    bit_depth: int                 # 8, 16, 32
    has_mipmap: bool               # 文件内是否自带 mipmap (DDS)
    texture_type: str              # "albedo", "normal", etc. — 从文件名推断
    file_hash: str


@dataclass
class ShaderInfo:
    """着色器资产元数据"""
    path: Path
    file_format: str               # "shader", "shadergraph", "glsl", "hlsl", "usf"
    engine_target: str             # "unity_urp", "unity_hdrp", "unreal", "godot"
    exposed_parameters: list[dict] # [{name, type, default, range, tooltip}]
    variant_count: int             # 编译变体数
    has_mobile_variant: bool
    estimated_complexity: int      # 估算的 ALU 指令数 (0 = 未分析)
    uses_grab_pass: bool
    uses_custom_pass: bool
    file_hash: str


@dataclass
class VFXInfo:
    """特效资产元数据"""
    path: Path
    file_format: str
    engine_target: str
    emitter_count: int
    max_particles_total: int       # 所有 emitter 合计最大粒子数
    uses_additive: bool
    uses_alpha_blend: bool
    texture_slots: int
    estimated_gpu_time_ms: float   # 估算 GPU 耗时
    file_hash: str


# ============================================================
#  Base Validator
# ============================================================

class BaseValidator(ABC):
    """
    所有验证器的抽象基类

    子类只需实现 validate() 方法，返回 ValidationResult 列表。
    """

    def __init__(self, config):
        self.config = config
        self.name = self.__class__.__name__

    @abstractmethod
    def validate(self, asset_info) -> list[ValidationResult]:
        """
        验证单个资产，返回验证结果列表。

        Args:
            asset_info: MeshInfo / TextureInfo / ShaderInfo / VFXInfo

        Returns:
            验证结果列表，至少包含一条
        """
        ...

    @property
    @abstractmethod
    def asset_type(self) -> str:
        """此验证器处理的资产类型: "mesh" | "texture" | "shader" | "vfx" """
        ...


# ============================================================
#  Validator Registry
# ============================================================

class ValidatorRegistry:
    """
    验证器注册表 — 管理所有已注册的验证器

    用法:
        registry = ValidatorRegistry(config)
        registry.register(MeshLODValidator)
        registry.register(TextureCompressionValidator)
        ...
        results = registry.validate_all(asset_infos)
    """

    def __init__(self, config):
        self.config = config
        self._validators: dict[str, list[BaseValidator]] = {
            "mesh": [],
            "texture": [],
            "shader": [],
            "vfx": [],
        }

    def register(self, validator_class: type[BaseValidator]):
        """注册一个验证器类"""
        instance = validator_class(self.config)
        self._validators[instance.asset_type].append(instance)
        return instance

    def get_validators(self, asset_type: str) -> list[BaseValidator]:
        return self._validators.get(asset_type, [])

    def validate_asset(self, asset_info) -> list[ValidationResult]:
        """验证单个资产，自动路由到对应类型的验证器"""
        # 根据 asset_info 类型确定 asset_type
        if isinstance(asset_info, MeshInfo):
            asset_type = "mesh"
        elif isinstance(asset_info, TextureInfo):
            asset_type = "texture"
        elif isinstance(asset_info, ShaderInfo):
            asset_type = "shader"
        elif isinstance(asset_info, VFXInfo):
            asset_type = "vfx"
        else:
            return [ValidationResult(
                validator_name="Registry",
                asset_path=str(getattr(asset_info, 'path', 'unknown')),
                severity=Severity.ERROR,
                message=f"Unknown asset info type: {type(asset_info).__name__}",
            )]

        results = []
        for validator in self._validators[asset_type]:
            try:
                results.extend(validator.validate(asset_info))
            except Exception as e:
                results.append(ValidationResult(
                    validator_name=validator.name,
                    asset_path=str(asset_info.path),
                    severity=Severity.ERROR,
                    message=f"Validator crashed: {e}",
                    fix_hint="Check validator implementation or asset file integrity",
                ))
        return results

    def validate_all(self, asset_infos: list) -> list[ValidationResult]:
        """批量验证所有资产"""
        all_results = []
        for info in asset_infos:
            all_results.extend(self.validate_asset(info))
        return all_results


# ============================================================
#  File Hash Utility (用于增量构建)
# ============================================================

def compute_file_hash(path: Path, chunk_size: int = 65536) -> str:
    """计算文件内容的 SHA256 hash，用于增量构建判断"""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()[:16]  # 截取前 16 位足够用


# ============================================================
#  Asset Scanner — 文件系统扫描
# ============================================================

class AssetScanner:
    """
    扫描目录中的资产文件，返回文件路径列表

    支持的文件扩展名:
    - Mesh:     .fbx, .glb, .gltf, .obj, .blend
    - Texture:   .png, .tga, .exr, .dds, .jpg, .jpeg, .hdr, .tif, .tiff
    - Shader:    .shader, .shadergraph, .glsl, .hlsl, .usf, .ush, .godotshader
    - VFX:       .vfxgraph, .niagara, .tscn, .gdpart
    """

    EXTENSIONS = {
        "mesh":     {".fbx", ".glb", ".gltf", ".obj", ".blend"},
        "texture":  {".png", ".tga", ".exr", ".dds", ".jpg", ".jpeg", ".hdr", ".tif", ".tiff"},
        "shader":   {".shader", ".shadergraph", ".glsl", ".hlsl", ".usf", ".ush", ".godotshader"},
        "vfx":      {".vfxgraph", ".niagara", ".tscn", ".gdpart"},
    }

    # 常见忽略目录
    IGNORE_DIRS = {
        ".git", ".svn", "node_modules", "__pycache__",
        ".workbuddy", "temp", "tmp", "cache",
    }

    def __init__(self):
        self.all_exts = set()
        for exts in self.EXTENSIONS.values():
            self.all_exts.update(exts)

    def scan(self, root: Path | str, asset_type: Optional[str] = None) -> list[Path]:
        """
        扫描目录下的所有资产文件

        Args:
            root: 扫描根目录
            asset_type: 只扫描指定类型 ("mesh"/"texture"/"shader"/"vfx")，None = 全部

        Returns:
            匹配的文件路径列表
        """
        root = Path(root)
        if not root.exists():
            return []

        if asset_type:
            exts = self.EXTENSIONS.get(asset_type, set())
        else:
            exts = self.all_exts

        results = []
        for path in root.rglob("*"):
            # 跳过忽略目录
            if any(part in self.IGNORE_DIRS for part in path.parts):
                continue
            if path.is_file() and path.suffix.lower() in exts:
                results.append(path)

        return results

    def classify(self, path: Path) -> Optional[str]:
        """判断文件属于哪个资产类型"""
        ext = path.suffix.lower()
        for asset_type, exts in self.EXTENSIONS.items():
            if ext in exts:
                return asset_type
        return None


# ============================================================
#  Metadata Extractor (Backend Interface)
# ============================================================

class MetadataBackend(ABC):
    """
    元数据提取后端接口 — 不同引擎/DCC 需要不同实现

    实现示例:
    - PillowBackend:     用 Pillow 读取纹理元数据 (通用)
    - TrimeshBackend:    用 trimesh 读取 glb/obj 元数据
    - UnityBackend:      用 Unity API / AssetPostprocessor (C# 侧)
    - UnrealBackend:     用 Python Editor Script (Unreal API)
    """

    @abstractmethod
    def extract_mesh(self, path: Path) -> MeshInfo:
        ...

    @abstractmethod
    def extract_texture(self, path: Path) -> TextureInfo:
        ...

    @abstractmethod
    def extract_shader(self, path: Path) -> ShaderInfo:
        ...

    @abstractmethod
    def extract_vfx(self, path: Path) -> VFXInfo:
        ...
