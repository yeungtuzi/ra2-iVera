# 阶段 0 审计：ReunionLite + VERA20K 移植 iPad

- 审计日期：2026-11-11
- 引擎基线：`yeungtuzi/vera20k` `0e6d62f97cb91bb47556196b499bcbb90e7cad38`（2026-11-09）
- 启动器基线：`yeungtuzi/reunion-lite` `250386d562f7ba6a8c3ce50c312ad887759ab2bf`，`VERSION 0.5.5`
- 目标机：iPad Air 4（A14 / 4 GB / 60 Hz / iPadOS 26）
- 审计机：macOS 27 arm64；Rust 1.99.1；**只有 Command Line Tools，没有 Xcode / iPhoneOS SDK**

> 本审计只读代码与做类型检查，没有启动 VERA 或游戏。所有“已验证”均标明验证方式；没有设备/模拟器运行结论。

---

## 0. 结论摘要

1. **源码级 iOS 可行性很好。** 在干净 HEAD 上直接 `cargo check --target aarch64-apple-ios --lib --features debug-tools`，只报 **6 个错误，集中在 3 个文件**，全部是 winit 桌面-only 的 `modifier_supplement`。把现有的 Android/浏览器键盘 shim 的 `cfg` 加上 `target_os = "ios"` 后，**类型检查通过（0 error）**；进一步用 `crate-type=["lib","staticlib"]` 试构建，**产出了 arm64 的 `libvera20k.a`（debug，683 MB）**。这是本次审计最重要的正面结论。
2. **运行时可行性取决于 winit iOS 的宿主方式。** winit 0.30.13 自带 iOS 后端：UIView/CAMetalLayer、触摸、pinch/pan/double-tap/rotation 手势、`MemoryWarning`、`Occluded`、`Suspended/Resumed` 都有；wgpu Metal surface 可以走现有 `GpuContext`。但 **`UIApplicationMain(..., None, None)` 不会自动安装 `UIApplicationDelegate`**：winit 的文档明确要求自定义 delegate 放在 main nib；SwiftUI `@main` + `@UIApplicationDelegateAdaptor` 与 winit 的 `run()` 冲突（winit 会断言 `sharedApplication` 必须为 nil）。所以 App B 不能是 SwiftUI 生命周期，必须用 main nib 的 AppDelegate，或给 winit 打一个很小的 delegate-class 补丁。
3. **最大工程风险不是编译，是内存与资源生命周期。** VERA 的渲染是**大图集**架构（unit atlas 8192² R8、tile atlas 可到 16384² RGBA+depth、sprite/overlay/cameo 各自成页），不是“asset id → 单张 texture”。当前 unit atlas 还在 CPU 侧保留每张 sprite 的调色板像素副本；MIX sticky cache 无上限。按现有上限，单张 16384² RGBA 就是 1 GB，4 GB iPad 上不可接受。**必须把“per-asset LRU”落到 VERA 实际可做的“atlas/page 粒度预算 + 场景级释放 + CPU 像素副本丢弃”，否则 Phase 5 会变成 renderer 重写。**
4. **文件系统/启动器模型需要正面改。** macOS 启动器把 mod、任务目录、地图、CSF、AIMD 全部 hardlink/copy 进 `Run/`，再用 `-SPAWN` 拉起。iPad 上启动器不读 VERA 沙盒，也没有 App Group；VERA 必须自己完成“按任务的 staging”（建议：容器内 staging 目录 + symlink/overlay roots），不能依赖启动器改 `Run/`。
5. **工具链是当前唯一硬阻塞（针对真机 App）。** 这台 Mac 没有 Xcode/iPhoneOS SDK；不加 `SDKROOT` 时 `cargo build` 的 `ring` 构建脚本会因 `xcrun --sdk iphoneos` 失败。把 `SDKROOT` 指向 macOS SDK 后，本次审计已能产出 arm64 的 `libvera20k.a`（见附录 A），但这只验证 Rust 代码/归档；iOS App 的链接、签名、真机运行仍必须装 Xcode 26 + iOS 26 SDK。
6. **按你的修正采用 B′：VERA 离线扫描一次 → 导出任务清单文件 → 启动器导入，不重编启动器。** 仍然每个任务一个 UUID，但 3000 条不再编译进启动器，而是运行时从 `missions.vmc` 导入。前提仍是 **VERA 自己要有 `MissionIndex`**，才能把 UUID 解析成 `Scenario + Mission 目录 + Mod + Side/Difficulty`；VERA 现在只有零售 `BATTLEMD` 的 `CampaignRegistry` 和遭遇战地图目录，没有 ReunionLite 的 `Maps/CP` 扫描器。这个索引只是约 3400 条元数据（几 MB，不是资产导入）；Phase 3 要把 `reunion-lite/src/core/campaign.cpp` 的扫描逻辑移植成 Rust，见 §4.8。

---

## 1. iOS 可行性结论

### 1.1 源码/依赖层：可移植

在干净 `0e6d62f` 上做的实际验证：

```text
cargo check --target aarch64-apple-ios --lib --features debug-tools
```

第一次结果：6 error / 3 文件：

| 文件 | 错误 |
|---|---|
| `vera20k/src/app/mod.rs:28` | `winit::platform::modifier_supplement` 在 iOS 不存在 |
| `vera20k/src/app/input/keyboard.rs:19` | 同上 |
| `vera20k/src/app/handler.rs:1226,1573`；`input/keyboard.rs:529`；`shell_main_menu.rs:1926` | `KeyEvent::key_without_modifiers()` 由上述 trait 提供 |

winit 的 `modifier_supplement` 只在 Windows/macOS/X11/Wayland 编译；VERA 已经为 Android/浏览器准备了 `src/app/keyboard_shim.rs`。把两处正/负 `cfg` 加上 `target_os = "ios"`（共 3 个文件、5 行）后，第二次 `cargo check` **通过**（25 个 warning，无 error）。

**结论：** VERA 的 Rust 代码没有 iOS 专属的深层依赖问题；`objc2-app-kit` 的使用都已在 `#[cfg(target_os = "macos")]` 下，iOS 不会编译到 AppKit。`std::process::Command` 在 iOS 上能编译（运行会失败），不是编译阻塞。

### 1.2 winit 0.30.13 iOS 后端：能跑，但有四个约束

代码位置：`~/.cargo/registry/.../winit-0.30.13/src/platform_impl/ios/`。

**已有能力：**

- `WinitUIWindow` + `WinitView`（UIView）+ `CAMetalLayer` 路径；wgpu 的 `create_surface(window)` 走 `UiKitWindowHandle`。
- 触摸：`touchesBegan/Moved/Ended/Cancelled` → `WindowEvent::Touch`，带 `force`、`TouchPhase`。
- 手势：`PinchGesture`、`PanGesture`、`DoubleTapGesture`、`RotationGesture`（需要显式 `recognize_*`）。
- 生命周期：`applicationDidBecomeActive` → `Resumed`；`applicationWillResignActive` → `Suspended`；`didEnterBackground` → `Occluded(true)`；`UIApplicationDidReceiveMemoryWarningNotification` → `Event::MemoryWarning`。
- `ControlFlow::WaitUntil` 由 CFRunLoop waker 驱动，60 Hz 帧调度可用。
- 软键盘：`WinitView` 实现 `UIKeyInput`；`set_ime_allowed(true)` 会 `becomeFirstResponder`，`insertText`/`deleteBackward` 会合成 `KeyboardInput`。

**约束：**

1. **没有硬件键盘 keyCode。** 只处理 `insertText`/`deleteBackward`；不会产生 Esc、Ctrl、数字键、方向键。`KeyEvent.physical_key` 对文本输入是 `Unidentified`。
   - 影响：Esc/暂停需要 synthetic event；编队/建造/命令走原版 UI + 手势；Ctrl 强制攻击由“长按敌方”合成。不新增常驻按钮。
   - 方案：原生按钮 → Rust 的 action dispatcher → 合成 `WindowEvent::KeyboardInput`/直接调用输入 owner；或用 `UIKeyCommand` 捕获外接键盘再注入。Phase 5 做完整覆盖层，Phase 1 先验证合成 Esc。
2. **没有鼠标/光标。** `set_cursor_grab` 返回 `NotSupported`，`set_cursor_visible` 是空操作。VERA 的 `cursor.rs` 已经容忍 grab 失败；iOS 上 `pointer_held=false`，不会崩。
3. **safe area 与 surface 尺寸需要实测。** winit 的 `Window::inner_size()` 在 iOS 返回 **safe-area 尺寸**（`safe_area_screen_space()`），而 CAMetalLayer/UIView 覆盖整个屏幕。`GpuContext` 用 `window.inner_size()` 配置 surface；如果 wgpu 把 drawableSize 设成 safe-area 尺寸，画面可能被放大/裁切或出现黑边。**Phase 1 必须在真机上验证 2360×1640、safe-area、横屏、旋转。**
4. **`set_fullscreen(None)` 被忽略**；`fullscreen()` 通过比较 window frame 与 screen bounds 判断，几乎总是 `Some`。VERA 的 Options 全屏开关在 iOS 上没有意义，应隐藏或固定为全屏。`set_outer_position` 在 iOS 会改 `UIWindow.bounds.origin`，**必须跳过** VERA 的窗口位置恢复/居中逻辑，否则窗口会被挪走。

### 1.3 UIApplicationDelegate / 冷启动 URL：winit 的真实行为

winit 的 `EventLoop::run`：

```rust
UIApplicationMain(
    *_NSGetArgc(),
    NonNull::new(*_NSGetArgv()).unwrap(),
    // We intentionally override neither the application nor the delegate, to allow the
    // user to do so themselves!
    None,
    None,
)
```

`delegateClassName = nil` 的含义是“从 main nib 加载 delegate”，**不是“winit 会自动安装一个可被你替换的 delegate”**。winit 文档也写明：

> Winit guarantees that it will not register an application delegate, so you can set up a custom one in a nib file instead.

因此：

