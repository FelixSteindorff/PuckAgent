# 桌面应用

Linux 上的一个窗口，显示你自己服务器的网页应用。Puck 在服务器上思考；应用只负责显示，除非你打开[助手](#the-helper)，否则不在这台电脑上执行任何操作。它有两种形式，在磁盘上名称不同：发布页的[安装包](#packages)叫 `puck-app`，自己构建的预览版叫 `puck-preview`。

Windows 和 macOS 目前没有应用，可以在任意浏览器中打开服务器的网页应用。

本页是概要，完整说明见[英文页面](../desktop.md)。

## 目前还做不到的 {#open}

- **这台电脑的鼠标、键盘和屏幕**。服务器上的智能体看不到这里的屏幕，也不能在这里点击或输入。助手可以读写文件、运行命令和打开内容。
- **这台电脑上的编程助手**（Codex、Claude Code、Cursor）。服务器只显示和运行[与它装在同一台机器上的助手](coding-agents.md)。
- **不开应用也能工作**。助手只在应用运行时工作。
- **Windows 和 macOS**。
- **中继运营者的通知**。iPhone 和 Android 应用会显示，网页应用和这个应用不显示。

相关计划见 [desktop-thin.md（英文）](../desktop-thin.md#stages)。

## 从以前的桌面应用过来 {#former-app}

1.1.0 及之前有另一个桌面应用，支持 Linux、Windows 和 macOS，在电脑上运行自己的智能体。它不再构建，也不再更新。最后的状态是 1.1.0：[代码](https://github.com/FelixSteindorff/PuckAgent/tree/v1.1.0/harness)、[当时的说明](https://github.com/FelixSteindorff/PuckAgent/blob/v1.1.0/docs/zh/desktop.md)。

它的任何内容都不会被删除。已安装的应用仍在，照常启动；数据仍在 `~/.nanomuse/desktop`（可由 `NANOMUSE_DESKTOP_HOME` 改到别处）。新应用不读取也不修改这个文件夹。需要的内容请手动带走，之后由你自己删除两者：

- **对话**：两端使用同一账号并开启同步时，对话已在服务器上。首次登录的服务器只取回最新的 300 条消息，所以请先比较两边的列表。电脑上的对话在 `sessions`。
- **自己的技能**：在 `skills`，每个技能一个文件夹。把 `SKILL.md` 的文字粘贴到网页应用的「技能」中。
- **资源库的文件**：在 `~/nanoMuse/Library`。想放到服务器上的，附加到消息里发送。
- **记忆**：随账号同步。只在这台电脑上的内容在 `nanomuse/rooms.json`。
- **例程**：以前在电脑上运行。请让服务器上的 Puck 重新设置，并先在旧应用中关闭，否则会执行两次。
- **连接器和 ChatGPT 登录**：在服务器上重新登录。以前在电脑上作为程序运行的工具，现在需要在服务器上运行。

这个文件夹里还有密钥和登录信息，用完后请删除。

## 发布页的安装包 {#packages}

从 1.1.0 起，[发布页](https://github.com/FelixSteindorff/PuckAgent/releases/latest)提供 x64 版本。`<version>` 代表版本号，例如 `1.1.0`。

- **Debian、Ubuntu**：`sudo apt install ./Puck-<version>-linux-x64.deb`
- **Fedora**：`sudo dnf install ./Puck-<version>-linux-x64.rpm`
- **其他系统**：把 `Puck-<version>-linux-x64.tar.gz` 解压到固定位置，用 `./puck-app` 启动，用 `./menu-entry.sh` 添加菜单项。Ubuntu 24.04 及更新版本请使用 `.deb`。

安装包没有签名，校验值在旁边的 `SHA256SUMS.txt` 中。应用不会自行更新：在旧版上直接安装新版即可。`sudo apt remove puck-app` 或 `sudo dnf remove puck-app` 会移除应用，设置保留在 `~/.config/puck-app`。

以安装包形式安装的[旧桌面应用](#former-app)也位于 `/opt/Puck`，因此要先移除它，apt 或 dnf 才会安装新应用。旧应用的数据会保留。

## 预览版 {#puck-preview}

`release/linux-preview.sh` 构建并为当前用户安装，用 `puck-preview` 启动。`--build` 只构建，`--install` 只安装，`--remove` 移除。它与安装包的设置各自独立，可以同时使用。

## 窗口

第一页要求填写登录链接或服务器地址。互联网地址必须使用 https；家庭网络中的 http 地址会先提醒再确认。窗口只显示这一台服务器，其他链接在浏览器中打开。关闭窗口后 Puck 仍在后台运行，「Puck」菜单中的「退出」（Ctrl+Q）才会结束它。通知、开机启动、全局快捷键和面板图标都在应用的设置中（Ctrl+逗号）。窗口、问题和通知都可以用读屏软件阅读。

购买和彻底删除的 [PIN 确认](../desktop.md#the-pin-for-buying-and-deleting)会打开应用自己的小窗口。

## 助手：在这台电脑上执行的步骤 {#the-helper}

设置中的「Puck 可以使用这台电脑」默认关闭。打开后，应用的一个小程序会执行服务器请求的单个步骤：列出、读取和写入文件，运行命令，打开内容，显示通知。它不思考，也不含模型。

由这台电脑自己判断每个步骤，不听信服务器的说法。发送、购买、彻底删除和危险命令，在任何级别每次都会询问；存放密码和密钥的位置始终关闭。文件被替换前会保留副本 30 天。你可以在电脑上用键盘回答，也可以在手机上回答。规则和它能防住什么、防不住什么，见[英文页面](../desktop.md#the-helper-steps-on-this-computer)。
