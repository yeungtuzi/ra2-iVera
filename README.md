# ra2-iVera

RA2 / Yuri's Revenge 的 iPad 原生移植规划：**ReunionLite 启动器 + VERA20K 引擎**。

> 目标设备：iPad Air 4（A14 / 4 GB / 60 Hz / iPadOS 26）
> 当前状态：**阶段 0 审计完成，纯规划，没有实现代码。**

这个仓库只放**规划、审计、UI 示意和补丁记录**。实际代码分在两个独立仓库里：

- 引擎：<https://github.com/yeungtuzi/vera20k>（fork，基于 `0e6d62f97`）
- 启动器：<https://github.com/yeungtuzi/reunion-lite>（基于 `250386d` / VERSION 0.5.5）

## 文档

- [阶段 0 审计：可行性、改动清单、Phase 1 PoC](PHASE0-AUDIT.md)
- [iOS 键盘 shim 审计补丁](patches/ios-keyboard-shim.patch)

## UI 示意

![无视觉干扰的 iPad UI：左侧原版画面，右侧操作说明](mockups/ipad-ui-with-legend.png)

- [纯游戏画面（无任何覆盖层）](mockups/ipad-ui-clean.png)
- [带手势标注的旧版示意图](mockups/ipad-touch-ui.png)

说明：示意图基于现有 VERA 截图；图中的文字/编号只用于规划，实际游戏不显示。

## 已确定的决策

- **两个 App**：ReunionLite 只做 SwiftUI UI；VERA20K 拥有全部游戏资源、配置、存档、mod、任务。
- **不使用 App Group**：两边只通过 URL scheme + 小参数通信。
- **单入口动作 UUID**：`vera20k://<uuid>`；VERA 用 UUID 查表分发，不把 URL 当任意命令通道。
- **B′ 任务清单**：VERA 离线扫描一次，导出 `missions.vmc`；启动器导入，任务包变化不重编启动器。
- **零持久覆盖层**：不加常驻按钮/侧栏/编队面板；原版侧栏、雷达、底栏、编组/建造/命令全部保留。
- **触摸**：单指点按/框选、双指平移、捏合缩放、双指侧栏拖动滚建造槽、三指轻点暂停、双指双击 trainer、长按敌方强制攻击、长按空地/己方右键。
- **无键盘输入**：存档名自动 `任务名 YY-MM-DD HH-MM-SS`；Skirmish 玩家名/种子名自动生成；游戏内不弹软键盘。
- **外接键鼠**：GameController `GCKeyboard`/`GCMouse` 输入桥 + winit 小补丁过滤 `UITouchType::IndirectPointer`；键鼠与 Mac/PC 一致，触摸仍可用。
- **渲染**：固定横向 1920（High）/ 1280（Low），纵向按屏幕比例，等比放大到 2360×1640；原生层不常驻。

## 当前阻塞

Phase 1 需要 **Xcode 26 + iOS 26 SDK**。当前审计机只有 Command Line Tools；Rust 代码已通过 `aarch64-apple-ios` 类型检查，并产出过 arm64 `libvera20k.a`，但还不能链接/签名/真机运行。

## 版权

Red Alert 2 / Yuri's Revenge 及其素材版权归 Electronic Arts。本仓库是个人移植规划，不包含游戏安装文件；截图仅用于规划示意。VERA20K 为 GPLv3 项目。