- **可行（上游兼容）**：Info.plist 设 `NSMainNibFile=Main`，`Main.xib` 的 File's Owner 是 `UIApplication`，里面放一个 `VERAAppDelegate` 对象并连接 `delegate` outlet。`UIApplicationMain(None, None)` 加载 xib，delegate 在 `didFinishLaunching` 之前就位，能拿到 `UIApplicationLaunchOptionsURLKey`。窗口由 winit 自己创建，xib 不要建 window。
- **不可行**：SwiftUI `@main App` + `@UIApplicationDelegateAdaptor`。SwiftUI 的 `@main` 会先调 `UIApplicationMain`，之后 Rust 再调 winit 的 `run()`，winit 会命中 `assert!(application.is_none())` 并 panic。
- **可选（要改依赖）**：给 winit 0.30.13 打一个小补丁，把最后两个 `None` 中的 delegate 换成 `Some(delegate_class)`，并暴露一个设置入口。上游 winit PR #3758（2026-09）已经在做“允许用户注册 application delegate”，但 **0.30.13 没有这个 API**。个人项目可以 vendor/fork；如果不想碰依赖，用 main xib。

**建议 Phase 1 先用 main xib（不改 winit）**；若 iOS 26 的 scene 生命周期导致 xib delegate 不生效，再切到 10 行 winit 补丁。两种方案都不影响 Rust 层。

### 1.4 工具链/构建：当前硬阻塞

审计机：

```text
xcode-select -p  → /Library/Developer/CommandLineTools
xcrun --sdk iphoneos --show-sdk-path → error: SDK "iphoneos" cannot be located
```

- `rustup target add aarch64-apple-ios` 已完成。
- `cargo check` 可以过（用 `SDKROOT=MacOSX27.0.sdk` 绕过 `ring` 的 cc 构建），但这不是合法的 iOS 构建。
- 不加 `SDKROOT` 时，`cargo build`（staticlib）会在 `ring v0.17.14` 的 build script 处因找不到 iPhoneOS SDK 失败；`ring` 来自 updater 的 rustls 依赖。把 `SDKROOT` 指向 macOS SDK 后，本次试验**成功产出了 arm64 的 `libvera20k.a`**（4m12s，debug 683 MB）——但这只证明 Rust 代码/归档能生成，不代表 iOS 链接/设备可运行；`ring` 的 arm64 对象仍需在真正的 iPhoneOS SDK 下重编。
- **Phase 1 前置：安装 Xcode 26.x（含 iOS 26 SDK），`sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`，`xcodebuild -runFirstLaunch`。** 没有这一步，不能产出 `.a`/`.ipa`，也不能在设备上验证 Metal/触摸。

### 1.5 结论

| 维度 | 结论 |
|---|---|
| Rust 源码 | **可行**，只需 3 文件键盘 shim cfg；类型检查已通过 |
| winit 窗口/输入/生命周期 | **基本可行**，需处理 safe-area、横屏、surface suspend/resume、无硬件键盘 |
| wgpu Metal | **预计可行**，A14 支持所需 downlevel flags；Phase 1 真机验证 surface/format/60 fps |
| 冷启动 URL | **可行但必须用 main nib delegate 或补丁**；SwiftUI App 生命周期不行 |
| 资源/内存 | **高风险**，现有 atlas 上限与 CPU 副本不适合 4 GB；Phase 5 需预算/裁剪 |
| 构建/签名 | **需 Xcode**；当前机器缺 SDK，是唯一硬阻塞 |
| 总体 | **可移植，但 Phase 1 必须先解决宿主/delegate 与 safe-area，Phase 5 必须重做内存预算** |

---

## 2. 架构与启动路径（现状）

### 2.1 桌面

```text
main.rs
  -> app_bundle::enter_data_folder()       // macOS bundle / Linux AppImage
  -> entry::init_logging()
  -> entry::run(app_bundle)
       -> parse_launch_args()
       -> EventLoop::builder().build()
       -> quit_guard::install()
       -> entry::run_with_loop()
            -> system_dialog::enable_fatal_messages()
            -> single_instance::acquire()
            -> App::new / new_spawn / ...
            -> event_loop.run_app(&mut app)   // winit ApplicationHandler
```

`App` 的 `ApplicationHandler` 实现：`resumed()` 创建窗口 + `GpuContext`；`window_event()` 处理输入/生命周期；`about_to_wait()` 驱动帧；`suspended()` 目前只对 Android 做 surface 释放。

### 2.2 Android（iOS 的直接参照）

`vera20k/android/src/lib.rs` 已经解决了同类问题：

- `android_main(app)`：`keep_screen_on` → `folder_picker::install` → `entry::adopt_android_data_dir` → `init_logging` → `EventLoop::builder().with_android_app(app).build()` → `entry::run_with_loop(Interactive(default), false, event_loop)`。
- `adopt_android_data_dir` 同时做 `platform_dir::set` 和 `set_current_dir`，让 `logs/`、`config.toml`、`VERA.INI`、存档都落在可写目录。
- `folder_picker` / `import_status` 是平台无关的异步 seam；iOS 可以复用，只换 Swift 的 `UIDocumentPickerViewController`。

**iOS 应该照这个形状做一个 `ios/` crate（staticlib），而不是改 `main.rs`。**

### 2.3 iOS 目标形态

```text
Xcode app (UIKit)
  main.m -> vera_ios_main()
  AppDelegate (main xib)
    didFinishLaunching: 读 UIApplicationLaunchOptionsURLKey -> vera_ios_enqueue_url()
    openURL:options:    -> vera_ios_enqueue_url()
  vera_ios_main() [Rust staticlib]
    -> Swift 传入 Documents 路径 / 或 NSHomeDirectory()
    -> adopt_ios_data_dir()       // 新增，等价 Android
    -> folder_picker::install(...)
    -> EventLoop::builder().build()
    -> entry::run_with_loop(Interactive(default), false, event_loop)
         -> winit UIApplicationMain(None, None) -> main xib delegate
         -> App::new -> shell
    -> about_to_wait: drain pending URLs -> actions::dispatch()
```

---

## 3. 需要改动的文件/模块清单

### 3.1 P0：Phase 1 前必须动（最小集）

| # | 文件 | 现状/问题 | 最小改动 | 验证 |
|---|---|---|---|---|
| 1 | `src/app/mod.rs`、`src/app/input/keyboard.rs`、`src/app/keyboard_shim.rs` | iOS 没有 `modifier_supplement` | 两处 cfg 加 `target_os = "ios"`；shim 注释加 iOS | `cargo check --target aarch64-apple-ios` 0 error（已验证） |
| 2 | 新增 `ios/`（Rust staticlib crate） | 没有 iOS 入口 | `[lib] crate-type=["staticlib"]`；`vera_ios_main`；`adopt_ios_data_dir` | `cargo build --target aarch64-apple-ios`；`lipo -info` |
| 3 | 新增 Xcode app | 没有 iOS 工程 | UIKit + main xib AppDelegate + 桥接头；`Info.plist` URL scheme / 文件共享 | 真机启动、URL 冷/热启动 |
| 4 | `src/entry.rs`、`src/util/config.rs`、`src/util/logging.rs` | iOS 没有 `enter_data_folder`；`default_settings_dir` 走 `HOME`；日志用 cwd | 新增 `adopt_ios_data_dir`（`platform_dir::set` + `set_current_dir`）；iOS 分支返回 `Documents/VERA20k`；首启写 `config.toml` | 日志/存档落容器；重启后仍在 |
| 5 | `src/app/initialize.rs` | 窗口尺寸/位置/全屏/光标 | iOS 跳过 `set_outer_position`/居中/全屏切换；设置横屏、隐藏 home indicator、`isIdleTimerDisabled` | 真机窗口不被挪走；横屏满屏 |
| 6 | `src/app/handler.rs` | `suspended/resumed` 只处理 Android；无 `memory_warning`；忽略 pinch | Android 的 `#[cfg]` 加 iOS；实现 `memory_warning`；接 pinch/pan；必要时合成 Esc | 切后台/回前台 surface 恢复；内存警告日志 |
| 7 | `src/render/gpu.rs` | surface 只在 Android 释放/重建 | 复用 `suspend_surface`/`restore_surface`；iOS 允许配置 1920/1280 宽离屏源目标 | 后台 10 s 回来不黑屏 |
| 8 | `src/app/display_target.rs` | 调 `set_outer_position`、monitor/fullscreen | iOS 走 no-op/单屏分支 | 不 panic、不挪窗 |

### 3.2 P1：Phase 2/3 必须动

