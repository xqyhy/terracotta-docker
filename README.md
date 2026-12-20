# Terracotta HMCL Docker · 陶瓦联机

给已经在 Linux 宿主机运行的 Minecraft Java 服务器开一个陶瓦房间。服主从 Docker 日志里取联机码，玩家在 HMCL 的「陶瓦联机」里加入。MCSManager 继续管理游戏进程、存档和模组。

本仓库提供社区维护的 Docker 部署和诊断脚本，基于 [Terracotta-server v0.1.1](https://github.com/BeiChenStanly/Terracotta-server/tree/v0.1.1)，兼容 [Terracotta 陶瓦联机](https://github.com/burningtnt/Terracotta)。构建目标为 `linux/amd64` 和 `linux/arm64`。

## 快速开始

1. 在 MCSManager 中启动 Minecraft Java 服务端。确认宿主机能访问 `127.0.0.1:25565`。游戏端口不同的，先在本项目的 `.env` 中填写 `MC_PORT`。
2. 将仓库下载并解压到同一台 Linux 服务器。进入含有 [docker-compose.yml](docker-compose.yml) 和 [Dockerfile](Dockerfile) 的目录。
3. 使用 Docker Engine 和 Compose v2 执行下面三条命令。默认配置可直接启动。

```sh
docker compose build
docker compose up -d --no-build
docker compose logs -f terracotta
```

4. 从最近一次启动的 `Connection Code` 横幅复制完整联机码，保留 `U/` 前缀。用 `Ctrl+C` 退出日志查看，后台服务会继续运行。
5. 玩家在 HMCL 选择「陶瓦联机 → 加入房间」，粘贴联机码。加入后保持联机，启动与服务端匹配的游戏版本和整合包，在多人游戏中进入陶瓦提供的服务器。进入世界后，再从 MCSManager 控制台确认玩家登录。

**联机码仅分享给可信玩家。** 新容器默认生成随机码，重启后请取最新一条。日志、面板截图、`.env` 和展开后的 Compose 配置都可能包含连接信息，请先打码再分享。游戏白名单和登录验证仍由 Minecraft 服务端管理。

### 用 Docker 图形面板部署

- **面板支持构建**　上传并解压完整仓库，选择包含 `Dockerfile` 的目录作为构建上下文，导入 `docker-compose.yml`，执行构建并启动。在容器日志中查看联机码。仅粘贴 YAML 会缺少构建文件。
- **面板只能导入镜像**　在与服务器架构相同的 Docker 环境里执行下方命令。把生成的 tar 导入面板，保留镜像标签 `terracotta-hmcl-docker:2.1`。使用本项目的编排并关闭重新构建。如果面板强制检查构建路径，在面板副本中删掉整个 `build` 段，保留 `image` 和其他设置。

```sh
docker compose build
docker image save -o terracotta-hmcl-docker-2.1.tar terracotta-hmcl-docker:2.1
```

命令行导入可用 `docker image load -i terracotta-hmcl-docker-2.1.tar`，再执行 `docker compose up -d --no-build`。这里只导出镜像，服务器上的私有配置需单独保管。

## 配置

按需将 [.env.example](.env.example) 复制为同目录的 `.env`，或在面板的项目环境变量中设置。修改后执行 `docker compose up -d --no-build` 应用。配置变动可能重建房间，请避开玩家在线时段。

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `MC_PORT` | `25565` | 宿主机的 Minecraft Java TCP 端口 |
| `TC2_ROOM_CODE` | 留空 | 每次启动随机生成。需要固定时填入程序曾生成的完整联机码 |
| `PUBLIC_SERVERS` | 留空 | 可选的额外 EasyTier 入口，多个完整地址用英文逗号分隔。这里不填 Minecraft 地址 |
| `HMCL_NODES` | `true` | 启动时尝试从 [HMCL 节点目录](https://terracotta.glavo.site/nodes) 补充入口。获取失败时沿用内置和手动入口 |
| `HMCL_REGION` | `CN` | 按地区筛选补充入口，同时接受未指定地区的条目 |
| `RECOVER_ONCE` | `false` | 开启后，三项管理查询连续三轮全部超时、房间正常且再次确认无人时，尝试保留原码重启一次陶瓦进程 |
| `RETRY_SYSTEM_ROUTE` | `false` | 仅在上述重试时设置 `ET_BIND_DEVICE=false`，让系统选择出口 |
| `TC_MEMORY_LIMIT` | `512m` | 陶瓦容器内存上限，游戏 JVM 内存由宿主机单独设置 |

**从旧版迁移**　如果原来设置过可用的 `PUBLIC_SERVERS`，请在服务器本地的 `.env` 或面板中保留该值。公开配置留空。先停旧陶瓦容器，再启动新版，保留旧配置以便回退。无需移动游戏目录。

### 网络与文件

本配置采用 Linux [主机网络模式](https://docs.docker.com/engine/network/drivers/host/)，陶瓦通过本机回环地址访问游戏。Compose 没有额外的端口映射。使用联机码无须为此将游戏端口或管理 RPC 端口开放到公网。请保留宿主机防火墙规则，检查现有游戏服务的监听范围。跨网连通性仍受双方网络和节点可用性影响。

容器以 `65532:65532` 运行，根文件系统只读。启动脚本在容器的 `/tmp` 里生成权限为 `0600` 的临时配置，内嵌 EasyTier 也在这里解包和执行。请保留编排中的 `tmpfs` 设置，无须挂载 `/app/config.toml`。

## 看懂诊断日志

| 日志或现象 | 先检查什么 |
| --- | --- |
| `游戏TCP=failed` | 在 MCSManager 确认实例已启动，核对游戏端口与本机回环地址能否连接 |
| `房间=port-mismatch` | 核对房间报告的游戏端口与 `MC_PORT`，检查旧容器是否仍在运行 |
| `RPC=timeout` 且有访客 | 管理查询超时仍可能有玩家加入。默认仅告警，请先验证实际游戏连接 |
| `访客=0` 且加入超时 | 核对最新联机码、服务器和客户端的出网情况，以及原有手动节点是否已迁移 |
| `unhealthy` | 用 `docker compose logs --tail 80 terracotta` 查看最近诊断。空房且无法确认组网时也可能出现此状态 |
| 构建提示缺少 `Dockerfile` | 确认选择了完整仓库根目录，解压后的文件没有多套一层目录 |

`访客` 表示加入陶瓦房间的人数，`游戏TCP=OK` 只说明端口可连接。实际游戏在线人数以 Minecraft 控制台为准。健康检查读取最近的诊断记录，记录超过 55 秒即失效。

## 构建和测试

首次构建会获取 Python 基础镜像，并下载与平台匹配的服务端发行包。构建脚本先校验 SHA-256，校验失败会停止。

服务器无法访问 GitHub 时，可按照 [上游文件与校验值](THIRD_PARTY.md) 下载对应平台的 `.tar.gz`，原名保存在 [upstream/](upstream/) 下，无须解压。预先缓存 `python:3.13-slim-trixie`，再执行 `docker compose build`。完全离线的面板也可使用前面的镜像导入方式。

用 Python 3.11 或更高版本在项目根目录运行单元测试，无需安装其他 Python 包。

```sh
python -m unittest discover -s tests -v
docker compose config --quiet
```

## 许可证

本仓库的 Docker 配置、启动脚本、诊断代码、测试和文档采用 [GNU Affero General Public License 第 3 版或更新版本](LICENSE)（`AGPL-3.0-or-later`）。上游项目、版本、下载地址和许可说明见 [THIRD_PARTY.md](THIRD_PARTY.md)。
