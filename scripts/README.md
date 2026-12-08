# 离线分析工具

这些脚本只读归档文件，不连接硬件、不发触发或串口数据。依赖 Python 3.10+ 标准库；视频复核另需 FFmpeg / FFprobe。以下命令在仓库根目录运行。

| 脚本 | 输入 | 输出 |
| --- | --- | --- |
| `analyze_software_sync.py` | 相机/IMU 时间戳 JSONL | 两路帧计数、帧率、序号缺口、DQBUF/read 最近邻事件差 |
| `analyze_edge_pairs.py` | 双路 STRB 与 JY931 配对 CSV | D1−D0、各报文类型 STRB−UART 起始位的中位数、范围、P95 |
| `verify_videos.py` | 两段原始导出 MP4 | 文件哈希、逐帧 PTS/尺寸/帧数及完整解码结果 |
| `verify_repository.py` | 本仓库 | 文件哈希、相对链接、JSON、统计复算和关键证据一致性检查 |

```sh
python -I scripts/analyze_software_sync.py \
  validation/2026-12-07/software-timestamps.jsonl --output software-result.json

python -I scripts/analyze_edge_pairs.py \
  validation/2026-12-07 --output edge-result.json

python -I scripts/verify_videos.py media/2026-12-03 --output video-result.json

python -I scripts/verify_repository.py
```

输出使用独占创建，已有文件不会被覆盖。分析结果保留正负号：软件差是相机 DQBUF 完成减最近同类型 IMU read 完成；边沿差是 STRB 减 UART 报文首字节起始位，D1−D0 则正值代表 D1 较晚。离线最近邻允许未来事件，不保证实时因果性。

`software-timestamps.jsonl` 是完整原始 JSONL 的派生文件，只移除原串口字节和传感器 payload，全部相机/IMU 事件时间保留。脚本仍支持完整原始 JSONL；处理完整记录时可加 `--timestamps-only-output 新文件.jsonl` 导出同种格式。默认去掉 2 秒预热并统计 60 秒，使用参数可变更窗口。

视频校验保留输入时间基准：`-fps_mode passthrough -enc_time_base demux`。这样不会将约 59.88 fps 输入强行量化到输出时间基准；不改写原始 MP4。

## 复核结果

2026-12-08，已对原始 JSONL 复算，并对其无 payload 派生文件再次复算；双路 3592/3593 帧及所有原报告统计相符。STRB/JY931 CSV 的各项统计也与原 JSON 对应。两段 MP4 各解出 899 帧、首末 PTS 跨度 14.996 s，源时间基准下完整解码 stderr 为空。

这些是既有数据的离线复核，不是新的实板采集，也不提高曝光或 IMU 采样同步精度。