| # | 文件 | 问题 | 改动 |
|---|---|---|---|
| 9 | `src/ui/asset_import.rs`、`src/util/folder_picker.rs` | `AVAILABLE` 只 Android；无 iOS picker | 加 iOS；Swift `UIDocumentPickerViewController` → `folder_picker::deliver`；或先走 Files 文件共享 |
| 10 | `src/app/app_bundle.rs` | 首启 `NSAlert`/`NSOpenPanel`，Linux 用 zenity/kdialog | iOS `ensure_game_folder` 直接 true；导入由 VERA 自己做 |
| 11 | `src/app/system_dialog.rs` | iOS 落到 `eprintln`，玩家看不到 | iOS 用 `UIAlertController`（通过 Swift 回调或 `objc2-ui-kit`）；或把错误写进状态卡 |
| 12 | `src/app/web_link.rs` | `open`/`xdg-open` | iOS `UIApplication.openURL`；或直接禁用 |
| 13 | `src/app/updater/*`、`src/app/handler.rs:2007` | updater 在 iOS 仍编译并 poll；用 `Command`/ring | `#[cfg(not(target_os = "ios"))]` 整个 updater + poll；或 feature 关掉 |
| 14 | `src/app/map_picture/*` | HD 地图预览用 `Command::new(current_exe)` 子进程 | iOS 默认 `hd_map_previews=false` 并隐藏选项；后续改进程内渲染 |
| 15 | `src/app/input/touch.rs`、`camera.rs` | 已有单指点击/拖框/双指平移/长按右键；缺捏合缩放 | 在 `TouchMouseMapper` 加双指距离变化 → zoom delta；或只注册 winit pinch 并让 mapper 忽略双指 pan（避免双倍） |
| 16 | `src/app/input/keyboard.rs`、`handler.rs` | 无硬件键 | Esc/暂停用三指轻点合成；训练器用双指双击切换；编队/命令走原版 UI；长按敌方合成 Ctrl+左键 |
| 17 | `src/app/persistence/*` | 存档路径依赖 settings_dir；原子写 | 确认 iOS 容器路径；写临时文件 + rename；文件保护级别；后台保存任务 |
| 18 | `src/audio/*` | cpal/rodio 默认没有 AVAudioSession | Swift 设 category/active；处理 interruption/route change；保留 `VERA_AUDIO_BUFFER` |
| 19 | 新增 `src/app/ios/actions.rs` | 没有 URL 动作分发 | UUID 表 + 参数白名单 + `dispatch(url)`；冷/热启动共用 |
| 19a | 新增 `src/rules/mission_index.rs`、`src/bin/export-missions.rs`、启动器 `MissionCatalogImporter.swift` | B′ 需要 UUID→任务解析；VERA 没有 `Maps/CP` 扫描器；启动器需要导入任务清单 | 移植 `ScanCampaigns`；UUIDv5；缓存/指纹；导出 `missions.vmc`；启动器 DocumentPicker 导入/解析 | 迷你 fixture；3390 条计数；UUID 稳定；坏目录不进清单；缓存失效；导入畸形文件不崩 |
| 19b | `src/app/frame.rs:1392`、`src/app/handler.rs:911`、`src/app/debug_tools.rs` | trainer 面板 InGame 始终绘制 | 增加 `trainer_panel_visible`（iOS 默认 false）；双指双击切换；只有 visible 时绘制/命中 | 显示/隐藏不崩；隐藏时触摸回到游戏；显示时能点行 |
| 19c | `src/app/input/touch.rs`、`handler.rs`、`sidebar_projection.rs`/`gadget_input.rs` | 建造槽可能超过屏幕高度；wheel 是全局的，触摸双指拖动又会平移 | 用 `SidebarView` + `sidebar_frame()` 判定起点是否在建造槽；双指拖动按一行高累积，调用 `sidebar_scroll_command` | 1280 宽档能滚到最后一排；起点在战术区仍平移；到顶/到底不越界 |
| 19d | `src/app/input/ime.rs`、`shell_saved_games.rs`、`shell_saved_seeds.rs`、`shell_skirmish.rs`、`ui/skirmish_shell/state/player_name.rs` | 存档名/玩家名/种子名需要文本输入，会弹键盘 | iOS 自动命名（任务名+两位年份的本地时间到秒；玩家名/种子名固定生成）；禁用 focus/IME；Save 框只读 | 全流程无 `set_ime_allowed(true)`；保存/进入 skirmish 成功；文件名合法、同秒不覆盖 |
| 19e | 新增 `ios/input_bridge.swift`、`src/app/ios/external_input.rs`；`[patch.crates-io]` winit 0.30.13，`handle_touches` 过滤 `UITouchType::IndirectPointer` | 外接键鼠在 winit iOS 没有事件；鼠标会被当成 Touch | GameController `GCKeyboard`/`GCMouse` → C ABI → 合成 winit 事件；隐藏系统指针；键盘 repeat；winit 只做“开关 + 过滤间接指针” | 鼠标不再产生 Touch；手指仍正常；Esc/编组/Ctrl+左键/右键/滚轮/边缘滚屏/框选与桌面一致 |

### 3.3 P2：Phase 4/5

| # | 文件 | 问题 | 改动 |
|---|---|---|---|
| 20 | 新增 `src/app/ios/staging.rs` | 启动器在 `Run/` 做 mod/任务 staging；iOS 不能 | 容器内 staging：base symlink + mod 文件 + 任务目录 + patched map；或给 `AssetManager` 加 overlay roots |
| 21 | `src/assets/mix_archive.rs` | 已 mmap，但无主动换出 | `Mmap::advise(Advice::DontNeed)`；`AssetManager` 提供 release |
| 22 | `src/assets/asset_manager.rs` | `mix_file_cache` 无上限、进程级 sticky | 预算/LRU 或任务退出时清理；保留 native sticky 语义的边界要写清 |
| 23 | `src/render/unit_atlas.rs` | 8192² R8 页 + `rendered_cache` 保留每张 sprite 像素 | 上传后丢弃 `pixels`；按预算缩小页；`try_reserve` |
| 24 | `src/render/tile_atlas.rs` | `max_texture_dim` 取设备上限（A14 16384），RGBA+depth | iOS 限制 4096/8192；分页；预算检查 |
| 25 | `src/render/overlay_atlas.rs` | RGBA 图集按设备上限 | 同上 |
| 26 | `src/render/sprite_atlas.rs` | R8 页 + `growth_indices` | 页预算；必要时丢 growth 源纹理 |
| 27 | `src/render/sidebar_cameo_atlas.rs` | 图集按设备上限 | 预算/裁剪 |
| 28 | `src/render/upscale_pass.rs`、`app/frame.rs` | 只按 zoom 缩放 | 增加 iOS 固定 1920/1280 宽源目标 + 等比最终 pass（高随屏幕比例） |
| 29 | `src/app/present_cap.rs` | 全局 60/失焦 15 | 菜单 30、游戏 60；热节流只降渲染 |
| 30 | 新增 `src/app/ios/memory.rs` | 无预算 | `os_proc_available_memory` + `phys_footprint`；软 1.2 GB/硬 1.5 GB；降级顺序 |
| 31 | `src/app/shell_wol`、`lan_service`、`cncnet`、`net` | 多人/CnCNet 依赖 | iOS 砍掉；隐藏入口；后续可 feature 关 |

---

## 4. 关键专题

### 4.1 winit iOS 生命周期与 URL

**冷启动：**

1. `main.m` 调 `vera_ios_main()`。
2. Rust 建 `EventLoop`，`run_with_loop` → winit `run()` → `UIApplicationMain(None, None)`。
3. main xib 把 `VERAAppDelegate` 设为 `UIApplication.delegate`。
4. `didFinishLaunchingWithOptions` 读 `UIApplicationLaunchOptionsURLKey`，调用 Rust `vera_ios_enqueue_url(url)`。
5. winit 的 `UIApplicationDidFinishLaunchingNotification` observer 触发 `resumed()`；`App` 初始化窗口/GPU/外壳。
6. `about_to_wait` 第一次 drain URL 队列，分发动作。

**热启动：**

`application:openURL:options:` → `vera_ios_enqueue_url` → 设置一个 `EventLoopProxy<()>` 的 wake（或 `DispatchQueue.main.async`）→ `App::user_event`/`about_to_wait` drain。

**注意：**

- `VERAAppDelegate` 不能实现 `application(_:configurationForConnecting:options:)` 返回 scene delegate，否则 `openURL` 可能走 scene 回调；单窗口游戏直接**不要** `UIApplicationSceneManifest`。
- `didFinishLaunching` 时 Rust 的 `App` 还不存在；队列必须是静态的，不能直接调 `App`。
- URL 只入队一次。冷启动时 `openURL` 可能不会再被调用；不要同时从两处重复分发。
- 返回启动器用 `UIApplication.shared.open(reunionlite://result?...)`；iOS 可能弹“是否打开”，可接受。

### 4.2 触摸/手势现状

`src/app/input/touch.rs` 已经做了很多：

- 单指：先移动 cursor；短按合成左键；拖动超过 15 logical px 合成“按住左键从原点拖”的框选；长按 400 ms 合成右键（RA2 的取消/上下文）。
- 双指：`Gesture::Pan`，按 centroid 位移输出 `pan`，handler 除以 zoom 后移动相机（grab style，地图跟手）。
- 第三指当前被 mapper 忽略；新增 3 指 arbiter 先接住它（用于 Esc），不进入 box/pan 状态机；重复触点去重；窗口失焦 `reset()`。
- 只在非 Linux 调用（`handler.rs:643`），所以 iOS 会走这条路径。

缺口：

- **捏合缩放**：`handler.rs` 把 `PinchGesture` 放在忽略列表（805/859/940 行）。可以：
  - 方案 A（推荐）：在 `TouchMouseMapper` 里对双指距离做比例，输出 `zoom` delta；与现有 pan 同一状态机，不会双倍。
  - 方案 B：`recognize_pinch_gesture(true)` + handler 处理 `PinchGesture`；同时让 mapper 在 pinch 开始时忽略双指 pan。否则 pan 会叠加。
- **边缘滚屏不做**：iPad 上双指拖动就是唯一的地图平移方式；`camera.rs` 的鼠标边缘滚屏保留给桌面，不接触摸。
- **强制攻击**：长按已经是右键（取消/上下文）。改为按目标区分：长按敌方 → 合成 Ctrl+左键；长按空地/己方 → 右键。不新增按钮。
- **Esc/暂停**：无键盘，必须原生按钮。
- **编队**：原版底部命令条/侧栏负责；不新增原生编队面板。

**触摸 UI 原则：零持久覆盖层（规划）**

![iPad 触摸界面示意（说明全部在画面外）](mockups/ipad-ui-with-legend.png)

- 原版底部命令条、侧栏、雷达、编组/建造/命令**全部保留**；不新增左侧栏、编队面板、强制攻击按钮。
- VERA 只把触点翻译成鼠标/键盘/相机；系统级动作只有 **暂停/Esc（三指轻点）**、**训练器（双指双击）** 和 **键盘（文本框自动唤起）**。
- 训练器面板是 debug 构建的引擎 UI；**双指双击**切换显示/隐藏，iOS 默认隐藏；面板显示时触摸优先命中它。
- 首次手势提示放在启动器里（或一次性卡片），不常驻游戏画面。
- 图中的编号/标签只用于解释，实际产品不显示这些标注。

**手势映射（建议默认）：**

| 输入 | 行为 |
|---|---|
| 单指点按 | 左键：选择/确认/建造 |
| 单指拖动 | 框选；起点在单位上时是拖动指令 |
| 双指拖动（战术区） | 地图平移（grab，跟手，无惯性） |
| 双指拖动（侧栏建造槽） | 滚动建造槽；方向与手指一致 |
| 双指捏合 | 以双指中点为锚缩放 |
| 三指轻点 | 暂停/Esc（三指 <250ms、总位移 <10pt；第三指落下取消双指手势） |
| 双指双击 | 显示/隐藏训练器栏（两次都 <200ms、位移 <8pt；第一次不动作） |
| 长按敌方 | 强制攻击（合成 Ctrl+左键） |
| 长按空地/己方 | 右键：移动/取消/上下文 |
| 双击（可选） | 同类型全选 |

**冲突处理：**

- 长按 400ms 先做目标命中：敌方 → 强制攻击；否则 → 右键。用触点环反馈（白=普通，红=强制），但这是临时反馈，不是常驻按钮。
- 三指轻点：第三指落下时取消当前双指 pan/捏合，三指都抬起且总位移 <10pt、时长 <250ms 才发 Esc；第三指移动则取消。
- 第二指落下 → 取消当前框选/拖动，转入双指平移/捏合；抬起剩下一指不补点击。
- 双指双击：两次双指轻点都 <200ms、位移 <8pt；第一次不动作，第二次切换训练器；与双指拖动/捏合互斥。
- 双指单点不绑定动作；避免和 pan 起手混淆，也避免误触。
- 触摸取消、切后台、系统手势打断 → 释放所有合成按键并 `reset()`，避免“按住左键”卡住。
- 菜单/列表：没有覆盖层；单指拖动走列表滚动，三指轻点 = 返回/暂停，长按/双指缩放在菜单里禁用。
- 侧栏/雷达/底部命令条不覆盖；编队、建造、命令全部走原版 UI。

