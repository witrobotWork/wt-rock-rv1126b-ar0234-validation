# WT-Rock RV1126B · AR0234 / SC233HGS 验证与镜像归档

WT-Rock / RV1126B 双路 DECXIN-3478V1 / AR0234 测试数据与离线分析代码：双路 RAW 和视频验证、外触发检查、STRB 相位统计、相机—IMU 软件时间关联。

**记录日期：2026-12-03、2026-12-07；归档与复核：2026-12-08。** 本仓库用于内部研发交接：完整固件通过同仓库私有 Release 分发，Git 树保存镜像运行文件快照、PC 预览与离线分析源码。完整 BSP/私有传感器驱动不在本包。硬件连接按 CSI0 / CSI1 标识；原始数据沿用当次 `/dev/video0`、`/dev/video11`、D0/D1 标识，不凭编号推定映射。

## 相机类型入口

| 类型 | 镜像、参数及程序 |
| --- | --- |
| AR0234 | 本文原有 AR 验证资料及 [AR 固件](firmware/README.md) |
| SC233HGS | [独立 SC 镜像与画质参数](sc233hgs/README.md) |

## 内部交接快速入口

1. [下载固件与校验](firmware/README.md)（内部 UNSIGNED 候选，未全新烧录验收）。
2. [板端版本核对、双摄启动/停止、ADB 预览与回退](docs/HANDOVER.md)。
3. [Windows 双路同窗、拍照和录像](host/README.md)。
4. [配套运行文件哈希](handover/image-runtime-manifest.json)及[接手验收清单](handover/STATUS.md)。
5. [二次开发源码及缺少的完整 BSP 依赖](src/README.md)。

## 实测配置与结果

| 项目 | 配置 / 结果 |
| --- | --- |
| 主板 / 系统 | WT-Rock，RV1126B-COREPCB V10；Linux 6.1.141，AArch64 |
| Sensor | 两颗 DECXIN-3478V1 / AR0234；预览实体 `4-0010`、`1-0010` |
| 双路 RAW | 2026-12-07，1920×1200 BA10；60 s，3592 / 3593 帧，59.8667 / 59.8833 fps；序号跳号与 V4L2 ERROR 标记均为 0 |
| 双路视频 | 2026-12-03，每路 1920×1080，899 帧，首末 PTS 跨度 14.996 s，约 59.8826 fps，完整解码通过 |
| 双路 STRB | 2026-12-07，20 MHz，193 对上升沿；D1−D0 中位数 407.4 µs，范围 350.4～7931.25 µs；本轮未生成外部触发 |
| 08:17 外触发与 STRB | 1 MHz / 20 s 波形中已记录约 1 Hz、5 ms 触发候选脉冲及两路约 50 Hz STRB；两路各 999 个上升沿，Channel 2−1 中位数 78 µs，范围 −300～284 µs；截图约 55 µs 是局部光标读数 |
| 一触发一帧检查 | 08:17 板端 31.04 s 两路各 1551 帧，约 49.97 fps，未跟随 1 Hz 出帧；18:08 另一轮 21.04 s 各 1053 帧。同日早间已有独立触发波形记录，不应概括为“从未测过 TRG 边沿” |
| JY901S 软件事件关联 | 0x51 中位数 −611.19 / −593.25 µs，绝对差 P95 2363.45 / 2363.20 µs；DQBUF 完成减最近 UART read 完成 |
| JY931 / STRB 事件关联 | 0x52 中位数 +10.65 / −27.10 µs，绝对差 P95 466.05 / 462.97 µs；STRB 上升沿减最近 UART 报文发送起点 |

这些是各自测量窗口的观测值。STRB 相位、软件最近邻配对和两个视频同时显示都不能直接当作曝光—IMU 内部采样同步精度；60 秒 RAW 结果略低于每路 60 fps。具体方法与统计范围见 [验证结果](docs/VALIDATION.md)、[外触发与 STRB](docs/TRIGGER.md)、[相机—IMU 时间关联](docs/SOFTWARE-SYNC.md)。

镜像与实验对应关系：12-03 固件不含 12-07 外触发候选；镜像打包通过不等于此前所有测试都在该完整 IMG 冷启动上通过。

## 目录结构

```text
firmware/                 私有 Release 完整 IMG 链接与哈希
runtime/                  从对应镜像提取的运行快照（非通用安装包）
host/                     显式设备选择的 Windows 预览源码
src/                      V4L2 控制工具及 RTSP 历史参考源码
handover/                 版本对应清单、缺口和接手验收
scripts/                  离线时间戳分析、CSV 复算、视频校验、仓库自检
validation/2026-12-03/     双路 MP4 导出统计与复核结果
validation/2026-12-07/     时间戳 JSONL、统计 JSON、逐次 CSV、原始 DSL
validation/               归档来源及文件变换说明
docs/                     硬件、开发、实测、证据与测量范围说明
media/hardware/           双模组、FPC 和 STRB/TRG/GND 实物照片
media/2026-12-03/          双路预览、单路原图、两段原导出 MP4
media/2026-12-07/          波形截图和产品接口图
references/manufacturer/  AR0234CS 简介、DECXIN-3478V1 机械接口图
.github/workflows/        仓库完整性和统计复算检查
```

## 运行离线分析

