# 内部研发交接：固件与双摄启动

日期：2026-12-08。受众：WT-Rock 内部研发、接手联调人员。本页不替代全新烧录验收。

## 固定交付版本

- 固件：`WT-Rock-RV1126B-AR60-COLOR-20261203-CANDIDATE-UNSIGNED.img`
- 大小：2020282954 字节。
- SHA-256：`be3cf80ec15bde57caf7a429fc7b0cc8fa2ab27ef501e0b01fb6086514465646`
- [私有仓库 Release 下载](https://github.com/witrobotWork/wt-rock-rv1126b-ar0234-validation/releases/tag/ar60-color-20261203-internal)
- 打包原记录：`OFFLINE_PACKAGE_VERIFIED_NOT_FLASHED`；不是量产镜像，不声称全新烧录已通过。打包记录明确 `trigger_candidate_included=false`。
- 2026-12-07 外触发/STRB 测量所用运行环境有后续诊断改动，**不能用这个 12-03 固件直接代表那次触发实验**。

使用组织授权账号下载；不公开镜像。工程镜像可能带系统初始账号及网络设置，交接者须隔离网络、按内部渠道确认登录方式并更新凭据；本仓库不公布密码。

## 烧录与回退

烧录会覆盖板端系统和数据。先备份业务数据、当前可用完整镜像、板端 boot/配置以及哈希。没有已确认可启动回退镜像时不要覆盖现板。确认 WT-Rock 板型和 CSI0/CSI1 断电连接，按对应 WT-Rock Rockchip USB 恢复流程进入 MASKROM，用 RV1126B 匹配的 Rockchip 下载工具加载本完整 IMG，核对文件名和 SHA-256 后再执行固件升级。

本仓库不捆绑来源未核实的烧录工具或驱动。传输完成不代表启动、双摄和外设验收通过；不要把此 IMG 写入单独 boot 分区。首次烧录结果需按本文最后的验收清单另行留证。

## 板端身份检查

以下命令在板端 shell 执行，要求已授权的管理员权限；不自动扫描或连接设备。

```sh
cat /etc/wt-rock-image-build
cat /etc/wt-rock-camera-profile
uname -a
python3 -I -B /usr/local/lib/wt-ar60/check.py
/usr/local/bin/wt-camera-control --list
```

镜像内检查程序要求 `dual-ar0234`、驱动 `four_lane_fps=60`，以及 `/dev/v4l-subdev4 = m01_b_ar0234 1-0010`、`/dev/v4l-subdev9 = m00_b_ar0234 4-0010`。不匹配时停止；不要修改断言强行启动。

## 启动双路相机

先确认无人占用相机、没有另一个 RAW/RTSP/IMU 联合采集程序。下面会启动 ISP/编码并应用曝光 1464 行、模拟增益 16（非微秒单位）。

```sh
systemctl start wt-ar60-aiq.service
systemctl start wt-ar60-stable.service
systemctl --no-pager --full status wt-ar60-aiq.service wt-ar60-stable.service
journalctl -u wt-ar60-aiq.service -u wt-ar60-stable.service -n 100 --no-pager
```

实际镜像 unit 的编码入口是：

```text
LD_LIBRARY_PATH=/usr/local/lib/wt-ar60
/usr/local/lib/wt-ar60/dual-rtsp-timestamped 1920 1080 60 12000
```

优先用 systemd 启动，避免手动重复运行两份编码程序。`60` 是目标配置而非保证实测帧率；该服务没有随本交接改成开机自启。

## 电脑预览

电脑安装 Android platform-tools 的 ADB。先执行 `adb devices`，明确目标序列号；多设备不得选第一台。将 SERIAL 换成明确的目标序列号：

```sh
adb -s SERIAL forward tcp:18574 tcp:8554
ffplay -rtsp_transport tcp rtsp://127.0.0.1:18574/live/0
```

第二个终端查看另一路：

```sh
ffplay -rtsp_transport tcp rtsp://127.0.0.1:18574/live/1
```

如需双路同窗、S 拍照、R 录像、显示 LUT，使用 [host/README.md](../host/README.md)。RTSP 本身未配置认证，仅在受控网络/ADB 使用，不映射到公网。

## 曝光、增益与停止

先读取控件范围；修改前确认相机对应关系、记录旧值：

```sh
/usr/local/bin/wt-camera-control --get /dev/v4l-subdev4
/usr/local/bin/wt-camera-control --get /dev/v4l-subdev9
```

例如该模式的默认值可用下列命令设置（两路分别执行，按 readback 判断结果）：

```sh
/usr/local/bin/wt-camera-control --set /dev/v4l-subdev4 exposure 1464
/usr/local/bin/wt-camera-control --set /dev/v4l-subdev4 analogue_gain 16
```

不将其他模式的曝光行数直接套用。服务每次启动的 `apply.py` 会重新应用其默认值。停止时先关闭 PC 预览，再在板端执行：

```sh
systemctl stop wt-ar60-stable.service
systemctl stop wt-ar60-aiq.service
```

电脑清理这次建立的转发：

```sh
adb -s SERIAL forward --remove tcp:18574
```

## 文件对应与重新开发

`runtime/board-snapshot/` 是从此 IMG 的 rootfs 只读提取的运行文件，用于比对或备份，不是自动覆盖安装包。包含单位服务、检查/应用脚本、RTSP 二进制、配套 Rockit 库和控制工具；IQ 保留在镜像内。不要向别的 BSP 复制 OEM 库替换系统库。

`src/controls/` 保存标准 V4L2 控制工具源码；`src/rtsp-reference/` 是历史 RTSP 参考源码，**不能证明与此二进制可逐字节重建**。完整匹配 BSP、内核/设备树、Rockit/RTSP headers 与构建命令仍须继续交接，详见版本状态清单。

## 接手验收记录

接手者记录：固件 SHA-256、板号/模组版本、是否首次刷入、启动日志、身份检查输出、两路 RTSP 解码帧数和 PTS、重复启停、曝光增益回读、CSI/CIF/ISP 错误前后差分、温度及外设回归。保存日期和日志到新 `validation/YYYY-MM-DD/`。未做以上实板复测前，本 Release 始终是内部候选，不改写成通过版。
