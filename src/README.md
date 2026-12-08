# 内部二次开发源码范围

整理日期：2026-12-08。

- `controls/wt_camera_control.c`：标准 V4L2 控件工具，保留原 SPDX MIT。通过驱动控件读取/设置曝光、增益，不直接访问 I²C/GPIO。
- `rtsp-reference/`：历史双路 RTSP / 时间戳相关参考源码，仅用于继续开发。使用 Rockchip MPI 与 RTSP 库；头文件、OEM ABI 和完整构建依赖不随本片段提供，不能称为可从零重建运行二进制的完整源码包。
- `../runtime/board-snapshot/`：从交付 IMG 中提取的真实运行文件，SHA-256 见 `../handover/image-runtime-manifest.json`。不自动覆盖系统。

标准控制工具可在匹配 AArch64 Linux sysroot 下编译：

```sh
aarch64-linux-gnu-gcc -O2 -Wall -Wextra src/controls/wt_camera_control.c -o wt-camera-control
```

本命令仅针对该独立控制工具，不是完整相机、内核、ISP 或 IMG 构建命令。镜像中现有二进制来自历史构建，未在这次交接中重编。

仍需交接：完整匹配 BSP/SDK、Linux 基线和配置、板级 DTS、Rockchip MPI/RTSP headers 与库来源、内核/驱动构建命令及每次实验 boot 哈希。私有 AR0234 驱动源码本次不上传；依法需要提供的对应源码范围应另外确认。
