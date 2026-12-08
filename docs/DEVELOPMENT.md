# 二次开发入口

**整理日期：** 2026-12-08。上游链接与分支已核对；各平台代码的 WT-Rock 兼容性须按 BSP、设备树及硬件分别验证。

## 现有 AR0234 工程

1. [DECXIN-3478V1 · Luckfox Pico Zero RV1106G3](https://github.com/witrobotWork/DECXIN-3478V1/tree/Luckfox-Pico-Zero-rv1106G3)
   Luckfox Pico Zero / RV1106G3 单目 AR0234 点亮和模组集成资料。**该平台的 DTS、CSI 拓扑、电压和实测不能视为 WT-Rock RV1126B 结果。**
2. [ar0234-aura-dual-camera-validation](https://github.com/witrobotWork/ar0234-aura-dual-camera-validation)
   Luckfox Aura / RV1126B 双 AR0234 双路预览及短时测试。该仓库针对 Aura 板型，虽然同属 RV1126B SoC，仍需单独核对 WT-Rock 的 PCB、设备树、I²C 路由、媒体拓扑和电气定义。
3. [DECXIN-3478V1 主仓库](https://github.com/witrobotWork/DECXIN-3478V1)
   含 Luckfox、Orange Pi CM5、RDK X5 等分支。使用分支前须核对目标板型和对应测试结果，不能把平台间数据合并。

## WT-Rock 开发原则

- WT-Rock 相机接口用 CSI0 / CSI1 标识；Linux `/dev/videoN` 号会随设备树、驱动和枚举顺序变化，必须以目标镜像媒体图确认。
- 对两个同为 `0x10` 的 AR0234，设备树必须将其挂到经过原理图核验的独立 I²C 路径，并分别连到正确的 CSI / D-PHY / CIF / ISP endpoint。
- 驱动、设备树、ISP IQ、预览程序、采集节点和启动服务是不同集成层；把单个驱动文件拷进目标系统不等于完成双摄移植。
- 开始构建或部署前，先取得匹配的 WT-Rock BSP/SDK、内核源树、基础 DTS、构建工具链及可回退镜像。只有 `.img` 时可检查二进制内容，但不能可靠重建完整可维护 BSP。
- 完整固件通过私有 Release 交接，Git 树含运行快照和参考用户态源码；完整 Rockchip SDK、私有驱动源码及独立厂家初始化表不在本包。请依据各上游仓库的 LICENSE / THIRD_PARTY_NOTICES 和适用的源码提供义务使用。

## 开发结果的证据门槛

每次移植至少记录：目标板/PCB 版本、镜像文件名与 SHA-256、内核版本、传感器模组版本、CSI0/CSI1 与 I²C/媒体拓扑、ISP IQ 来源、双路采集命令和原始日志、帧率/序号/错误计数、冷启动及长时间测试结果。