**建造槽溢出：**

- 侧栏的建造槽在大列表/小屏（尤其 1280 宽档）会超过可视高度；桌面用滚轮，iPad 用双指拖动。
- 双指拖动**起点在建造槽矩形内** → 滚动建造槽；起点在战术区 → 地图平移。不能全局都滚，否则和双指 pan 冲突。
- 命中矩形来自 `SidebarView`：用 `panel_rect` 的 x/w + `layout.cameo_grid_top..cameo_grid_bottom` 构造 sidebar 空间矩形，再用 `state.sidebar_frame().rect_to_frame()` 映射到 match frame；触摸先走现有 window→frame 的 zoom/upscale 逆变换（和 `gadget_input`/`tooltips` 同一套），不要自己用屏幕坐标或硬编码“右侧 25%”。
- 滚动语义：累积垂直位移，每累积 **一行高** 发一行；一行 = 50 source px × `screen_w/render_w`（High≈61 physical px，Low≈92 physical px）。手指上移 → `SidebarDown`（看下面的条目），下移 → `SidebarUp`；调用现有 `sidebar_scroll_command`，不合成 wheel、不移动 cursor。到顶/到底由 `queue_scroll` 自己 clamp。
- 手势开始后不切换目标：即使手指拖出侧栏，仍保持滚动，直到抬手；取消/切后台重置累积。
- 原版上下滚动按钮保留；双指滚动是附加路径。`SidebarUp/Down` 的 native 语义不变（一次一行，`PendingScroll` 下一帧生效）。
- 这条会影响 Phase 2 的“最小可玩”：建造槽必须能滚，否则 1280 宽档下后半排建筑点不到。

**三指点击支持吗？** 支持。iOS 的 `WinitView` 设置了 `multipleTouchEnabled`，每个 `UITouch` 都会变成 `WindowEvent::Touch`；winit 不限制手指数。现有 `TouchMouseMapper` 只跟踪 2 指（`MAX_FINGERS=2`），需要在其前面加一个 3 指 arbiter：第三指落下时取消双指手势，三指轻点发 Esc。风险是 iPadOS 在文本编辑上下文里把三指轻点用于撤销/重做菜单，所以键盘/IME 激活时禁用 Esc 手势；Phase 1 真机确认。

**外接键鼠（必须与 Mac/PC 一致）：**

- 上游 winit 0.30.13 的 iOS 后端**没有硬件键盘 keyCode，也没有鼠标移动/按键/滚轮事件**：它只实现 `UIKeyInput` 文本输入和 `Touch`。所以外接键鼠不能靠现有 winit 路径“自动生效”。
- 推荐用 **GameController.framework** 做独立输入桥：
  - `GCKeyboard.coalesced?.keyboardInput.keyChangedHandler` → `KeyCode`/修饰键/按下抬起；
  - `GCMouse.current?.mouseInput` → 相对位移、左/右/中键、`scroll`（`GCDeviceCursor`）；
  - 通过 C ABI 把事件送进 Rust，再合成与 winit 相同的 `KeyboardInput`/`CursorMoved`/`MouseInput`/`MouseWheel`，走 `App::window_event` 同一条路径，不复制第二套游戏逻辑。
- **键盘映射**：字母、数字、F1–F12、方向键、Home/End/PageUp/PageDown、Insert/Delete/Backspace/Enter/Esc/Tab/Space、小键盘、Ctrl/Alt/Shift/Cmd。按住方向键/退格等需要 repeat 的，由 Rust 的 held-key 计时器补发；GameController 只给边沿。
- **trainer 切换**：外接键盘给一个固定调试组合 **Ctrl+Alt+T**（与双指双击等价；避开 retail 的 F9/Shift+T 等绑定）；这是 VERA 自有功能，PC 版没有对应原生快捷键。
- **鼠标**：相对位移维护一个虚拟光标，clamp 到窗口；左键选择/框选/建造，右键移动/取消，中键按原版；滚轮走 `MouseScrollDelta::LineDelta`，和桌面一样滚侧栏/建造槽。**桌面鼠标边缘滚屏保留**，外接鼠标把光标推到边缘即可；触摸不触发边缘滚屏。
- **系统指针**：用 `UIPointerInteraction` 在 window 上返回 `UIPointerStyle.hidden`，隐藏系统箭头，保留 VERA 自己画的 `mouse.shp`；否则系统箭头和游戏光标会重叠。参考 osu! 的 iPadOS 实现：注册在 `UIWindow` 上比注册在 game view 上更稳定。
- **连接/断开**：监听 `GCKeyboardDidConnect/DidDisconnect`、`GCMouseDidConnect/DidDisconnect`；断开、切后台、失焦时释放所有合成键/鼠标按钮，避免卡住 Ctrl 或左键。
- **触摸/鼠标仲裁（已决定：改 winit）**：iPadOS 会把间接指针（鼠标/触控板）也作为 `UITouch` 送进 `touchesBegan`。**采用 winit 小补丁，在 `handle_touches` 里过滤 `UITouchType::IndirectPointer`**，从源头不让鼠标变成手指；不做 Rust 侧“靠 external_mouse_active 猜测”的方案。
  - 补丁位置：winit `src/platform_impl/ios/view.rs` 的 `handle_touches`，遍历 `touches` 时先 `if touch.r#type() == UITouchType::IndirectPointer { continue; }`。
  - 这样鼠标/触控板只走 GameController 桥的合成 `CursorMoved`/`MouseInput`/`MouseWheel`，手指仍走原始 `Touch`；两者不会互相污染。
  - 过滤要**带开关**：补丁额外暴露 `winit::platform::ios::set_filter_indirect_pointer(bool)`，默认 `false`；Swift 在 `GCMouse` 连接时设 `true`、断开时设 `false`。这样如果某个触控板/第三方设备没有被 `GCMouse` 识别，间接指针仍能按触摸路径工作，不会直接变砖。
  - winit 用 `[patch.crates-io]` 指向本地 fork，版本钉死 0.30.13；补丁只做“开关 + 过滤”两处，保持可 rebase。
  - 启动时记录 `GCMouse.current == nil`；如果设备已连接但 GameController 没拿到，保持过滤关闭并提示“外接鼠标未识别”，不静默失效。
- **外接键盘不改变“无键盘输入”**：它只用于热键/编组/暂停，不打开任何文本框；存档名/玩家名/种子名仍自动生成。
- **与触摸共存**：外接鼠标连接时，手指触摸仍走 TouchMouseMapper；鼠标事件走独立合成路径。不要因为插了鼠标就禁用触摸。
- **iOS 限制**：Cmd+Tab/Cmd+Q 等系统保留组合会被 iPadOS 先吃掉，游戏无法拦截；游戏自己的 Esc、数字键、Ctrl/Alt、方向键、F 键应全部可用。需要 Phase 5 真机逐项验证。

**运行时视觉层清单：**

| 层 | 是否常驻 | 说明 |
|---|---|---|
| 原版游戏 UI | 是 | 侧栏、雷达、底栏、编组/建造/命令；不重写、不覆盖 |
| 原生覆盖层 | **否** | 没有常驻按钮/栏/编队面板；系统动作只走多指手势 |
| trainer bar | **否（默认隐藏）** | debug 构建的引擎 UI；双指双击显隐；显示时会临时遮住左侧战术区 |
| 框选矩形 | 仅手势中 | 原版框选行为，抬手即消失 |
| 强制攻击触点环 | 仅手势中 | VERA 新增的短暂反馈；如果要求“零新增视觉”，可以去掉，只保留 Ctrl+左键结果 |
| 首次手势提示 | 否 | 放在启动器里，不覆盖游戏画面 |

所以正常游玩时，**除了原版 UI 和临时 trainer bar，没有常驻视觉干扰**。示意图上的编号/文字/圆环是说明层，不是运行时会画的东西。

### 4.3 窗口/分辨率/safe area

现状：

- `initialize.rs` 用 `LogicalSize` 请求窗口；iOS 会忽略，窗口就是屏幕。
- `with_min_inner_size(640×480)` 在 iOS 是 no-op。
- `window.set_cursor_visible(false)` no-op。
- `window.set_outer_position(...)` 在 iOS 会改 `UIWindow.bounds.origin`；**必须跳过**。
- `set_fullscreen(None)` 被忽略；`fullscreen()` 基本恒为 `Some`；Options 全屏开关应隐藏。
- `Window::inner_size()` 返回 safe-area 尺寸，surface 配置可能小于屏幕。

Phase 1 验收必须记录：

- `window.inner_size()`、`window.scale_factor()`、`window.outer_size()`、safe-area insets；
- `gpu.config.width/height`、swapchain texture size；
- 实际画面是否铺满、是否被裁切；
- 横屏锁定、home indicator 隐藏、旋转事件。

如果 safe-area 导致 drawable 尺寸不一致，优先：
1. `set_scale_factor` 保持原生 Retina；
2. 用 `UIView` 的 bounds 而不是 safe area 配 surface（需要 winit 补丁或自定义 host）；
3. 最后才考虑 wgpu-in-app 的自定义 `CAMetalLayer` host。

**目标分辨率（按你的修正：横向 1920/1280，纵向按屏幕比例）**：

- 不是 16:9 的“1080p/720p”。只固定**横向**：High = **1920 宽**，Low = **1280 宽**；纵向 `H = round(W × drawable_h / drawable_w)`。
- iPad Air 4 横屏 drawable 2360×1640（59:41）时：High ≈ **1920×1334**，Low ≈ **1280×889**。不要把 1334/889 写死；换设备/Stage Manager/安全区变化时按当前 drawable 比例重算。
- 离屏目标与屏幕**同比例**，最终 pass 等比放大到 2360×1640，**没有 letterbox**；scale = screen_w / render_w（High ≈1.229，Low ≈1.844）。
- **原生层原则上不常驻**；只允许一次性的手势提示或临时系统菜单，按屏幕 1:1 绘制，不参与游戏层缩放。
- **触摸坐标映射**：`game_x = screen_x × (render_w / drawable_w)`，`game_y = screen_y × (render_h / drawable_h)`；没有黑边偏移。若最终 pass 有 1px 取整，用实际 scale/offset 矩阵，不要用理论值。覆盖层按钮用屏幕坐标，不经过这个变换。
- 菜单/加载/过场也走同一档位；1920 宽文字更清楚，1280 宽用于低功耗、热节流或内存压力。
- 档位在帧边界切换：重建离屏 color/depth + final pass，不改变模拟 tick；切换时不要丢掉当前帧的输入状态。
- 现有 `UpscalePass` 是“按 zoom 的源目标 + 放大”，可以复用其 `ScaledSurface`/最终 pass，但需要一个不依赖 UI zoom 的 iOS 固定源目标。Phase 1 先按原生尺寸验证 surface/60 fps；Phase 2 再接 1920/1280 宽。

