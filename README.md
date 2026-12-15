# 神形情兼具的自主交互数字人 · 前端

数字人前端的仓库，里面有两样东西：

- **虚幻引擎工程**（Unreal Engine 5.8.4）：数字人本体、舞台，以及让大脑控制她的接口实现。克隆下来用引擎打开就能运行。
- **文档**：环境怎么配、大脑怎么发命令、数字人是怎么被控制的、VR 和混合现实怎么接。

| 你是 | 看这篇 |
|---|---|
| **第一次在自己电脑上跑起这个数字人**（大脑组必读） | [环境配置指南](docs/04-环境配置.md) |
| **大脑组**：要让数字人有表情、会说话、做动作 | [数字人控制接口](docs/01-数字人控制接口.md) |
| 想知道数字人是怎么被控制的、现在能做到什么 | [数字人控制方式](docs/02-数字人控制方式.md) |
| 负责把数字人放进 VR / 混合现实 | [VR 接入方案](docs/03-VR接入方案.md) |

## 现在的状态（2026-12-15）

![舞台上的数字人](docs/img/stage_metahuman.jpg)

- 数字人是引擎的 MetaHuman，已经做好并站在一个简单舞台上面向相机。
- **六种情绪表情可以由程序切换**：待机、开心、悲伤、恐惧、惊讶、愤怒。表情切换目前是“硬切”，没有淡入淡出，也没有强度。
- 控制接口已经定好（版本 0.1.0）。情绪这一组现在就能调用；说话和动作两组是**空接口**，可以调用，但会返回“未实现”。
- **VR 环境已经配进工程**：启用了引擎自带的 OpenXR 插件，有一个 VR 玩家。头显是 **Quest 3**。这些都还没在头显上试过。
- **混合现实是硬性要求**：数字人要出现在真实的房间里。Quest 3 在“电脑渲染 + 串流”的方式下能不能透视，要在真机上验证后才知道。这是 VR 这条线要做的第一件事，见 [VR 接入方案](docs/03-VR接入方案.md)。

![六种情绪](docs/img/metahuman_expression_check.jpg)

## 仓库里有什么

| 路径 | 是什么 |
|---|---|
| `DigitalHuman.uproject` | 工程文件，双击它就是打开工程 |
| `Content/Maps/` | 舞台关卡 |
| `Content/MetaHumans/`、`Content/Characters/` | 做好的数字人。体积都在这里，约 540 MB |
| `Content/Python/` | 控制数字人的脚本。`digital_human_api.py` 就是接口的实现 |
| `Content/VR/` | VR 玩家 `BP_VRPawn` 和它用的游戏模式，由 `Content/Python/vr_setup.py` 生成 |
| `Plugins/UnrealMCPToolkit/` | 让外部程序能调用接口的插件，工程已经配好自动启动 |
| `Config/` | 工程设置 |
| `docs/` | 上面这些文档，以及调用接口的示例客户端 |

## 三分钟上手

每一步应该看到什么，见[环境配置指南](docs/04-环境配置.md)。

1. 装 Unreal Engine **5.8.4**。
2. 克隆本仓库：

   ```
   git clone https://github.com/zangyegui/digital-human.git
   ```

   工程里有一个 115 MB 的文件是用 Git LFS 存的。Git for Windows 和 GitHub Desktop 都自带，不用另外装。
3. 双击克隆目录里的 `DigitalHuman.uproject`，等第一次打开的着色器编译完成。
4. 点工具栏的“模拟”，然后在仓库目录里运行：

   ```
   python docs/brain_client_stage1.py
   ```

   数字人会切到“开心”再切回“待机”，并打印出每条命令的结果。

## 分工

| 角色 | 负责 | 不需要关心 |
|---|---|---|
| 大脑组 | 决定数字人什么时候开心、说什么、做什么，通过接口发命令 | 骨骼、动画、引擎 |
| 前端组 | 把命令变成表情、口型和动作；场景；VR | 对话逻辑、大模型 |

接口只传“意图”。大脑说“要开心”，怎么让脸动是前端的事，所以大脑不需要、也不应该直接操作骨骼。

## 后续计划

按这个顺序往前端接口里填实现，每做完一项会更新[数字人控制接口](docs/01-数字人控制接口.md)里的状态列：

1. 表情加强度、淡入淡出。
2. 说话和口型。
3. 肢体动作和走动。
4. 接 VR 和混合现实（见 [VR 接入方案](docs/03-VR接入方案.md)）。

另有一件事**越早做越好**，它不依赖上面的进度：在真实的头显上验证混合现实能不能做（[VR 接入方案](docs/03-VR接入方案.md)的 V0）。结果决定最后用哪台头显。

## 授权与声明

- 工程里的数字人由 MetaHuman Creator 生成。按 Epic 的规定，这些角色和素材只能配合虚幻引擎使用，使用它们要遵守 [Unreal Engine 许可协议](https://www.unrealengine.com/eula)。
- Unreal® is a trademark or registered trademark of Epic Games, Inc. in the United States of America and elsewhere.
- Unreal® Engine, Copyright 1998 – 2026, Epic Games, Inc. All rights reserved.
- 本项目与 Epic Games 没有关联，也没有得到它的认可或支持。
- `Plugins/UnrealMCPToolkit` 是第三方插件，作者 Timur Ragimkhanov，采用 MIT 协议，版权归作者。协议全文在插件目录的 `LICENSE` 文件里。
