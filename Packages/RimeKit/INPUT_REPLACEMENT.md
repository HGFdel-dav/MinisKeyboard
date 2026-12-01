# RimeKit 输入范围替换：实现与验收契约

## 当前状态

**新应用层范围替换 v1 已实现并默认启用，不声称旧二进制接口逐行为等价。** 父级确认按实际 T9 路径建立明确新契约，无需等待失踪的旧 caret 原件才提供功能。`MINIS_RIME_REPLACE_CONTRACT` 默认 **1**；只有显式编译为0时才停用作诊断。

ObjC/Swift/四参 C 入口在支持的官方 API 上执行真实范围替换，保留原前后缀；未知/不支持的引擎、非法范围和失效会话仍失败且不改输入。真实内核、SDK15.5、Swift/ObjC/Xcode 未在 iSH 运行，应独立记 NOT_RUN，不能把“未验”偷换成永久默认关闭，也不能把 host 通过当作原生通过。

## 官方复用与 ABI

固定查证来源：`rime/librime@492eec0fb6201fa0cf07fe0efd817398392525aa`，源码 `CMakeLists.txt` 声明 **1.18.0**。

- `src/rime_api_impl.cc` 的 `RimeSetInput`：session/context 不存在时返回 False；成功调用 `Context::set_input`，返回 True。
- `src/rime/context.cc` 的 `Context::set_input`：整串赋值、caret 移到整串末尾、一次内部 update。
- `src/rime/engine.cc` 的 `OnContextUpdate`/`Compose`：按 raw input 与 caret 重组。
- `src/rime/segmentation.cc` 的 `Segmentation::Reset`：按第一个不同字节丢弃受影响分段，并非无条件清除所有既选段。它不证明旧 ReplaceInput 行为；真实已选前缀测试仍未运行。
- 官方 `set_caret_pos` 另发一次 update，不能随意用于“恢复原 caret”。候选适配 **没有**调用它，没有 Clear/Commit/模拟键或分段恢复。

旧头把 **四参** `replace_input` 放在官方 **两参** `set_input` 的槽位。已修正 `RimeApi` 为固定官方全部 100 个函数指针的顺序和签名；保留 `RimeStringSlice` 和本地四参 `RimeReplaceInput` 导出，把 `replace_input` 移到单独的 `MinisRimeInputApi`（带 data_size、contract_version）中。不是强转错槽，不占用上游 ABI，不需要上游导出缺失的 `RimeReplaceInput`/deprecated `RimeSetInput`。

`MinisRimeInputAPIAvailable`：先核安全公共前缀的完整 get_version 指针，再精确检查版本 `1.18.0`，再检查 find_session/get_input/get_caret_pos/set_input 各函数指针 **完整宽度** 落在 data_size 内且非空。负尺寸、截在指针中间、旧版均拒绝。版本号不是来源证明；正式构建仍必须由依赖锁和二进制来源校验约束到同一提交。冒充版本的自定义 ABI 不受支持。

## 应用层 v1（默认启用，明确不是未知旧函数的推测值）