### 4.4 文件系统、导入、mod staging

**iOS 沙盒：**

- App 容器可写：`Documents/`、`Library/Application Support/`、`tmp/`。
- `HOME` 指向容器，但 cwd 不是可写目录；`app_bundle::enter_data_folder()` 在 iOS 返回 false。
- 日志/`config.toml`/`VERA.INI`/存档都应在 `Documents/VERA20k`（或 `Library/Application Support/VERA20k`）。
- 游戏素材放 `Documents/VERA20k/Game`；开启 `UIFileSharingEnabled` + `LSSupportsOpeningDocumentsInPlace`，用户可用 Finder/Files 拷入；大文件建议排除 iCloud 备份。

**mod/任务 staging 的现状（启动器）：**

- `reunion-lite/src/core/launch.cpp`：`LoadModRegistry` 读 `Mod&AI/Mod&AI*.ini`；`BuildLaunchPlan` 解析 `DefaultMod`/`ModList`/`FilePath`；`CollectFiles` 递归收集 mod 和任务目录的松散文件（`.map` 除外；`.csf` 单独处理），并生成 `spawn.ini`（`Game=` mod 路径、`Mission=` 任务目录、`Scenario=` 场景、`GameSpeed=6-ui`）。
- `reunion-lite/src/platform/mac/runprep.cpp`：把 base 文件、mod 文件、任务文件、CSF、地图、Ares/Phobos/TX/透明迷雾全部 hardlink/copy 进 `Run/`；地图按 `INI/MapCode/*`、资金、双向单位表打补丁；`PrepareSaves` 做按任务包隔离的存档。
- VERA 的 `spawn` 解析器只使用 `Scenario`/`ScenarioDirectory`/`CampaignID` 等；**不解析 `Game=`/`Mission=` 作为搜索根**，它读的是 `ra2_dir` 和进程级 `AssetManager`。

**iPad 方案（建议）：**

1. VERA 新增 `MissionStaging`：在 `Library/Caches/VERA20k/staging/<mission-uid>/` 建目录。
2. 用 symlink 指向 base 的 `ra2.mix`/`ra2md.mix`/`language.mix`/`expandmd01.mix`/`movmd03.mix` 等；symlink 指向 mod 目录里的文件；任务目录里的 `.map`/`.mix`/`.csf` 也 symlink。
3. 需要打补丁的地图（资金/难度/数值修复/双向单位表）只能复制到 staging；这是小文件。
4. `AssetManager::new(staging_dir)`；`IniRoots::Custom` 指向 mod 的 `rulesmd.ini`/`artmd.ini`/`aimd.ini`（如果存在）。
5. 退出任务时删除 staging 目录和该任务的 atlas/纹理；base symlink 不动。
6. 如果 symlink 在 iOS 容器/`mmap` 下有问题，退化为 copy（首次导入时一次性复制 mod/任务，之后只建 staging 索引）。

**注意：** VERA 的 `IniRootConfig` 的 `custom` 只接受三个 `basename`，不接受目录；staging 目录必须把这些文件放在根，或扩展 `IniRoots` 支持相对路径。Phase 4 要先做这个决定。

### 4.5 内存（重点）

#### 4.5.1 当前主要占用者

| 所有者 | 现状 | iPad 风险 |
|---|---|---|
| `unit_atlas` | `GROWTH_PAGE_SIZE=8192`，R8 一张 64 MB；`rendered_cache` 还保留每张 sprite 的 `Vec<u8>` 调色板像素（约再一份） | 2–3 个载具类型就可能 128 MB+；多页叠加 |
| `tile_atlas` | `plan_initial_shelves(max_dim=device limit)`，A14 上限 16384；RGBA + R8 depth | 单页 16384² RGBA = 1 GB，直接爆 |
| `overlay_atlas` | 按设备上限的 RGBA + source_indices | 同上 |
| `sprite_atlas` | R8 页，growth 4096，`growth_indices` 另存源纹理 | 多页 16–64 MB；可接受但需上限 |
| `sidebar_cameo_atlas` | 按设备上限 RGBA | 侧栏图集可能 64 MB+ |
| `mix_file_cache` | `HashMap<i32, MixFileLoad>` 进程级，永不淘汰 | 载入的 SHP/TMP/PAL/INI 全部驻留；任务包越大越危险 |
| `AssetManager.loose_files` | 启动时对根目录文件做 owned snapshot | mod 多时叠加 |
| 渲染目标 | 窗口尺寸 RGBA 多个（shell/loading/upscale/depth） | 2360×1640 每张 15.5 MB；1920×1334 约 10.2 MB，1280×889 约 4.6 MB（每张） |
| 存档/地图 | `Vec<u8>` 读入 | 单张大地图/存档可达几十 MB |

#### 4.5.2 与需求“asset id → texture LRU”的差距

VERA 的绘制不是“每个 asset 一张 texture”，而是：
- 单位 VXL → 预渲染到 unit atlas 页；
- SHP → sprite atlas 的 R8 调色板索引页；
- TMP → tile atlas（RGBA + depth）；
- overlay/sidebar → 各自图集。

所以“asset id → texture LRU”不能直接落在现有 draw path 上。**推荐的等价实现：**

1. **atlas/page 级预算**：每个 atlas 页注册 `estimated_bytes`；超过软上限时，按“非当前场景 > 非可见页 > growth 页”的顺序丢弃，重画时从 MIX/VXL 重建。
2. **场景级释放**：已经有的 `loading/pump.rs:1434` 在下次 loading 前丢 `sprite_atlas`/`unit_atlas`；补上“退回主菜单/任务失败/退出”路径，确保 tile/overlay/cameo 也释放。
3. **CPU 像素副本**：`unit_atlas::CachedUnitSprite.pixels` 在上传后清空（改 `pixels: Vec<u8>` 为 `None` 或 `Arc` 可丢）；`rendered_cache` 只保留 key/placement。
4. **尺寸上限**：iOS 上 `max_texture_dimension_2d` 主动 clamp 到 4096/8192，不要用 A14 的 16384；tile atlas 分页，不要单页 16K。
5. **madvise**：`MixData::Mapped` 上 `Mmap::advise(Advice::DontNeed)`；任务退出/内存警告时调用。文件页可重新缺页，不会丢数据。
6. **分配前预算**：atlas 构建的 `vec![0; w*h*4]` 先检查预算；大 Vec 用 `try_reserve`，失败走“降级到小图集/不预加载”，而不是让 Rust abort。
7. **内存监控**：Swift 侧读 `task_info(TASK_VM_INFO).phys_footprint` 和 `os_proc_available_memory()`，每秒/内存警告时回调 Rust；软 1.2 GB 开始降级，硬 1.5 GB 强降级（丢 atlas/停预加载/降分辨率），但**不降模拟**。

**结论：** 需求里的“per-asset LRU”在当前架构下等于 renderer 重写；Phase 5 应先做 atlas/page 预算 + 丢弃 CPU 副本 + 尺寸上限 + madvise，这些能把峰值压下来，且不改变绘制语义。若 profiling 仍超 1.5 GB，再考虑 per-asset texture cache。

### 4.6 存档 / carry-over / TMP 回退 / trainer

**carry-over：**

- `src/sim/campaign_carry_over.rs`：50 个 global、金钱、倒计时、难度、stage，`serde` 可序列化；`save_campaign_carry_over`/`restore_campaign_carry_over` 是唯一 owner。
- `match_bootstrap` 在胜利/重开/失败重试/round 过渡中传递；`loading/transitions.rs:735/760` 恢复；`scenario_session` 的 `restart_carry_over` 进快照。
- **iOS 不需要改逻辑**；Phase 4 用 20–30 个任务包做基线，重点验证中文路径、mod `rulesmd.ini`、`aimd.ini`、跨关 global 50 个全量、金钱/倒计时/难度/stage。

**中局存档：**

- `persistence` 已有原子写（`.tmp` + rename）和 repository；iOS 只需确保 `settings_dir` 可写、文件保护级别允许后台读、路径不依赖 cwd。
- 后台保存：`applicationDidEnterBackground` 时若正在保存，申请 `beginBackgroundTask`；Phase 5。

**saved TMP variant 回退：**

- 修复提交 `1f1bfb2` 已在 HEAD 的祖先链：`src/map/resolved_terrain/saved_terrain.rs` + `recalc_catalog.rs`，保存的 variant 越界时回退到该 tile 最后注册的 TMP。
- iOS 改动不能碰这条路径；Phase 4 用“存档后删除/替换某个 TMP 变体”做回归。

**无键盘输入（iOS）：**

- 目标：**游戏内永远不调用 `set_ime_allowed`，不弹软键盘**；所有原来需要输入的地方都自动生成。
- **游戏存档名**：`{任务名} YY-MM-DD HH-MM-SS`（本地时间，秒级；年份两位）。例如 `盟军第一关 26-11-11 14-10-26`。Save 对话框只显示只读预览，不再有 `EmptyDescription`；文件名用现有 `sanitize_save_name`，任务名截到约 44 字符，总长 ≤64；同一秒/同一 tick 冲突加 `_2`/`_3`。
- **Skirmish 玩家名**：自动生成，例如 `指挥官`（英文 `Commander`），只读；不 focus、不接受文本。
- **Saved Seed 名**：同样自动 `种子 YY-MM-DD HH-MM-SS`；只读。
- **Chat / 在线 / 多人**：iOS 砍掉，不创建 IME target；`ime::sync` 的 iOS 分支强制 `allowed=false`。
- **热键设置键盘对话框**：iOS 隐藏/禁用；它不产生文本，但也没有必要暴露。
- **输入状态**：`description_edit.focused`、`player_name_edit.focused` 在 iOS 永不置 true；`saved_file_input::key` 忽略 `text`；`set_ime_allowed` 只在桌面调用。
- **验证**：遍历所有输入区域点击，确认 `set_ime_allowed` 从未为 true、没有 `WindowEvent::Ime`；保存/进入 skirmish 均成功。

