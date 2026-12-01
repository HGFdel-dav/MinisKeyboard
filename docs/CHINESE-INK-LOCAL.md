# 中文专用手写：本地候选（2026-11-30）

状态：DEPENDENCIES_RESOLVED_SOURCE_ADAPTER_WIRED_NOT_SWIFT_COMPILED。

## 已接的生产源码

- 画布 → 有界笔画快照（坐标、笔画顺序、相对毫秒时间） → `MinisInkService` → 扩展目标里的 `MinisGoogleDigitalInkEngine` → Google `Ink/Stroke/StrokePoint` → 候选选择 → 原输入框一次性票据。
- 手写面板不再调用 `MinisInkOCRService`。旧 OCR 实验源文件保留用于对照，不是自动回退。
- 主/备用扩展注册惰性工厂，包模块不直接 import ML Kit。普通键盘启动不创建识别器、不下载模型。
- 首次在键盘内告知并确认第三方 SDK：输入笔迹和输出留在设备，SDK 会发送性能/使用诊断。确认仅触发本机检查；下载需要另一次明确点击、完全访问、Wi-Fi，不请求后台下载。
- 模型选 `zh-Hani-CN` 并拒绝近似语言回退。各扩展使用自己的模型容器，没有伪装成主 App 已准备或可共享。
- 单物理任务；取消/超时先撤销结果和排队启动票据，不能把没有 inference-cancel API 的 SDK 当成已停止。旧操作未终结时不再启动第二个。若 SDK 永不回调，保持拒绝新任务而不是无限叠加；恢复能力尚未真机验证。
- 不提供前文文字给 SDK，不记录笔迹/识别文本/下载凭据。候选最多5个，每项最多1024 UTF-8字节。绘制上限128笔/8192点/每笔1024点/5分钟。

## 依赖与许可

`Podfile` 给两个键盘目标声明静态链接的 MLKitDigitalInkRecognition 2.0.0、MLKitCommon 6.0.0、MLKitMDD 4.0.0，主 App 不添加这些 Pods。CocoaPods 1.16.2 已在本地解析并生成 `Podfile.lock`、`Pods/Manifest.lock`、`Hamster.xcworkspace` 与 `Pods/Pods.xcodeproj`；两个扩展 Debug/Release 配置均保留 `$(inherited)` 并链接 Digital Ink 框架。锁定结果共12个Pod：3个直接依赖及9个传递依赖，具体版本以锁文件为准。

官方原包和头文件只下载到工程外的 reviews/ink-20261130/artifacts。85,228,821字节是 SDK 分发压缩包；arm64 静态目标切片116,248,948字节，均不是最终 IPA、运行内存或模型体积。需最终链接/压缩/真机测量再讨论体积和速度。

Google SDK 为版权/服务条款组件，不称其为开源识别引擎。官方 NOTICES 原样保存在包 Resources/MinisInk，SHA-256 为 0a9ed035cbb888b53c84ad246032428a95c98e0989083bc0c5e803e2dbbe942b；CocoaPods 解析后仍需补核所有传递组件的许可和安全更新，不能拿本条当完整依赖审计。

## 测试边界

- `tools/test_ink_wiring.py`：实际生产源码的27项静态契约，以及6种文本破坏版本拒绝；不是 Swift 执行。
- CocoaPods 依赖解析已完成：`Podfile.lock` 与 `Pods/Manifest.lock` 字节一致，两个扩展目标均生成了 ML Kit 链接配置和扩展安全设置；这是依赖/工程配置证据，不是编译证据。
- `tools/InkInputHostTests.swift` + `tools/check_ink_native.py --require-native`：原生输入/取消核心用例入口。当前缺 swiftc，0原生用例执行，exit 2，不报通过。
- 原生产采音JS的16项假媒体测试和3种破坏版复跑通过；与 WebKit/真麦克风/识别准确度不同。
- 尚未验证：SDK15.5类型检查、真正的Pods/资源编译链接、键盘扩展加载、首次模型下载/取消/持久保存、离线识别/跨App/低内存/准确度/延迟与实际体积。
- 无推送/CI/安装/设备实验、真实采音、笔迹/词库上传或付费服务。

## 公开依据（保留来源，不代表真机证明）

- Google ML Kit iOS digital ink: https://developers.google.com/ml-kit/vision/digital-ink-recognition/ios
- Google terms/privacy: https://developers.google.com/ml-kit/terms
- CocoaPods发布规范：CocoaPods/Specs 的 MLKitDigitalInkRecognition 2.0.0、MLKitCommon 6.0.0、MLKitMDD 4.0.0；固定副本在工程外 pinned-specs。
- 已下载 SDK 2.0.0 的 Headers、CHANGELOG、NOTICES；容器核验报告 `reviews/ink-20261130/SDK-CONTAINER-CHECK.json`。

历史保留：第一次解包30秒超时留下的截断副本仍在 sdk-2.0.0，完整复核对象仅 sdk-complete-2.0.0。容器检查器最初误按 ar 归档解析而失败，依据实际 Mach-O MH_OBJECT 格式纠正后才通过。Python urllib 对CDN403，改用curl读取官方 CocoaPods/Specs 发布源；不冒称原CDN或CocoaPods整链已验证。
