# 证据索引

整理日期：2026-12-08。相同日期的不同实验分别标识，不把 RAW 采集、预览视频、外触发检查和逻辑分析仪捕获拼成一次实验。

## 2026-12-03：双路 1080p 原图与视频

| 文件 | 内容 |
| --- | --- |
| [双路截图](../media/2026-12-03/dual-ar0234-preview.png) | `windows-20261203-161109` 会话，161121 抓图；保留原始方向、RX/Display 和参数 |
| [Camera 0 原图](../media/2026-12-03/camera0.png)、[Camera 1 原图](../media/2026-12-03/camera1.png) | 1920×1080 原始单路抓图，未经旋转或画面加工 |
| [Camera 0 MP4](../media/2026-12-03/AR0234-camera0-1080p60-15sec.mp4)、[Camera 1 MP4](../media/2026-12-03/AR0234-camera1-1080p60-15sec.mp4) | 原导出样片，每路 899 帧；文件名中的 60 是目标档位，实测约 59.8826 fps |
| [历史导出校验](../validation/2026-12-03/video-validation.json) | 原始导出统计副本，文件路径已改成归档文件名 |
| [2026-12-08 视频复核](../validation/2026-12-03/video-recheck-timebase-20261208.json) | FFprobe 逐帧 PTS、尺寸、帧数、哈希及 FFmpeg 完整解码结果 |

## 2026-12-07：RAW 与 JY901S 软件事件

| 文件 | 内容 |
| --- | --- |
| [RESULTS.md](../validation/2026-12-07/RESULTS.md) | 原测量报告的仓库副本；修正归档路径和分发状态，数值与方法保持 |
| [summary.json](../validation/2026-12-07/summary.json) | 原始统计值，各 IMU 报文类型均保留 |
| [software-timestamps.jsonl](../validation/2026-12-07/software-timestamps.jsonl) | 从原 JSONL 导出的派生文件，保留全部相机/IMU 事件时间、序号与类型；移除串口原始 hex、报文 payload 和未解析尾部 |
| [software-recomputed.json](../validation/2026-12-07/software-recomputed.json) | 用仓库脚本从原始记录重新计算；与原统计逐项比较 |
| [software-summary-us.json](../validation/2026-12-07/software-summary-us.json) | 同轮结果的微秒单位表示；单位换算没有提高测量精度 |
| [软件关联分析代码](../scripts/analyze_software_sync.py) | 输入 JSONL，输出最近邻统计；不连接硬件、不输出触发 |

原始完整记录 `wt_sync_run62_20261207.jsonl` 保留在本地，不随仓库分发；其 SHA-256 为 `019351dd11308fc889ca5b35e981f5248f2d96674b1127e51c453b7e52f606bc`。仓库时间戳文件是明确标注的派生证据，不冒充原始文件；足以复算这里的相机帧数、序号及最近邻时间统计。

## 2026-12-07 08:17：外触发试验中的 STRB 记录

- [用户提供的截图](../media/2026-12-07/external-trigger-strb-081708.png)：08:17:08、1 MHz / 20 s，局部光标读数约 55 µs。
- [原始 DSL](../validation/2026-12-07/trigger-strb-20261207-081708.dsl)：SHA-256 `bbbdeade0d838383a51434719fcdbd8fe0e2faff7df5ce7685357b0e32def81f`。
- [既有波形分析摘要](../validation/2026-12-07/trigger-strb-20261207-081708.json)：两路 STRB 各 999 个上升沿，约 49.9625 Hz；Channel 3 为 18 个约 1 Hz / 5 ms 脉冲，每个完整脉冲间隔有 49～50 个 STRB。该摘要来自本地保存的 `analyzer-20261207-081708/analysis.json`，本次核对文件头并归档，未将其称为重新解码原始 DSL。
- [板端阶段结果](../validation/2026-12-07/trigger-result-081701.json)、[帧日志复算摘要](../validation/2026-12-07/external-trigger-camera-counters-081701.json)：1 Hz 阶段 31.04 s 各 1551 帧；区别于晚间 21.04 s 各 1053 帧的检查。

## 2026-12-07 晚间：外触发检查与 STRB/JY931 波形

| 文件 | 内容 |
| --- | --- |
| [trigger-result.json](../validation/2026-12-07/trigger-result.json) | 1 Hz 配置检查未通过，1053/1053 帧；移除无关网络 dmesg，关键配置、计数和失败状态保留 |
| [strb-analysis.json](../validation/2026-12-07/strb-analysis.json) | 18:33:55 波形的 D1−D0 相位统计；没有生成外触发 |
| [上升沿 CSV](../validation/2026-12-07/strb-rising-pairs.csv)、[下降沿 CSV](../validation/2026-12-07/strb-falling-pairs.csv) | 双路逐次边沿时间和差值，含全部离群点 |
| [原始 DSL](../validation/2026-12-07/DSLogic-U2Basic-la-261207-183355.dsl) | DSView 捕获，5.0000384 s，20 MHz；原文件字节保持 |
| [波形裁剪图](../media/2026-12-07/ar0234-strb-waveform.png)、[完整截图](../media/2026-12-07/JY931-waveform-original.png) | 用于查看采集设置和三路信号，不单凭截图读取统计量 |
| [JY931-summary.json](../validation/2026-12-07/JY931-summary.json) | STRB 与最近同类型有效 UART 报文发送起点的统计 |
| [JY931 D0 CSV](../validation/2026-12-07/JY931-D0-pairs.csv)、[D1 CSV](../validation/2026-12-07/JY931-D1-pairs.csv) | 每通道四种 IMU 报文的逐次配对 |
| [edges-recomputed.json](../validation/2026-12-07/edges-recomputed.json) | 仓库脚本根据 CSV 复算，检查 CSV 时间列和差值一致性 |
| [离线 HTML 证据页](../validation/2026-12-07/JY931-evidence.html) | 下载仓库后用浏览器打开；GitHub 不直接执行该 HTML |

原始 DSL SHA-256：`77eda29b1c46649191abff0877cdbb88b3e8bd39d1dc2b201cd4a1f317848636`。

同日早些时候的 [STRB 排查记录](../validation/2026-12-07/STRB-DIAGNOSIS-20261207.md)、[板端 GPIO 接收集成记录](../validation/2026-12-07/STRB-INTEGRATION.md) 作为历史说明保存。晚间分析仪看到波形不等于 STRB 已接回主板 GPIO；两份记录的阶段不能混淆。

## 实物与厂家资料

- [双路模组及排线连接](../media/hardware/dual-ar0234-fpc-board.jpg)、[STRB/TRG/GND 位置照片](../media/hardware/ar0234-strb-trg-connectors.jpg)：来源为 2026-12-03 安装资料包，原始拍摄日期未独立确认。
- [WT-Rock 接口图](../media/2026-12-07/wt-rock-camera-power-ports.png)：产品资料图；目录日期不代表拍摄日期。
- [AR0234 简介](../references/manufacturer/AR0234CS.pdf)、[模组机械接口图](../references/manufacturer/DECXIN-3478V1-123deg.pdf)：供应商资料副本，非完整上电/寄存器手册。

## 完整性与分发

全部分发文件列于 [SHA256SUMS](../SHA256SUMS)，仓库自检见 [scripts/README.md](../scripts/README.md)。原始 MP4、PNG、JPG、DSL、PDF 复制后保持字节不变；JSON 中的主机绝对路径改为仓库文件名，移除无关日志的情况在此明确标注。完整固件、私有驱动、原始串口 payload、采购隐私及访问凭据未分发。