> 启动器的搜索框仍会用系统键盘；那是独立 App 的正常输入，不是游戏覆盖层。如果你要求启动器也零键盘，可以把搜索改成阵营/任务包/难度筛选。

**trainer：**

- `debug-tools` feature 保留；`app/debug_tools.rs` 的 9 行面板现在在 InGame 始终绘制（`frame.rs:1392`），触摸命中在 `handler.rs:911`。
- iOS 改为 **默认隐藏**，`trainer_panel_visible: bool` 控制：双指双击切换；`frame.rs` 只在 visible 时 `encode_trainer`，`handler.rs:911` 只在 visible 时命中。
- iOS 必须有办法进入 InGame（Phase 2 后）；面板显示时点击坐标仍经过 `tactical_zoom` 的 origin/scale 映射。
- `debug-tools` 同时启用 core telemetry；**不要**启用 client `telemetry-dashboard`，避免 localhost TCP。

### 4.7 网络 / 更新 / 对话框 / Command

实际计数（不是 37；文本匹配会混入同名类型）：

```text
客户端 src/app + src/render + src/ui + src/assets + src/util：18 处真正的 `std::process::Command`（文本匹配 22，其中 4 个是 `RetryingCommand::new` 同名误报）
其中：
  updater/install.rs        9
  web_link.rs               1
  map_picture/pictures.rs   1
  app_bundle.rs             4（仅 Linux zenity/kdialog）
  system_dialog.rs          2（仅 Linux）
  frame_pacer.rs            1（仅测试）
  src/bin/map-tool.rs       7（独立工具，不进 App）
```

真正会进入 iOS 交互路径的只有 **updater 9 + web_link 1 + map_picture 1**；Linux 对话框在 `cfg(target_os="linux")`，测试 spawn 不在 release。处理：

- updater：`#[cfg(not(target_os = "ios"))]` 整个模块 + `about_to_wait` 调用；同时可去掉 `ring`/`ureq`/`rustls` 的 iOS 编译（需要把网络模块一起 gate，Phase 3 再做）。
- `web_link`：iOS 用 `UIApplication.openURL` 或禁用。
- `map_picture`：iOS 默认关闭 HD 预览，不 spawn；后续进程内渲染。
- `system_dialog`：iOS 用 UIKit alert；panic 在非主线程时只写日志。
- telemetry：默认 `telemetry-dashboard` 不开；`debug-tools` 只开 core telemetry，不开 localhost server。
- 多人/CnCNet：可先保留编译但隐藏入口；Phase 4 再 feature 砍。

### 4.8 启动器 / 任务清单（B′：VERA 离线扫描一次，导出文件，启动器导入）

按你的修正，最终方案改成 **B′**。先明确职责边界：**这确实是把启动器的一部分“无 UI 的准备工作”搬进 VERA，而不是把启动器 UI 搬进 VERA。**

- **留在启动器（SwiftUI，纯 UI）**：任务浏览/搜索/收藏、选项面板、导入 `missions.vmc`、拼 `vera20k://<uuid>`、显示结果。启动器不读游戏目录、不 staging、不碰存档。
- **搬进 VERA（无 UI 的启动准备）**：`Maps/CP` 扫描与 `MissionIndex`、UUID→任务解析、mod 默认值/白名单、base/mod/mission/CSF/AIMD staging、地图补丁（资金/难度/Auto Repair/自定义规则/双向单位表）、按任务包隔离存档、`CampaignSpawn`/carry-over 启动。
- **不搬**：启动器窗口、列表、筛选、收藏、设置页。
- 这段逻辑对应 ReunionLite 的 `BuildLaunchPlan` + `PrepareRun` + `PrepareSaves`（C++），iPad 上改成 Rust 的“headless launch service”；可以单测/CLI 验证，不需要任何新 UI。代价是它不是一个“顺手挪过去”的小函数，而是 Phase 3/4 的一个真实子系统（扫描、staging、存档隔离、地图修补）。

方案 B′ 的流程：

- VERA 离线扫描一次任务包，建立 `MissionIndex`；
- VERA 导出**任务清单配置文件**（高效、版本化）；
- 启动器**导入**这个文件，运行时持有 `UUID → 展示信息` 表；
- 任务清单变化时只重新导出/导入一次，**不重新编译启动器**；
- 仍然保持“每个任务一个 UUID”，但不把 3000 条硬编码进启动器。

这比 B 少了一次启动器构建，也避免了 Swift 编译器处理 3000 个字面量；代价是启动器要多一个“导入任务清单”的入口和解析器（一次性代码，不是每次任务包变化都改代码）。

#### 为什么 VERA 仍需要 MissionIndex

UUID 必须由 VERA 解析成实际的 `Scenario + Mission 目录 + Mod + Side/Difficulty`。VERA 现在没有 3000 条自定义任务包的扫描器：

- [src/rules/campaigns.rs](vera20k/src/rules/campaigns.rs) 只读零售 `BATTLEMD` 的 `[Battles]`，不是 `Maps/CP/Battle*.ini`。
- [src/app/scenario_catalog.rs](vera20k/src/app/scenario_catalog.rs) 是遭遇战地图目录，不是战役任务包。
- 真正的扫描在 [reunion-lite/src/core/campaign.cpp](reunion-lite/src/core/campaign.cpp) 的 `ScanCampaigns`：`Maps/CP` → `MissionPack`/`Battles` → `Mission`（packId/packName/section/name/scenario/path/modList/defaultMod/side/difficulty/sourceFile/sideValue/ares/phobos/tx/buildOffAlly/yr/other/enabled/alwaysNormal）。
- VERA 的 `CampaignSpawn` 已能接 `scenario`、`scenario_directory`、`side`、`difficulty`、`build_off_ally`，走 `prepare_campaign_startup_at_index(catalog, 0, ...)`；缺的是 UUID→这些字段的目录。

所以 Phase 3 前置：把 `ScanCampaigns` 的语义移植成 Rust `MissionIndex`（只读元数据，不导入资产），缓存到 `Library/Caches/VERA20k/missions.cache`，按 `Maps/CP` 的 name/size/mtime 指纹失效。约 3400 条、每条约几百字节，**索引本身只有几 MB**；这不是全量资产导入，也不是把 1.5 GB 素材搬进内存。

#### UUID

固定一个 UUIDv5 命名空间（发布后永不修改），name 用规范化任务键：

```text
mission_key_v1 = "mission-v1|" + normalize(source_file) + "|" + section
normalize(path) = 反斜杠→斜杠、去掉 "./"、ASCII 小写
uuid = UUIDv5(namespace, mission_key_v1)
```

- `source_file` 是 `Maps/CP/Battle*.ini` 的相对路径，不含容器绝对路径；iPad/Mac 路径不同也不会改变 UUID。
- `section` 用 INI 原始 section 名（大小写敏感）；同一 `source_file|section` 重复时导出失败并报告，不静默取第一条。
- 标题/任务包/阵营/难度可以改，UUID 不变；只有增删任务或改 `source_file`/`section` 才需要重导任务清单。
- 不要用 `index`（`[Battles]` 内序号）做 UUID：插入/排序会漂移。

#### 导出文件：`missions.vmc`

推荐一个**无第三方依赖的版本化二进制**，3000 条约 200–400 KB、解析毫秒级。如果你的时间更紧，用 JSON + gzip 也够（3000 条约 0.5–1 MB），但启动器要能解 gzip。

`VMC1` 布局（小端）：

```text
magic          4   "VMC1"
version        u16 = 1
header_len     u16
fingerprint    32  SHA-256（规范化记录）
count          u32
string_count   u32
strings        [u32 len + UTF-8 bytes] * string_count
records        count * {
                 uuid[16]
                 title_idx u32
                 pack_idx u32
                 side_idx u16
                 difficulty_idx u16
                 mods_idx u32        # 逗号分隔的 mod 白名单
                 flags u32           # ares/phobos/tx/build_off_ally/yr/other
               }
```

- 字符串表去重 pack/side/difficulty/mods，避免 3000 份重复文本。
- 记录里**不包含 scenario/path**：启动器不需要、也不应该持有路径；VERA 的 `MissionIndex` 才是权威。
- 文件头带 `fingerprint`；启动器显示 `count/version/导出时间`，并在 URL 里带短指纹（可选），VERA 不匹配时返回 `catalog_mismatch`。
- 解析器必须校验 magic/version/count/索引边界/UTF-8，拒绝超大或畸形文件，不能 panic。

#### 启动器侧（一次性代码，不重编任务表）

- 设置/主界面加“导入任务清单”：`UIDocumentPickerViewController` 选 `missions.vmc` → 复制到 `Application Support/ReunionLite/` → 解析 → 写 `catalog.json` 元信息（fingerprint/count/date）。
- 任务列表/搜索/收藏走导入后的 `UUID → MissionAction` 字典；**不读 VERA 目录、不读存档**。
- 启动按钮：`UIApplication.shared.open(URL(string: "vera20k://\(uuid)?speed=\(nativeSpeed)&difficulty=\(difficulty)&mod=\(mod)")!)`。
- 系统动作（继续上次、导入任务清单、打开 VERA）用固定的小 UUID 表，硬编码在启动器里；任务 UUID 全部来自导入文件。
- 如果 VERA 返回 `unknown_action`/`catalog_mismatch`：提示“任务清单已过期，请从 VERA 重新导出并导入”，不要在启动器里猜路径。
- 启动器代码量增加的是“导入 + 解析 + 列表数据源”，不是 3000 条常量；任务包变化不需要改代码/重编。

#### VERA 侧

