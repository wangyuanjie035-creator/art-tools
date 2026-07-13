# Art Tools Suite — 策略/模拟经营游戏美术工具套件

> 一套从预算定义到 CI 集成的完整美术管线自动化工具集，专为策略/模拟经营游戏设计。

## 目录结构

```
art_tools/
├── budget_config.py              # 资产预算配置中心 (所有预算的唯一真相来源)
├── validator_framework.py         # 验证框架核心 (BaseValidator, Registry, Scanner)
├── validators.py                 # 11 个具体验证器实现
├── metadata_backend.py            # 元数据提取后端 (Pillow for textures)
├── report_generator.py            # 报告生成器 (HTML / JSON / Markdown)
├── atlas_helper.py                # 纹理图集优化决策工具
├── lod_validator.py               # LOD 链验证器 (可独立运行)
├── run_audit.py                   # CLI 入口 (CI/CD 集成)
├── dcc_integrations/
│   ├── blender_validator.py       # Blender 导出前验证脚本
│   └── unity_asset_validator.cs  # Unity AssetPostprocessor 自动验证
└── README.md                      # 本文件
```

## 快速开始

### 1. 查看预算配置

```bash
python art_tools/budget_config.py
```

输出全局预算、网格预算、纹理压缩、特效预算和命名规范。

### 2. 运行资产审计

```bash
# 审计整个目录
python art_tools/run_audit.py --root ./Assets --output ./reports

# 只检查纹理
python art_tools/run_audit.py --root ./Assets --type texture --output ./reports

# CI 模式 (只输出 JSON)
python art_tools/run_audit.py --root ./Assets --ci --output ./reports
```

### 3. LOD 链验证

```bash
# 打印预算表
python art_tools/lod_validator.py --print-budgets

# 验证单个 LOD 链
python art_tools/lod_validator.py --category buildings --subcategory standard \
    --tris 5800 2400 750 180

# 导出预算为 JSON
python art_tools/lod_validator.py --export budgets.json
```

### 4. 纹理图集优化

```bash
# 分析目录中的纹理，生成图集合并方案
python art_tools/run_audit.py --root ./Assets/Textures --atlas-analysis
```

### 5. 导出预算配置 (供引擎侧工具读取)

```bash
python art_tools/run_audit.py --export-config budgets.json
```

## 预算体系

### 全局渲染预算

| 指标 | Mobile | PC |
|------|--------|----|
| 目标帧率 | 30 FPS | 60 FPS |
| 最大 Draw Calls | 500 | 3,000 |
| 最大纹理内存 | 256 MB | 2,048 MB |
| 最大三角面/帧 | 300K | 3M |

### 网格预算 (LOD 链)

| 资产类型 | LOD0 | LOD1 | LOD2 | LOD3 | Instancing |
|----------|------|------|------|------|------------|
| 建筑-地标 | 12K | 5K | 1.5K | 400 | - |
| 建筑-标准 | 6K | 2.5K | 800 | 200 | Yes |
| 建筑-装饰 | 1.5K | 500 | 150 | - | Yes |
| 单位-英雄 | 8K | 3K | 1K | 300 | - |
| 单位-标准 | 4K | 1.5K | 500 | 150 | Yes |
| 地形-地块 | 200 | 50 | - | - | Yes |
| 道具-交互 | 2K | 600 | 200 | - | - |
| 道具-静态 | 800 | 200 | 60 | - | Yes |

### 纹理压缩

| 类型 | PC | Mobile | Mipmap | sRGB |
|------|-----|--------|--------|------|
| Albedo | BC7 | ASTC 6x6 | On | Yes |
| Normal | BC5 | ASTC 6x6 | On | No |
| Roughness/AO | BC4 | ASTC 8x8 | On | No |
| UI | BC7 | ASTC 4x4 | Off | Yes |
| Icon | BC7 | ASTC 4x4 | Off | Yes |

### 特效预算

| 类型 | Mobile 粒子 | PC 粒子 | Mobile 过绘制 | GPU 预算 |
|------|------------|---------|--------------|----------|
| Ambient | 150 | 500 | 2 层 | 0.5ms |
| Gameplay | 300 | 1,000 | 3 层 | 1.5ms |
| Cinematic | 800 | 2,000 | 5 层 | 3.0ms |

## 验证器列表

