---
layout: home
title: Puck 文档
hero:
  text: 运行在你自己机器上的个人智能体。
  tagline: 由你的服务器思考、使用工具并保存对话，浏览器、iPhone 和 Linux 上看到的是同一个 Puck。关闭 App 后它仍会继续工作；它的记忆保存在你能阅读的文件中，执行无法撤销的操作前会征求你的同意。采用 GPL-3.0-or-later 许可证。
  actions:
    - theme: brand
      text: 安装服务器
      link: https://github.com/FelixSteindorff/PuckAgent/blob/main/server/README.md
    - theme: alt
      text: 分别部署各个部分
      link: /zh/self-hosting
    - theme: alt
      text: GitHub
      link: https://github.com/FelixSteindorff/PuckAgent
---

文档里的技术名词可查阅[术语表](glossary.md)。给使用者的三页简短说明只有英文：[上手](../getting-started.md)、[Puck 能做什么、可以做什么](../what-puck-can-do.md)、[连接服务](../connecting-services.md)。

## 安装 {#install}

| | |
|---|---|
| **服务器** | 在 Debian 13 或较新的 Ubuntu 上运行 `sudo bash server/install.sh`，会装好智能体、网页版和供设备登录的中继 · [说明](../../server/README.md) |
| **网页版** | 打开安装程序显示的链接 |
| **Linux** | 从 1.1.0 起，[发布页](https://github.com/FelixSteindorff/PuckAgent/releases/latest)提供适用于 x64 的 `.deb`、`.rpm` 和压缩包 · [安装说明（英文）](../desktop.md#packages) |
| **iPhone** | [TestFlight 公开测试版](https://testflight.apple.com/join/WqaHE1qv)；Apple 会先审核每个新版本，所以它可能比服务器的新版本稍晚 · [自行构建](../../release/README.md) · [iPhone 版](ios.md) |
| **Android** | 代码在仓库中，目前只自动构建，还没有在真实设备上试用 |
| **Windows、macOS** | 还没有应用，可以在浏览器中使用网页版 |

目前有现成版本的是服务器、Linux 应用和 iPhone 应用。

[哪些数据会离开设备](privacy.md) · [使用自己的模型 key](own-key.md) · [各台设备上的同一个 Puck](every-device.md) · [全部设置](configuration.md)

## 这些页面的来源 {#where-these-pages-come-from}

Puck 基于 [nanoMuse](https://github.com/nano-muse/nanoMuse) 1.0.12，是独立的项目。这里的大多数页面最初为 nanoMuse 编写。使用指南已改用 Puck 的名称和地址，其中 1.1.0 之前的版本号是 nanoMuse 的。研究、设计以及 1.1.0 之前的发布说明属于 nanoMuse，保留原名。

如果在论文中引用，请引用 nanoMuse 的论文：*nanoMuse: An Open-Source Personal Agent for Every Device You Own*，[arXiv 2610.08699](https://arxiv.org/abs/2610.08699)。