- `src/rules/mission_index.rs`（或 `app/mission_catalog.rs`）：Rust 版 `ScanCampaigns`，复用 `IniFile`、`file_system`、大小写不敏感路径解析；输出 `MissionIndex`。
- `MissionIndex::uuid_for(key)` / `by_uuid(uuid)`：UUIDv5；启动时建一次 HashMap（3000 条，O(1)）。
- 缓存：`Library/Caches/VERA20k/missions.cache`，按 `Maps/CP` 指纹失效；坏记录保留 `bad_reason`，不进入可启动清单。
- `src/bin/export-missions.rs` 或 `vera20k --export-missions <path>`：Mac 上生成 `missions.vmc`；iPad 上由 `export_missions` 动作写到 Documents 并弹 `UIActivityViewController`。
- `src/app/ios/actions.rs`：`launch_mission(uuid, speed, difficulty, mod)` → 查索引 → 校验参数 → `MissionStaging` → `CampaignSpawn` → `prepare_campaign_startup_at_index(catalog, 0, ...)`。
- 依赖：`uuid = { version = "1", features = ["v5"] }`（或复用现有 `sha1` 手写 UUIDv5；二选一，不要随机 UUID）。
- 启动路径：优先 `CampaignSpawn`，保留 carry-over；若该 mod 的 `BATTLEMD` 为空/无 campaign record，回退 `LoadingRequest::generic_map_load`（会失去跨关 carry-over，返回 `no_campaign_record` 警告）或直接拒绝。`PlayerAlwaysOnNormalDifficulty` 必须强制难度 1。

#### 生成/导入流程（任务包准静态）

1. 在 Mac 或 iPad 上让 VERA 指向完整游戏目录，执行 `vera20k --export-missions build/missions.vmc`；iPad 上用 `export_missions` 动作导出到 Files。
2. 把 `missions.vmc` 通过 Files/AirDrop 发给 iPad 上的启动器。
3. 启动器“导入任务清单” → 解析 → 列表刷新；**不重编启动器**。
4. 任务包增删/改 section 时重复 1–3；只改标题/难度时重导一次即可。VERA 不变。
5. 启动器保留上一份清单，导入失败不破坏旧表；显示 fingerprint/count/date 方便排查。

#### 代价与边界

- **VERA 增加任务扫描器 + 约 3400 条元数据索引**（几 MB），这是 B′ 的真实成本。
- 启动器增加一次性导入器/解析器；任务表是数据，不是代码，**不需要重构启动器**。
- 任务包准静态是 B′ 成立的前提；如果以后频繁加包，仍可继续用，只是多一次导出/导入。
- 无 App Group：文件通过 Files/DocumentPicker 传递；启动器不读 VERA 沙盒，VERA 不读启动器目录。
- 如果连“VERA 建索引”也不接受，就只能退回 C（启动器只打开 VERA，任务浏览在 VERA 内）；B′ 的 UUID 解析必须有索引。

---

## 5. 阶段 1 PoC 具体步骤与验收

### 5.1 目标 / 非目标

**目标：**

1. Rust `aarch64-apple-ios` staticlib 能在 Xcode app 中链接、启动。
2. winit iOS 创建窗口，wgpu Metal 清屏 + 画一个 sprite。
3. 触摸（点按、拖、双指 pan、pinch）有可见反馈。
4. 60 fps、切后台/回前台、锁屏、横屏、safe area 不崩。
5. 自定义 AppDelegate 收冷/热启动 URL，并调用 Rust 队列。
6. 内存警告能收到；RSS 可读。

**非目标：**

- 不进游戏、不加载 RA2 素材、不做启动器、不做 mod staging、不做完整动作表。
- 不在 PoC 阶段解决 1.2 GB 预算；只测量并记录基线。

### 5.2 前置

1. 安装 Xcode 26.x（iOS 26 SDK），`sudo xcode-select -s /Applications/Xcode.app/Contents/Developer`，`xcodebuild -runFirstLaunch`。
2. `rustup target add aarch64-apple-ios`（本机已装）。
3. iPad Air 4 升级 iPadOS 26，开启 Developer Mode，信任开发证书。
4. 确认 `xcodebuild -showsdks` 有 `iphoneos26.x`；`xcrun --sdk iphoneos --show-sdk-path` 成功。

### 5.3 新增文件/骨架

```
ios/
  Cargo.toml                     # vera20k-ios staticlib crate
  src/lib.rs                     # #[no_mangle] vera_ios_main / enqueue_url
  src/poc.rs                     # winit + GpuContext + clear/sprite
  VERA20K.xcodeproj/
  VERA20K/
    main.m                       # 调 vera_ios_main()
    VERAAppDelegate.swift        # @objc(VERAAppDelegate), URL 回调
    Bridging-Header.h            # vera_ios_main / vera_ios_enqueue_url
    Info.plist                   # CFBundleURLTypes(vera20k), NSMainNibFile=Main, 横屏, 文件共享
    Main.xib                     # File's Owner=UIApplication; AppDelegate 对象; delegate outlet
    Assets.xcassets
  Vendor/libvera20k_ios.a        # 构建产物，不提交
```

Rust `ios/Cargo.toml` 关键项：

```toml
[package]
name = "vera20k-ios"
version = "0.0.1"
edition = "2024"

[lib]
crate-type = ["staticlib"]

[dependencies]
vera20k = { path = "..", default-features = false }
winit = { version = "0.30.13", default-features = false, features = ["rwh_06"] }
wgpu = "30.0.1"
log = "0.4"
anyhow = "1"

[features]
default = ["debug-tools"]
debug-tools = ["vera20k/debug-tools"]
```

`ios/src/lib.rs` 形状：

```rust
#[cfg(target_os = "ios")]
mod poc;

#[cfg(target_os = "ios")]
#[unsafe(no_mangle)]
pub extern "C" fn vera_ios_main() {
    poc::main();
}

#[cfg(target_os = "ios")]
#[unsafe(no_mangle)]
pub extern "C" fn vera_ios_enqueue_url(ptr: *const std::ffi::c_char) {
    // 复制 URL 到静态队列；唤醒 event loop proxy。
}
```

Phase 1 的 `poc::main` 只做：

```rust
let event_loop = winit::event_loop::EventLoop::builder().build().unwrap();
let mut app = PocApp::default();
event_loop.run_app(&mut app).unwrap();
```

`PocApp::resumed`：

- `event_loop.create_window(WindowAttributes::default().with_title("VERA20K PoC"))`
- `GpuContext::new(window.clone(), event_loop.owned_display_handle(), false)`
- `window.request_redraw()`

`PocApp::window_event`：

- `RedrawRequested`: `let frame = gpu.acquire_frame()?.unwrap();` 用 `wgpu::RenderPass` 清成深蓝；用 `BatchRenderer` 画一张 64×64 的纯色/棋盘 texture（或一个三角形），`frame.present(&gpu.queue)`。
- `Touch`: 记录坐标，画一个 8×8 的方块在触点；`TouchPhase::Ended` 保留最后位置。
- `PinchGesture`/`PanGesture`: 若用 winit 手势，更新一个可视矩形；若用 mapper，则在 `Touch` 里算。
- `Resized`: `gpu.resize(w,h)` + request redraw。
- `Focused(false)` / `Occluded(true)`: 停渲染；`Focused(true)`/`Occluded(false)`: 恢复。

`PocApp::suspended`：`gpu.suspend_surface()`；`resumed`：`gpu.restore_surface()`。
`PocApp::memory_warning`：记录 `os_proc_available_memory` / footprint（Swift 回调或 Rust Mach），并 `log::warn!`。

**注意：** `GpuContext::acquire_frame` 是 `pub`，`GpuFrame::present` 是 `pub`；`BatchRenderer` 的绘制 API 是 `pub`，可以直接用。如果 PoC 不想碰 `BatchRenderer` 的相机/实例细节，就先只清屏；画 sprite 作为 PoC 的第二小步。

### 5.4 步骤

**Step 1：拿到 `.a`**

```bash
cd ~/vscode/ra2-iVera/vera20k
cargo build -p vera20k-ios --release --features debug-tools --target aarch64-apple-ios
lipo -info target/aarch64-apple-ios/release/libvera20k_ios.a
```

验收：`Architectures in the fat file: ... are: arm64`；无 `ring`/SDK 错误。

**Step 2：Xcode app 链接**

- `LIBRARY_SEARCH_PATHS = $(SRCROOT)/Vendor`
- `OTHER_LDFLAGS = -force_load $(SRCROOT)/Vendor/libvera20k_ios.a`
- Frameworks：`UIKit`、`Foundation`、`Metal`、`QuartzCore`、`CoreGraphics`、`CoreVideo`、`IOSurface`、`CoreFoundation`、`Security`、`AudioToolbox`、`AVFoundation`（后两个为 Phase 2 音频；PoC 可先不链）。
- `IPHONEOS_DEPLOYMENT_TARGET = 16.0`（或 17.0；设备是 26）。
- `TARGETED_DEVICE_FAMILY = 2`（iPad）。
- `SUPPORTED_INTERFACE_ORIENTATIONS = LandscapeLeft LandscapeRight`。
- `CODE_SIGN_STYLE = Automatic`，`DEVELOPMENT_TEAM = <你的 Team>`。

验收：`xcodebuild -destination 'generic/platform=iOS' build` 成功；`nm -gU lib...a | grep vera_ios_main` 有符号。

**Step 3：启动/窗口/Metal**

- 真机运行；日志应出现 `Using GPU adapter: Apple ... (Metal)`、`GPU initialized: WxH, format=...`。
- 画面：清屏色正确；sprite 在左上；无 wgpu validation error。
- 记录 `inner_size`/`scale_factor`/`outer_size`/safe-area。

**Step 4：触摸/手势**

- 点按：方块移动到触点。
- 拖动：方块跟随；不产生幽灵点击。
- 双指：矩形/相机平移；不跳变。
- 捏合：矩形缩放（若 Phase 1 用 winit pinch，先只 log delta）。
- 长按：log 右键事件。
- 切后台再回来：触摸仍正常。

**Step 5：生命周期/性能/内存**

- 后台 10 s、锁屏 30 s、回前台：surface 重建，不黑屏。
- 横屏/竖屏：若锁定横屏，竖屏不旋转；若允许旋转，`Resized` 正确。
- 60 s 连续渲染：`present` 计数 / 时间 = 60 ± 1 fps；p95 frame < 16.6 ms。
- Xcode `Debug > Simulate Memory Warning`：日志收到；不崩。
- Instruments/`task_info` 记录 RSS；PoC 目标 < 300 MB。

**Step 6：URL**

- 冷启动：
  ```bash
  xcrun simctl openurl booted "vera20k://A1B2C3D4-0000-4000-8000-000000000002"
  ```
  真机可用 Safari 地址栏/备忘录链接；app 未运行时点链接。
- 热启动：app 在前台/后台时点同一链接。
- 验收：delegate log 收到 URL；Rust 队列只入队一次；未知 UUID 拒绝；无 URL 时正常进 PoC 首页。

### 5.5 验收标准（硬性）

