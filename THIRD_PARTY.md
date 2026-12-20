# 上游项目与许可证

本仓库提供 Docker 构建、启动和诊断代码，采用 [GNU Affero General Public License 第 3 版或更新版本](LICENSE)（`AGPL-3.0-or-later`）。各上游项目保留其原作者署名和许可。

## 运行时依赖

- [BeiChenStanly/Terracotta-server v0.1.1](https://github.com/BeiChenStanly/Terracotta-server/tree/v0.1.1) 是面向独立 Minecraft 服务端的第三方项目。本仓库使用其未修改的 Linux 发行程序，许可为 [AGPL-3.0-or-later](https://github.com/BeiChenStanly/Terracotta-server/blob/v0.1.1/Cargo.toml)。本仓库的 [LICENSE](LICENSE) 包含同一版许可全文。
- 该发行程序内嵌 [burningtnt/EasyTier v2.5.0-terracotta.2](https://github.com/burningtnt/EasyTier/tree/v2.5.0-terracotta.2)。网络连接和转发由其中的 EasyTier 进程完成。
- 容器构建使用 [Docker 官方 Python 镜像](https://hub.docker.com/_/python) 的 `3.13-slim-trixie` 标签。基础镜像中的软件包分别适用各自的许可证。

[构建脚本](upstream/fetch_server.py) 在提取前校验下列文件。仓库不随附上游二进制、Docker 镜像或 Minecraft 游戏文件。

| 平台 | v0.1.1 发行文件 | SHA-256 |
| --- | --- | --- |
| linux/amd64 | [terracotta-server-linux-x86_64.tar.gz](https://github.com/BeiChenStanly/Terracotta-server/releases/download/v0.1.1/terracotta-server-linux-x86_64.tar.gz) | `712612df0929d7ec607362ac1ec42c04f6218d546522b26deb5ccdb36a02f494` |
| linux/arm64 | [terracotta-server-linux-aarch64.tar.gz](https://github.com/BeiChenStanly/Terracotta-server/releases/download/v0.1.1/terracotta-server-linux-aarch64.tar.gz) | `59d88a9db66f7526d96c972a7246819a0a7bdd946f7d8a1cd9b5032cc80c350c` |

如需再次分发容器镜像，请同时核对其中各组件的许可与对应源码的提供要求。

## 兼容性参考

- [burningtnt/Terracotta](https://github.com/burningtnt/Terracotta) 提供陶瓦联机客户端。房间探测依据[客户端的房主发现和握手流程](https://github.com/burningtnt/Terracotta/blob/v0.4.2/src/controller/rooms/scaffolding/room.rs#L234-L350)。
- [HMCL](https://github.com/HMCL-dev/HMCL) 提供启动器。可选的节点发现使用 [HMCL 的公开节点目录](https://github.com/HMCL-dev/HMCL/blob/main/HMCL/src/main/java/org/jackhuang/hmcl/terracotta/TerracottaNodeList.java)，只接收白名单中的地址格式。

本仓库由社区独立维护，与上述项目以及 Mojang、Microsoft 无官方关联。
