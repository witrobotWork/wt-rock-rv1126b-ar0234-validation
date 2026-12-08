# AR60-COLOR-20261203 内部研发交接候选

日期：2026-12-08。仅限有权限的内部研发成员，不是客户发布版。

附件：WT-Rock-RV1126B-AR60-COLOR-20261203-CANDIDATE-UNSIGNED.img
大小：2020282954 字节。
SHA-256：be3cf80ec15bde57caf7a429fc7b0cc8fa2ab27ef501e0b01fb6086514465646

记录状态为 OFFLINE_PACKAGE_VERIFIED_NOT_FLASHED：已核对完整镜像哈希、rootfs 中相机运行入口和配套文件；本完整镜像全新刷入、冷启动、双路相机及其他外设仍需接手实板验收。不要把之前在运行板上完成的双路视频测试直接等同于此完整 IMG 已烧录通过。

不含后续外触发诊断候选。12-07 的触发/STRB 测量属于其他运行状态。保留 UNSIGNED 和 CANDIDATE 命名，不用于量产。

仓库 docs/HANDOVER.md 给出板端身份检查、systemd 启停、ADB RTSP 预览、参数回读、回退与接手验收。runtime/board-snapshot 为此镜像的只读提取文件；host/ 提供已移除本机 helper 的 Windows 双路预览代码，改版仅语法检查，未新上板验证。

本工程镜像可能包含系统初始账号和网络设置，未完成全面凭据审计。仅在受控隔离网络中使用；初始登录方式通过内部授权渠道交接，首次使用更新凭据。不要转为公开。