| 项 | 通过标准 |
|---|---|
| 构建 | `cargo build` + `xcodebuild` 均 0 error；`.a` 为 arm64；app 能装到 iPad Air 4 |
| 渲染 | Metal adapter 日志；清屏+sprite 可见；无 validation error；surface 尺寸与画面一致 |
| 帧率 | 60 s 平均 60 ± 1 fps；p95 < 16.6 ms（PoC 场景） |
| 生命周期 | 后台/锁屏/前台 10 次不崩、不黑屏；surface 恢复 |
| 触摸 | 点按/拖动/双指 pan/长按右键 全部有正确反馈；无重复点击 |
| URL | 冷/热启动各一次，URL 恰好分发一次；未知 UUID 被拒 |
| 内存 | PoC RSS < 300 MB；内存警告有日志；无 jetsam |
| 进程 | 启动/运行期间无 `posix_spawn`/`fork`（用 `fs_usage` 或日志确认） |
| 键盘 | 原生按钮能注入 Esc 并打开暂停菜单（Phase 1 可只验证合成事件） |

### 5.6 PoC 风险与回退

| 风险 | 表现 | 回退 |
|---|---|---|
| safe-area/drawable 尺寸不一致 | 画面放大、裁切、黑边 | 先记录尺寸；用 `UIView.bounds` 配 surface；必要时自定义 CAMetalLayer host（wgpu-in-app 路线） |
| main xib delegate 在 iOS 26 不生效 | `didFinishLaunching` 不调用 | 改用 10 行 winit 补丁传 delegate class；或 vendor winit |
| wgpu Metal surface 不支持 `COPY_SRC|COPY_DST` | `GpuContext::new` 直接 bail | 放宽 `required_surface_usages`（仅 iOS），验证 screenshot 路径 |
| `GpuContext::new` 阻塞主线程过久 | 启动白屏/看门狗 | 先测量；必要时把 adapter/device 请求移到后台，但 surface 必须主线程 |
| 60 fps 不达标 | A14 原生 2360×1640 太重 | Phase 2 切 1920/1280 宽源目标；High 不稳就 Low；Phase 1 只记录基线 |
| 触摸坐标偏移 | 点按位置不对 | 检查 `scale_factor`/safe-area/`tactical_zoom`；用可视十字线校准 |

---

## 6. 阶段 2–5 的衔接（只列关键，不展开）

- **Phase 2 最小可玩**：文件导入（Files/Finder）→ `config.toml` → `AssetManager` → 一张任务 → 地图/点选/框选/移动 → 60 fps + RSS；游戏层接 1920/1280 宽离屏 + 等比上屏；建造槽双指滚动必须可用。先关 HD 预览、多人、更新、电影。
- **Phase 3 启动器+URL**：先做 `MissionIndex`（移植 `ScanCampaigns`）→ 导出 `missions.vmc` → 启动器导入/解析；再做冷/热 URL、`reunionlite://result`；MVP 只做 `launch_mission`/`resume_last`/`export_missions`。
- **Phase 4 任务包兼容**：20–30 个代表性包（mod/跨关/AI）；staging；`IniRoots::Custom`；carry-over 全字段；TMP 回退回归。
- **Phase 5 触控/内存/外接键鼠**：完整手势、外接键盘鼠标（GameController 桥、系统指针隐藏、indirect pointer 过滤）、atlas 预算、mmap madvise、内存监控、热节流、生命周期、存档安全。

---

## 7. 已确定与待确认

**已确定（按你的修正）：B′。** VERA 离线扫描一次 → 导出 `missions.vmc` → 启动器导入；每个任务一个 UUID，但任务表是数据不是代码，任务包变化只重新导出/导入，不重编启动器。唯一实现前提是 VERA 侧要有约 3400 条元数据的 `MissionIndex`（几 MB，不是资产导入），并把 `ScanCampaigns` 移植成 Rust。

**待确认：**

1. **Xcode/iOS SDK**：这台 Mac 目前没有 Xcode。Phase 1 是否由你安装 Xcode 26，还是希望我先只交付“无 Xcode 也能做的静态/类型检查 + 工程骨架”？

---

## 附录 A：本次编译验证记录

**干净 HEAD：**

```text
cargo check --target aarch64-apple-ios --lib --features debug-tools
→ 6 errors:
  src/app/mod.rs:28            unresolved import winit::platform::modifier_supplement
  src/app/input/keyboard.rs:19 unresolved import winit::platform::modifier_supplement
  src/app/handler.rs:1226,1573 no key_without_modifiers
  src/app/input/keyboard.rs:529 no key_without_modifiers
  src/app/shell_main_menu.rs:1926 no key_without_modifiers
```

**加 3 文件 cfg 补丁后（probe worktree，仅审计用）：**

```text
cargo check --target aarch64-apple-ios --lib --features debug-tools
→ Finished `dev` profile ... (0 errors, 25 warnings)

cargo build --target aarch64-apple-ios --lib --features debug-tools
→ Finished `dev` profile ... (4m 12s)
→ libvera20k.a: current ar archive, architecture: arm64
```

说明：`ring` 仍通过 `SDKROOT=MacOSX27.0.sdk` 编译；这只是 Rust 类型检查/归档，不证明 iOS 链接/设备运行。`cargo build`（staticlib）在装有 iPhoneOS SDK 的 Xcode 环境下执行才算数。

**补丁内容（Phase 1 实际提交时；staticlib 试验另在 probe 的 `Cargo.toml` 临时加了 `[lib] crate-type=["lib","staticlib"]`，最终应由独立 `ios` crate 承担）：**

```rust
// src/app/mod.rs 和 src/app/input/keyboard.rs
#[cfg(any(
    all(feature = "wasm", target_arch = "wasm32", target_os = "unknown"),
    target_os = "android",
    target_os = "ios"
))]
```

`src/app/keyboard_shim.rs` 只改注释（browser/Android/iOS）。

## 附录 B：参考代码位置

| 内容 | 位置 |
|---|---|
| winit iOS run/delegate | `.cargo/registry/.../winit-0.30.13/src/platform_impl/ios/event_loop.rs:273-315` |
| winit iOS 自定义 delegate 文档 | `winit-0.30.13/src/platform/ios.rs:70-78` |
| winit iOS 触摸/手势 | `winit-0.30.13/src/platform_impl/ios/view.rs` |
| winit iOS 键盘 | `winit-0.30.13/src/platform_impl/ios/view.rs:338-606` |
| winit iOS 窗口方法 | `winit-0.30.13/src/platform_impl/ios/window.rs:110-400` |
| VERA 入口 | `vera20k/src/main.rs`、`src/entry.rs` |
| Android 宿主参照 | `vera20k/android/src/lib.rs` |
| 键盘 shim | `vera20k/src/app/keyboard_shim.rs`、`src/app/mod.rs:14-28` |
| 触摸映射 | `vera20k/src/app/input/touch.rs`、`src/app/handler.rs:638-700` |
| 窗口创建 | `vera20k/src/app/initialize.rs:441-520` |
| GPU surface | `vera20k/src/render/gpu.rs:220-435` |
| carry-over | `vera20k/src/sim/campaign_carry_over.rs` |
| TMP 回退 | `vera20k/src/map/resolved_terrain/saved_terrain.rs`、`recalc_catalog.rs:164` |
| trainer | `vera20k/src/app/debug_tools.rs`、`src/app/frame.rs:1392` |
| 启动器 mod/plan | `reunion-lite/src/core/launch.cpp:144-172, 480-618` |
| 启动器 staging | `reunion-lite/src/platform/mac/runprep.cpp:450-600` |

---

## 附录 C：可 sideload 的 .ipa 构建步骤（Phase 1 之后适用，待真机验证）

> 这些命令假设 Xcode 工程已按 §5.3 建好，Rust 产物为 `ios/Vendor/libvera20k_ios.a`，Bundle ID 为 `com.example.vera20k`。

1. 编 Rust（Release）：

```bash
cd ~/vscode/ra2-iVera/vera20k
cargo build -p vera20k-ios --release --features debug-tools --target aarch64-apple-ios
lipo -info target/aarch64-apple-ios/release/libvera20k_ios.a
cp target/aarch64-apple-ios/release/libvera20k_ios.a    ~/vscode/ra2-iVera/ios/Vendor/libvera20k_ios.a
```

2. 归档：

```bash
cd ~/vscode/ra2-iVera/ios
xcodebuild   -project VERA20K.xcodeproj   -scheme VERA20K   -configuration Release   -destination 'generic/platform=iOS'   -archivePath ../build/VERA20K.xcarchive   -allowProvisioningUpdates   DEVELOPMENT_TEAM=<TEAMID>   CODE_SIGN_STYLE=Automatic   archive
```

3. 导出 `.ipa`。`ExportOptions.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>method</key><string>development</string>
  <key>signingStyle</key><string>automatic</string>
  <key>teamID</key><string>&lt;TEAMID&gt;</string>
  <key>stripSwiftSymbols</key><true/>
  <key>compileBitcode</key><false/>
  <key>destination</key><string>export</string>
</dict>
</plist>
```

```bash
xcodebuild -exportArchive   -archivePath ../build/VERA20K.xcarchive   -exportPath ../build/ipa   -exportOptionsPlist ExportOptions.plist   -allowProvisioningUpdates
# 产物：build/ipa/VERA20K.ipa
```

4. 安装：

- Xcode → Window → Devices and Simulators → 选 iPad → `+` 选 `VERA20K.app`（或 `ios-deploy --bundle build/ipa/Payload/VERA20K.app`）。
- 或 Apple Configurator / Sideloadly / AltStore 安装 `.ipa`。
- iPad 需开启 Developer Mode（设置 → 隐私与安全性 → 开发者模式），并信任开发者证书。
- 免费个人 Team 的 provisioning 7 天过期，到期重签/重装；付费开发者账号 1 年。

5. 签名注意：

- `CODE_SIGN_STYLE=Automatic` + `DEVELOPMENT_TEAM` 即可；不要用 `Ad Hoc` 除非你有设备 UDID 列表。
- `ENABLE_BITCODE=NO`（iOS 已不接受 bitcode）。
- 如果链接报缺 framework，按 §5.4 的框架列表补齐；`-force_load` 必须保留，否则 Rust 的 `#[no_mangle]` 入口可能被静态库链接器丢掉。
- `debug-tools` 会增加包体和运行时内存；Release 构建用 `--features debug-tools` 保留 trainer，不要用 debug 配置。

---

*本审计未修改干净仓库；所有试验在 `vera20k-ios-probe` worktree 中进行，主 clone 保持 `0e6d62f`。*
