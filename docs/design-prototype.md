# 产品设计原型与 Figma 交付记录

- 日期：2026-12-29
- Figma 文件：https://www.figma.com/design/NkDtN6IIwVImRrE7CmeukR
- 文件名称：TieredWaterfall 产品设计系统与核心原型
- 对应 PRD：[产品需求文档](prd.md)

## 已完成

### 页面 1：Cover & Handoff

预留封面与交接说明页；受 Figma Starter 计划限制，当前尚未填充内容。

### 页面 2：Foundations

已建立：

- Primitives 颜色变量：品牌蓝绿、中性灰、状态色及二期深色模式 `dark/*` 预留色
- Color 语义变量：背景、品牌、文字、边框、状态语义色（Light 模式；Starter 计划暂不支持多模式，深色模式留二期）
- Spacing / Radius 变量：4px 间距网格与 4/6/8/12/16/Full 圆角
- 文本样式：Display/32、Title/24、Section/18、Card/15、Body/14、Body Strong/14、Small/12、Small Strong/12、Mono/12、Caption/11
- 视觉样张：语义色卡、字体层级、间距与圆角示例、深色模式说明

### 页面 3：Components & Screens

已建立组件：

- Button：Primary / Secondary / Ghost / Danger × Medium / Small
- StatusTag：待确认 / 待复核 / 已匹配 / 已复核 / 解析中 / 失败
- Input：Default / Focused
- SidebarItem：Default / Active
- MetricCard
- EvidenceCard
- Alert 提示条

已完成核心页面：

1. 工作台首页：概览指标、最近字段任务、待处理事项、本地评估摘要
2. 字段分类分级工作台：任务头、状态指标、字段清单、详情面板与证据卡
3. 报告分级列表：筛选、新建报告任务入口、报告列表与状态
4. 报告详情与规则差异：调整依据、证据链、规则版本差异、复核历史
5. 标准与规则中心：标准/规则导航、规则列表、影响预评估、版本差异摘要
6. 模型与评估中心：模型状态、外发边界、运行记录、本地评估摘要

## 未完成

- 演示模式页面：原计划独立页面，实现时改为字段级与报告级演示引导条（与样例和报告工作台联动），不再单设页面
- Cover & Handoff 页面内容：设计原则、页面清单、组件映射和交互说明
- 关键流程 Prototype 连接与交互标注
- Figma Starter 计划限制：仅支持 3 个页面和单模式变量，后续如升级计划可补充深色模式与更多页面；当前通过 PRD 和前端实现继续推进

## 设计令牌与前端映射建议

| Figma 令牌 | CSS 变量建议 | 说明 |
|---|---|---|
| `color/bg/canvas` | `--tw-color-bg-canvas` | 页面背景 |
| `color/bg/surface` | `--tw-color-bg-surface` | 卡片/表格/抽屉 |
| `color/brand/primary` | `--tw-color-brand-primary` | 主操作、选中态 |
| `color/text/primary` | `--tw-color-text-primary` | 主文字 |
| `color/text/secondary` | `--tw-color-text-secondary` | 辅助文字 |
| `color/border/default` | `--tw-color-border-default` | 边框与分割线 |
| `spacing/8` … `spacing/24` | `--tw-spacing-8` … | 间距 |
| `radius/6` / `radius/8` / `radius/12` | `--tw-radius-6` … | 圆角 |

## 下一步

1. 应用外壳、设计令牌与核心页面已在前端实现（见 PRD 阶段 2 至 5）
2. 若 Figma 计划可用，补充 Cover & Handoff 页面，连接关键流程 Prototype
3. 后续界面改动以本文件与 Figma 组件为对照，保持视觉与交互一致
