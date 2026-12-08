# Windows 双路预览

2026-12-08：从原 2026-12-03 GPU viewer 整理，移除本机私有 helper，要求显式传入设备序列号和输出目录。此移植版本只通过语法检查，未重新上板运行；原预览的已测结果不自动扩展到本版本。

要求 Windows、可用桌面和 SDL 加速渲染，Python 3.10+，ADB、PyAV、OpenCV、NumPy、pygame。建议独立虚拟环境。先在板端按 [交接文档](../docs/HANDOVER.md) 启动服务，再建立 ADB 端口转发。

```sh
python -m pip install -r host/requirements.txt
adb -s SERIAL forward tcp:18574 tcp:8554
python host/dual_viewer_gpu.py --serial SERIAL --output captures/session-001
```

SERIAL 替换为经 `adb devices` 确认的目标序列号；输出目录必须不存在。ADB 不在 PATH 时传 `--adb 完整路径`。启动此脚本只连接 RTSP、读取 V4L2 控件；它不负责启动板端服务，不自动写曝光或输出触发。

- `S`：保存两路图片和双路截图。
- `R`：开始/停止原生 H.264 MKV 录制，从关键帧开始。
- `W`：当前场景白平衡显示修正。
- `B`：双镜头完全遮黑后的显示黑位修正。
- `L`：保存主机显示 LUT 到本地配置。
- `Esc`：关闭预览；板端服务需单独停止。

显示 LUT 是测试场景下的主机修正，不是 RAW/ISP 正式标定；MKV 保留原编码视频，主机 LUT 不写进视频。RX、PTS 和 Display 帧率不同，不能用窗口刷新率替代相机实测帧率。脚本使用 `/dev/v4l-subdev4` 和 `9`，仅用于匹配镜像，不兼容其他枚举布局。
