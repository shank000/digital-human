# 神形情兼具的自主交互数字人 · 前端

数字人前端的仓库，里面有两样东西：

- **虚幻引擎工程**（Unreal Engine 5.8.4）：数字人本体、舞台，以及让大脑控制她的接口实现。克隆下来用引擎打开就能运行。
- **文档**：环境怎么配、大脑怎么发命令、数字人是怎么被控制的、VR 和混合现实怎么接。

| 你是 | 看这篇 |
|---|---|
| **第一次在自己电脑上跑起这个数字人**（大脑组必读） | [环境配置指南](docs/04-环境配置.md) |
| **大脑组**：要让数字人有表情、会说话、做动作 | [数字人控制接口](docs/01-数字人控制接口.md) |
| **接手前端的工作**：让她动起来、加一个动作、搬进 VR | [交接操作手册](docs/05-交接操作手册.md) |
| 想知道数字人是怎么被控制的、现在能做到什么 | [数字人控制方式](docs/02-数字人控制方式.md) |
| 负责把数字人放进 VR / 混合现实 | [VR 接入方案](docs/03-VR接入方案.md) |

## 现在的状态（2026-12-16）

![舞台上的数字人](docs/img/stage_metahuman.jpg)

- 数字人是引擎的 MetaHuman，已经做好并站在一个简单舞台上面向相机。
- **六种情绪表情可以由程序切换**：待机、开心、悲伤、恐惧、惊讶、愤怒，可以带淡入淡出（经过自然表情过渡）；强度还没有。脸还能用 175 个控制器单独摆，做预设以外的表情。
- **她会说话**（最小版本）：大脑把语音分块发过来，她播放出来，下巴跟着声音张合，说完发事件。按音量张嘴，不是音素口型。
- **全身骨骼可以由程序控制**：用的是 MetaHuman 自带的控制绑定，身体 160 个控制器、脸 175 个，接口里可以直接读写。让一根骨骼指向某个方向是按骨骼实测校准的，误差不到 1 度。
- **身体能动了**：站到自然站姿、点头、摇头、挥手、指向、伸手握手，走路和跑步到指定位置，原地转向。
- 控制接口是版本 **0.3.0**，文档里列出的命令都能用。
- **VR 环境已经配进工程**：启用了引擎自带的 OpenXR 插件，有一个 VR 玩家。头显是 **Quest 3**。这些都还没在头显上试过。
- **混合现实是硬性要求**：数字人要出现在真实的房间里。Quest 3 在“电脑渲染 + 串流”的方式下能不能透视，要在真机上验证后才知道。这是 VR 这条线要做的第一件事，见 [VR 接入方案](docs/03-VR接入方案.md)。

| 站姿 | 挥手 | 伸手握手 | 指向 |
|---|---|---|---|
| ![站姿](docs/img/body_stand.jpg) | ![挥手](docs/img/body_wave.jpg) | ![伸手](docs/img/body_offer.jpg) | ![指向](docs/img/body_point.jpg) |

| 走路 | 脸部控制器 | 说话时下巴跟着声音 |
|---|---|---|
| ![走路](docs/img/body_walk.jpg) | ![闭一只眼微笑](docs/img/face_controls.jpg) | ![说话](docs/img/speech_jaw.jpg) |

![六种情绪](docs/img/metahuman_expression_check.jpg)

## 仓库里有什么

| 路径 | 是什么 |
|---|---|
| `DigitalHuman.uproject` | 工程文件，双击它就是打开工程 |
| `Content/Maps/` | 舞台关卡 |
| `Content/MetaHumans/`、`Content/Characters/` | 做好的数字人。体积都在这里，约 540 MB |
| `Content/Python/` | 控制数字人的脚本。`digital_human_api.py` 是接口层（每条命令一个函数），`digital_human_rig.py` 是骨骼控制层（控制绑定、手势、走路），`digital_human_speech.py` 是说话 |
| `Content/VR/` | VR 玩家 `BP_VRPawn` 和它用的游戏模式，由 `Content/Python/vr_setup.py` 生成 |
| `Plugins/UnrealMCPToolkit/` | 让外部程序能调用接口的插件，工程已经配好自动启动 |
| `Config/` | 工程设置 |
| `docs/` | 上面这些文档，以及调用接口的示例客户端和说话接口的单元测试 |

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

   ```
   python docs/brain_client_stage1.py body
   ```

   再运行这一条，她会站好、点头、摇头、挥手、伸手、向前走一米、转回来。

   ```
   python docs/brain_client_stage1.py speech
   ```

   这一条让她开口说一句本机合成的话，下巴跟着动。不写代码也能试：编辑器菜单栏最右边的“数字人”菜单里都有。

## 分工

| 角色 | 负责 | 不需要关心 |
|---|---|---|
| 大脑组 | 决定数字人什么时候开心、说什么、做什么，通过接口发命令 | 骨骼、动画、引擎 |
| 前端组 | 把命令变成表情、口型和动作；场景；VR | 对话逻辑、大模型 |

接口只传“意图”。大脑说“要开心”，怎么让脸动是前端的事，所以大脑不需要、也不应该直接操作骨骼。

## 后续计划

按这个顺序往前走，每做完一项会更新[数字人控制接口](docs/01-数字人控制接口.md)和[数字人控制方式](docs/02-数字人控制方式.md)：

1. 在真实的头显上验证混合现实能不能做（[VR 接入方案](docs/03-VR接入方案.md)的 V0）。这件事**越早做越好**，不依赖别的进度，结果决定最后用哪台头显。
2. 说话升级：边生成边播、真正的口型、说话时表情照常、空间音效。
3. 走路的同时做手势，手的 IK（伸向 VR 玩家的手），视线跟随。
4. 表情加强度。
5. 接 VR 和混合现实（见 [VR 接入方案](docs/03-VR接入方案.md)）。

## 授权与声明

- 工程里的数字人由 MetaHuman Creator 生成。按 Epic 的规定，这些角色和素材只能配合虚幻引擎使用，使用它们要遵守 [Unreal Engine 许可协议](https://www.unrealengine.com/eula)。
- Unreal® is a trademark or registered trademark of Epic Games, Inc. in the United States of America and elsewhere.
- Unreal® Engine, Copyright 1998 – 2026, Epic Games, Inc. All rights reserved.
- 本项目与 Epic Games 没有关联，也没有得到它的认可或支持。
- `Plugins/UnrealMCPToolkit` 是第三方插件，作者 Timur Ragimkhanov，采用 MIT 协议，版权归作者。协议全文在插件目录的 `LICENSE` 文件里。
