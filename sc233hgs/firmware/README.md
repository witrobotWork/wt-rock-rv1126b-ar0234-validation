# SC233HGS 当前板端系统归档 · 2026-12-11

[下载 SC 专用固件与参数包](https://github.com/witrobotWork/wt-rock-rv1126b-ar0234-validation/releases/tag/sc233hgs-snapshot-20261211)。AR 固件见仓库原有 [AR 入口](../../firmware/README.md)。

固件：`WT-Rock-RV1126B-DUALSC-SNAPSHOT-20261211-PUBLIC-CANDIDATE-UNSIGNED.img.gz`；解压后得到可供 Rockchip 固件工具使用的 RKFW `.img`，不是把 `.gz` 直接烧录。解压前后均可按 [SHA256SUMS](SHA256SUMS) 校验。

- 原始 IMG 大小：2020756042 字节。
- 原始 IMG SHA-256：`5c0e850c7116a4907ac7a8ad5e64d854cbdd45971a87d2994ea34223caa7b18b`。
- 来源：2026-12-11 当前板端冻结文件系统后完整回读，并与板端计算的 SHA-256 比对一致。保留当前 boot、uboot、recovery、SC 模组及 profile；打包所需 Loader、parameter 和 package-file 来自同板型原工程基线。
- 状态：ext4 检查、厂商工具打包/解包、独立组件字节/分区边界与 RKFW MD5 校验通过；未烧录本次重封装固件，未做其冷启动验收。
- 公开副本：保留 SC 驱动和相机配置，清除网络凭据、SSH 密钥、个人日志、旧口令与 OEM 示例媒体；重新建立文件系统以排除删除文件残留。原样快照只在本地 H 盘保存。
- 所有账号的旧密码哈希已锁定。首次使用需在受控环境通过本地 ADB 设置新密码，例如 `adb shell passwd root`；SSH 主机密钥由首次启动服务重新生成。
- 当前两颗 SC 控制值曝光均为 1024 行，详见 [当前参数](../parameters/current-board/build.json)。没有运行中的相机采集/ISP 调色进程；历史试验增益并非默认值。

本镜像是 UNSIGNED 工程归档；包含原工程系统组件，不附带整个混合镜像的统一开源许可。原厂组件权利保持原状。