依赖 Python 3.10+。脚本仅处理文件，不连接板卡、不输出 GPIO 或串口数据。输出文件必须不存在。以下命令在仓库根目录执行：

```sh
python -I scripts/analyze_software_sync.py \
  validation/2026-12-07/software-timestamps.jsonl --output software-result.json

python -I scripts/analyze_edge_pairs.py \
  validation/2026-12-07 --output edge-result.json

python -I scripts/verify_repository.py
```

视频复核另外需要 FFmpeg / FFprobe：

```sh
python -I scripts/verify_videos.py media/2026-12-03 --output video-result.json
```

脚本不依赖厂家 SDK。驱动重编译和板端复现需要匹配 WT-Rock 的 BSP、设备树、内核 ABI、ISP 组件及运行镜像；本仓库不提供未经核验的刷机/寄存器写入步骤。参见 [脚本说明](scripts/README.md)。

## 图片与视频

| 双路模组与 WT-Rock | STRB / TRG / GND 与 FPC |
| --- | --- |
| ![双路相机排线](media/hardware/dual-ar0234-fpc-board.jpg) | ![模组背面接口](media/hardware/ar0234-strb-trg-connectors.jpg) |

实物照片来源：2026-12-03 安装资料包；原始拍摄时间未独立确认。插拔 FPC 前断电。

![双路 1080p 预览](media/2026-12-03/dual-ar0234-preview.png)

2026-12-03：原始预览截图保留画面方向及应用 RX / Display 指标。

- [Camera 0 原图](media/2026-12-03/camera0.png) · [Camera 1 原图](media/2026-12-03/camera1.png)
- [Camera 0 MP4，约 15 秒](media/2026-12-03/AR0234-camera0-1080p60-15sec.mp4) · [Camera 1 MP4，约 15 秒](media/2026-12-03/AR0234-camera1-1080p60-15sec.mp4)
- [视频帧数 / PTS / 解码复核](validation/2026-12-03/video-recheck-timebase-20261208.json)

![双路 STRB 与 JY931 TX](media/2026-12-07/ar0234-strb-waveform.png)

2026-12-07 18:33:55：D0/D1 为相机 STRB，D2 为 JY931 TX；5 s、20 MHz。数值来自 [逐次边沿 CSV](validation/2026-12-07/strb-rising-pairs.csv) 和 [统计 JSON](validation/2026-12-07/strb-analysis.json)，完整记录见 [原始 DSL](validation/2026-12-07/DSLogic-U2Basic-la-261207-183355.dsl)。

### 08:17 外触发试验记录

![08:17 外触发试验中的双路 STRB](media/2026-12-07/external-trigger-strb-081708.png)

2026-12-07 08:17:08，1 MHz / 20 s。截图显示的是双路 STRB 局部边沿；完整原文件还记录了 Channel 3 的约 1 Hz 触发候选脉冲。[原始 DSL](validation/2026-12-07/trigger-strb-20261207-081708.dsl) · [波形统计](validation/2026-12-07/trigger-strb-20261207-081708.json) · [板端计数](validation/2026-12-07/external-trigger-camera-counters-081701.json)。触发脉冲被观测到与相机按每脉冲出一帧是两个不同判据，详见 [触发测试](docs/TRIGGER.md)。

## 二次开发与参考工程

- [Luckfox Pico Zero / RV1106G3 单目 AR0234](https://github.com/witrobotWork/DECXIN-3478V1/tree/Luckfox-Pico-Zero-rv1106G3)
- [Luckfox Aura / RV1126B 双 AR0234](https://github.com/witrobotWork/ar0234-aura-dual-camera-validation)
- [Orange Pi CM5 分支](https://github.com/witrobotWork/DECXIN-3478V1/tree/orangepi-cm5)
- [RDK X5 分支](https://github.com/witrobotWork/DECXIN-3478V1/tree/rdk-x5)

以上为相关平台代码入口。各板的 I²C/CSI 路由、电压域、lane、时钟、媒体图与 ISP 依赖须单独核对；其他平台数据和四目描述不计入本仓库的 WT-Rock 双路结果。

## 文档索引

- [硬件与厂家资料](docs/HARDWARE.md)：模组图纸、实物、接口与资料范围
- [双路取流与视频验证](docs/VALIDATION.md)
- [外触发与 STRB 分析](docs/TRIGGER.md)
- [相机—IMU 软件关联及 UART 事件差](docs/SOFTWARE-SYNC.md)
- [二次开发依赖](docs/DEVELOPMENT.md)
- [证据与来源索引](docs/EVIDENCE.md)
- [测量范围](docs/SCOPE.md)
- [SHA-256 清单](SHA256SUMS)

精确淘宝采购链接、脱敏订单和厂家原始寄存器表未收录；不以开发驱动数组替代厂家文件。现有 [AR0234CS PDF](references/manufacturer/AR0234CS.pdf) 是 2 页产品简介，[DECXIN-3478V1 PDF](references/manufacturer/DECXIN-3478V1-123deg.pdf) 是机械接口图。

## 来源与许可

仓库为已授权的 Private 工程资料归档，保留现场原图、原视频和原波形。完整工程固件仅以本私有仓库 Release 附件交接；未单独分发私有驱动源码、完整 SDK、访问凭据或订单隐私。供应商文件和第三方开发工程保留各自权利；不为整个混合归档擅自指定统一开源许可证，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