| 验证器 | 检查内容 | 严重度 |
|--------|---------|--------|
| MeshLODValidator | LOD 链完整性 + 面数预算 | ERROR |
| MeshPivotValidator | pivot 原点 | ERROR |
| MeshMaterialValidator | 材质槽数 | WARN |
| MeshUVValidator | UV/法线/切线 | ERROR/WARN |
| TextureResolutionValidator | 分辨率 + 2的幂 | ERROR/WARN |
| TextureCompressionValidator | 压缩格式 + sRGB | WARN |
| TextureFilesizeValidator | 文件大小合理性 | WARN |
| ShaderParameterValidator | 参数 tooltip 文档 | WARN |
| ShaderMobileVariantValidator | 移动端变体 + Grab Pass | ERROR |
| VFXParticleCountValidator | 粒子数预算 | ERROR |
| VFXOverdrawValidator | 过绘制风险 | WARN |
| NamingConventionValidator | 文件命名规范 | ERROR |

## 命名规范

```
网格:   buildings_standard_house_lod0
纹理:   buildings_standard_house_albedo_1024
材质:   MAT_buildings_house01
图集:   ATLAS_props_environment_1024
```

规则:
- 全小写，下划线分隔
- 网格必须包含 category 和 subcategory
- LOD 级别用 `_lod0` ~ `_lod3` 后缀
- 纹理必须以类型结尾 (`_albedo`, `_normal`, `_roughness` 等)
- 纹理分辨率作为数字后缀 (`_1024`)
- 材质以 `MAT_` 前缀
- 图集以 `ATLAS_` 前缀

## CI/CD 集成

### GitHub Actions

```yaml
name: Art Asset Audit
on: [pull_request]

jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v4
        with:
          python-version: '3.12'
      - run: pip install Pillow
      - name: Run Audit
        run: |
          python art_tools/run_audit.py \
            --root ./Assets \
            --ci \
            --output ./reports
      - name: Upload Report
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: art-audit-report
          path: ./reports/
```

### 退出码

| 退出码 | 含义 |
|--------|------|
| 0 | 全部通过 (可以有 WARN，但无 ERROR) |
| 1 | 有阻断性错误 (ERROR/BLOCK) |
| 2 | 参数错误 |

## 引擎集成

### Unity

将 `dcc_integrations/unity_asset_validator.cs` 放入 `Assets/Editor/` 目录。
导入资产时自动检查:
- 纹理压缩格式自动设置
- 分辨率超标告警
- 网格面数预算检查
- UV/法线检查
- 着色器参数文档检查

菜单项:
- `Art Tools > Validate All Assets` — 手动触发全量验证
- `Art Tools > Export Budget Config` — 导出预算为 JSON

### Blender

在 Blender 的 Scripting 面板中打开 `dcc_integrations/blender_validator.py` 并运行。
检查:
- 网格面数 vs LOD 预算
- UV 通道完整性
- Pivot 原点
- 命名规范
- 非流形几何

## 扩展验证器

```python
from validator_framework import BaseValidator, ValidationResult, Severity, TextureInfo

class MyCustomValidator(BaseValidator):
    asset_type = "texture"

    def validate(self, tex: TextureInfo) -> list[ValidationResult]:
        results = []
        if tex.width != tex.height:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.WARN,
                message="Texture is not square",
                fix_hint="Consider using square textures for better compression",
            ))
        else:
            results.append(ValidationResult(
                validator_name=self.name,
                asset_path=str(tex.path),
                severity=Severity.PASS,
                message="Texture is square",
            ))
        return results
```

注册:

```python
from validators import create_default_registry
registry = create_default_registry(config)
registry.register(MyCustomValidator)
```

## 依赖

- Python 3.10+
- Pillow (纹理元数据提取，可选但推荐)
- trimesh (网格元数据精确提取，可选)

```bash
pip install Pillow trimesh
```

## 设计原则

1. **预算先行**: 所有预算定义在 `budget_config.py` 中，修改一处全管线同步
2. **引擎无关**: 核心逻辑用 Python 实现，通过 Backend 接口适配不同引擎
3. **CI 友好**: JSON 输出 + 退出码，零额外配置接入 CI
4. **可扩展**: 新增验证器只需继承 `BaseValidator` 并注册
5. **渐进式**: 即使没有 Pillow/trimesh 也能降级运行 (基于文件名估算)