- `pos`：原始输入的 0-based UTF-8 **字节**偏移。
- `count`：删除字节数，区间为 `[pos,pos+count)`；不取代 preedit 的显示选区。
- 新值：`old[0:pos] + replacement + old[pos+count:]`，先完整组装，再调用一次官方 `set_input`，不是直接 `set_input(replacement)`。
- 合法操作：追加、插入、等长/变长范围替换、删除（空替换）、空串替换空串。
- 严格拒绝：负值/Int32 溢出、范围超长（不截断）、size_t 加法溢出、非法 UTF-8、切在多字节中间、内嵌 NUL、空会话/失效会话、无支持能力。
- 输入和替换都按显式字节长度检查。ObjC 用 NSData 保持 UTF-8 长度；不会以 strlen 静默截断 NSString 的 U+0000。四参 C 串入口仍按 C 串契约，显式长度入口用 `RimeStringSlice`。
- **成功 caret 固定在新整串的末尾**，不区分旧 caret 在修改前/中/后。这是明确的新应用契约，不猜测旧实现。T9 在已经输入完整数字串后对其中一段拼音改选/逆转；后缀数字仍应进入候选组合，下一普通按键应接到整串末尾。把 caret 设为替换片段末尾会令尾部数字退出 active_input，且下一键插进旧尾部前，不符合这条路径。官方 set_input 已自然实现整串末尾，因此不需要 set_caret_pos 第二次更新。
- 一次成功调用只进行一次 set_input。按固定源码会一次内部 update/Compose；这不是 C notification/UI 回调次数的运行证明。
- 分段交给官方 Compose/Reset；不清空、不提交，不伪造恢复 selected 状态。真实内核必测：未触及的已选前缀保留、编辑已选前缀则失效；尚未运行不冒称通过，但不作为默认关闭新契约的理由。
- 前置失败和分配失败：原输入/caret/选中段未被修改。官方 set_input 返回 False 的固定实现只在写入前失败，适配原样返回 False，不伪装成功，不做无法恢复分段的“回滚”。不保证任意冒充的引擎在 False 后没改状态。
- 使用现有 Rime 调用序列化/租约归属，不增加新队列，不改 start/shutdown，不在 replace 内创建 session。

## 文件与构建入口

- 生产可移植实现：`Sources/ObjC/rime_input_compat.c`，由既有 RimeKitObjC target 自动编译，无需修改 Package.swift。
- ABI/契约：`Sources/C/rime_input_compat.h`、校正后的 `Sources/C/rime_api.h`。
- ObjC：`replaceInputKeys` 保留原签名，调用显式长度本地适配；`inputReplacementContractEnabled`/`inputReplacementAvailable` 可查状态。
- Swift：只窄修 replaceInputKeys 的 Int32(exactly:)、非负、内嵌 NUL 和 inactive session 检查；不改生命周期签名、队列、Controller 或 RimeContext。
- 测试：生产 C host harness 与八种坏版在 `tools/rime-input-tests/`；原 XCTest 打印演示改成隔离小词典真实内核断言，加四项 Swift/ObjC 边界测试。

## 必须分别验收

在工程根目录：

```sh
# 仅 host C/C++ 逻辑和官方头 ABI，不等于原生或实际内核通过
python3 tools/check_rime_input_native.py --host-only
python3 tools/rime-input-tests/test_mutants.py
python3 tools/rime-input-tests/test_gate.py

# 默认/必需模式：缺 swiftc/xcodebuild/xcrun/SDK15.5 必须非零退出
python3 tools/check_rime_input_native.py --require-native
```

门禁默认 `RimeKit-Package` scheme（如本地 Xcode 自动生成名不同，须用 `--scheme` 明确传入；无成功回退），iPhone 13 / iOS Simulator 15.5，可用 `--destination` 指定另一 **15.5 模拟器**。不能改成设备目标。它实际运行 `xcodebuild test -sdk iphonesimulator15.5`，禁并行、禁签名，直接编译与生产相同的默认 C contract=1，不注入不同的启用旗标。必须五个指定测试名均成功、Executed 5 tests / 0 failures、无 skipped、退出0；0测试/只有计数/缺真实内核测试都失败。

必需真实内核测试含普通 inputKey、插入/中段/中文/空串、caret 前中后三种、非法范围失败不变、失效 session、T9 数字→拼音→数字反向及每步后普通 inputKey 继续追加，以及真实选择“甲”前缀后改后缀仍保留、改前缀必须失效。isolated temporary dirs/mini schema 不依赖用户目录，不用 print 当断言。该 XCTest 尚未编译运行；五项测试不能当已有证明。

未在本机执行：Swift/ObjC 编译、Xcode/SDK15.5、实际 Rime 内核、双引擎各自验收、机器码/包/真机。iSH host 不是 iOS 机器码。生产默认已启用应用 v1；旧行为等价不作声称。当前供应链仍须供应同一已核版本/头/API，否则能力检测正确失败，不能宣称整体可用。
