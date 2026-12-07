# HCloud 集成使用与兼容发布

## 安装与首次绑定

**HCloud 0.3.2 起最低支持 Home Assistant Core 2024.4.4。** 低于该版本时，添加向导和启动日志会提示所需版本，请先升级 HA。安装前请查看 HA 的 **Core** 版本，不要用 Supervisor 或系统版本代替。

1. 先备份 Home Assistant 配置目录和旧版集成。
2. 开发版使用仓库中的 `custom_components/hcloud`；发布版使用 `hcloud-<version>-portable.zip` 中的同名目录。发布版采用纯 Python 压缩及局部变量混淆，不额外绑定 CPU、操作系统、libc 或 Python ABI；HA 本身的运行环境和集成 API 要求仍须满足。

3. 停止 HA，完整替换 `/config/custom_components/hcloud`，不要覆盖混装，也不要删除 HA `.storage`。启动 HA。正式安装包在 [HCloud Releases](https://github.com/yaming116/HCloud/releases) 下载，完整使用方式见[公开仓库 README](https://github.com/yaming116/HCloud#readme)。
4. 在“设置 → 设备与服务 → 添加集成”搜索 **HCloud MQTT Companion**，设置家庭名称并选择 EMQX、Mosquitto 或 **HCloud 云端**。后者自 0.3.5 起支持，两端使用 `wss://mqttx.jtsh.top/mqtt`，需在侧边栏“HCloud → 通信通道”完成公众号登记。不需要安装本地 MQTT 服务。公共通道用于测试，不保证可用性。
5. 选择设备类型、房间、设备/实体白名单，检查只读和敏感操作权限。默认白名单为空。进入预览确认后保存。
6. 从 HA 侧边栏 **HCloud → 扫码绑定** 主动生成二维码。用小程序内部“关于 → 扫码绑定家庭”扫描并确认；不要分享二维码。
7. **HCloud → 使用说明** 提供随包安装的完整中英文指南，含设备能力、多楼层、网络、升级与故障排查。说明为本地静态内容，不请求外部帮助服务。

集成随包提供与小程序一致的绿色房屋插头 Logo。HA 2026.3 及以上可从集成的 `brand/icon.png`、`brand/icon@2x.png` 加载原生品牌图标，不依赖外网品牌 CDN；旧版 HA 仍可在 HCloud 管理页页头显示同一 Logo，不提高最低兼容版本。更新后若图标仍旧，请重启 HA 并刷新浏览器缓存。

Logo 使用 Lucide 图形，许可声明随包保留在 `THIRD_PARTY_NOTICES.md`。

## 常见配置

- 温湿度设备需开放同一物理设备下的温度、湿度实体。只选择温度实体不会连带授权湿度；检查 `sensor` 类型、隐藏/禁用、区域和黑名单。
- 空调的模式、温度、风速、摆风、预设按 HA 实际能力显示，显示类型不能增加硬件不支持的操作。
- 在 HA 创建楼层并为区域分层。至少两个含已开放设备的楼层时，小程序提供左侧悬浮切换，不挤压卡片。
- 公共通道不保证可用性；小程序仍需配置合法 WSS socket 域名和受信证书。
- HCloud 云端在 0.3.7 修复 EMQX 认证链兼容：客户端自动发送空密码字段，用户无需设置 MQTT 密码。若 0.3.5/0.3.6 已完成登记但仍提示重试，请升级集成，并重新构建、上传包含此修复的小程序；无需重复登记或重新绑定家庭。
- 配置先修改草稿，预览后保存才生效，只重载 HCloud。首次安装或更新文件需要重启 HA。
- 二维码有效 10 分钟，但过期不撤销已绑定客户端。泄露后轮换家庭配对密钥，并让保留客户端重新扫码；当前无逐成员权限或单独撤销。
- 默认进入绑定提示，不自动演示。绑定后继续使用该家庭；缓存只加快显示，完成新同步和心跳前不能控制。
- 查询小程序功能能力：在“设置 → 设备与服务 → HCloud MQTT Companion”打开 HCloud 设备的诊断实体“客户端功能能力”，查看 `clients` 属性中的版本、`capabilities` 声明和 `negotiated` 协商结果。未知功能不自动启用；旧客户端不声明时没有记录。记录仅保留在本次集成运行中，不是成员名单。

## 方案与兼容范围

默认发布不再使用 Cython、`.so`、`.pyc`、marshal、专用解释器、运行时解密器、机器码绑定或授权服务器。同一个 ZIP 可以在不同 CPU、系统库和 Python 小版本的环境中复验，不需要为它们分别编译。`python-minifier` 只存在于开发构建环境，不加入 HA 的运行依赖。

发布包的 `minimum_home_assistant` 与集成启动检查使用同一个最低版本。最低版本复验使用 **HA Core 2024.4.4 / Python 3.12**；完整 HA 测试套件使用 **HA Core 2026.12.0 / Python 3.14**。中间版本未逐个复验。HA 本身以及 MQTT、二维码、加密等依赖仍有自己的 Python、系统库和版本要求。

转换保留模块路径、全局符号、类/函数名、参数名与种类、注解、装饰器和异步函数，不删除断言或权限校验。只删除开发注释、文档字符串和无副作用的字面量语句，压缩排版并缩短可安全改名的局部变量。f-string 输出显式使用 Python 3.11 可解析写法，并核对输出 AST 未改变；构建机较新的语法解析器不能代替真实旧解释器测试。

`release.json` 中的 `python_syntax_floor: "3.11"` 仅表示发布代码的**语法检查基线**，不是 HA 支持 Python 3.11 的声明，也不是所有旧版本 HA 的兼容承诺。

## 构建发布版

以下命令在私有开发仓库根目录运行，不是在安装后的集成目录运行。先按仓库 README 建立 HA 测试虚拟环境，再安装固定版本的构建工具：

```sh
npm ci
uv pip install --python .venv/bin/python -r deployment/release/requirements.txt
npm run release:protected
```

构建不要求 Docker 或 C 编译器，不下载、启动 MQTT 服务，不修改源码目录或重启正在运行的 HA。默认使用项目 `.venv`；可通过 `HCLOUD_PYTHON` 指定装有 HA、测试和构建依赖的解释器。`--platform` 不再用于构建发布包。

```sh
HCLOUD_PYTHON=/absolute/path/to/venv/bin/python npm run release:protected
```

流程先将管理面板及使用说明合并压缩，不生成 source map；随后用固定版本的 Python AST 工具转换所有批准的集成模块。开发文件不受影响。

发布前对**转换后的集成**在隔离目录执行真实 HA 单元/集成测试，包括配置向导、权限、控制、扫码、运行时与翻译，并运行核心指令校验、设备能力、消息加密及授权测试；外部 MQTT 在测试边界替换。测试不能从原始仓库偷偷导入实现。测试失败不会替换原有 ZIP。随后按固定白名单打包，拒绝缺失模块、额外源码副本、本机扩展、`.pyc`、C 文件、源码映射、符号链接、秘密文件和其他未批准文件，并检查没有残留开发注释和文档字符串。

输出在 `dist/protected/`：

```text
hcloud-<version>-portable.zip
hcloud-<version>-portable.zip.sha256
```

独立检查包内容及文件校验：

```sh
.venv/bin/python scripts/protected_release.py --verify dist/protected/<实际文件名>.zip
cd dist/protected
shasum -a 256 -c <实际文件名>.zip.sha256
```

校验清单的 ZIP 路径相对 `dist/protected`。发布方应通过可信渠道单独提供 ZIP 的 SHA-256，不能只相信与未知 ZIP 同时获得的校验文件。

包内 `release.json` 记录包类型、语法基线、转换器版本、构建测试结果、实际测试环境及逐文件摘要。测试环境的 CPU、Python、系统和 libc 仅是证据记录，不用于加载时锁定。逐文件摘要用于损坏检查，不是数字签名，也不是防篡改授权。当前没有签名密钥管理、许可证服务器或远程封禁功能。

直接调用 Python 构建器不带 `--test` 仅供开发调试，元数据明确标为 `not-run`，不得当作已测试发布；正常发布入口 `npm run release:protected` 必须测试通过。

## 对同一个 ZIP 复验

在另一个具备 HA 测试依赖的 Python 环境中执行：

```sh
/path/to/python scripts/protected_release.py --test-archive dist/protected/<实际文件名>.zip
```

这会先审核 ZIP，再把其实际内容放入隔离目录运行测试，不使用仓库里的原始集成，不修改 ZIP。只有最基础的 Python 环境时，可以用 `--smoke-archive` 检查全部模块语法，以及授权筛选和设备能力两组标准库测试；这不包括 HA 生命周期、加密或 MQTT，不能当作完整 HA 验收。

旧版 HA 使用专用集成检查脚本。在已安装待验证版本 HA 和相应的 HTTP、Frontend、Recorder、HCloud 依赖的 Python 环境里执行：

```sh
/path/to/python scripts/check_ha_compat.py dist/protected/<实际文件名>.zip
```

脚本启动临时 HA，使用真实注册表、Recorder 和 HA HTTP/WebSocket，验证配置、控制、历史和扫码。公共 MQTT 连接在测试边界替换，不代表公网通道或小程序真机验收。

也提供可选 Docker 复验。默认创建 HA 测试镜像，不安装 C 编译器或保护加载器，不改变正在运行的 HA。容器只挂载白名单测试输入和该 ZIP，不挂载 HA 凭证目录；执行测试时禁用网络。

```sh
npm run test:release:docker
HCLOUD_VALIDATION_IMAGE=python:3.11-slim npm run test:release:docker -- --smoke --platform=linux/arm64
HCLOUD_VALIDATION_IMAGE=python:3.12-alpine3.22 npm run test:release:docker -- --smoke --platform=linux/amd64
```

`--platform` 此时仅选择测试容器架构，不改变发布包。`HCLOUD_VALIDATION_IMAGE` 可指定已有的、装齐测试依赖的 HA 测试镜像；未设置时用 `deployment/release/Dockerfile` 构建。可用 `HCLOUD_HA_IMAGE` 切换待测 HA 基础镜像，用 `HCLOUD_RELEASE_ARCHIVE` 指定绝对 ZIP 路径。跨 CPU 测试需要 Docker 仿真支持。默认 Alpine 官方源下载慢时，可设置 `HCLOUD_APK_MIRROR=https://mirrors.aliyun.com/alpine`，不关闭签名校验，也不改变 MQTT 通道。

## 升级与回退

不再因为 Python ABI、CPU 或 musl/glibc 切换而要求重新编译 HCloud。但 HA 升级仍可能改变集成 API，先对同一个包执行完整复验；未测环境不能标记为已支持。

从此前的原生包迁移时，停止 HA，完整替换 `custom_components/hcloud`，清除该目录中遗留的 `.so`、旧加载器和 `__pycache__`，不要覆盖混装。新包不再包含 `HCloud native runtime mismatch` 检查。如遇集成异常，保留日志后恢复完整备份；保留 `.storage`，避免意外丢失家庭密钥、授权和绑定。此前带 `cpython-...` 的 ZIP 是旧的环境绑定包，不再作为默认发布物，不能误当作 portable 包。

## 代码保护的真实边界

- 这是**兼容性优先的轻量源码保护**，不是源码加密。包内仍有 `.py` 实现，压缩和局部改名只能减少开发信息、增加少量阅读成本；保护强度低于原生编译，**不能保证阻止人工或 AI 分析、格式化、调试或行为重建**。
- 全局符号、类/函数名和参数名因 HA 反射及调用兼容需要保留；常量、错误文本、协议与业务逻辑仍可分析。不要把本方案称为“无法获取源码”或“防 AI 破解”。
- 浏览器必须执行前端 JavaScript；压缩不等于保密。前端不得存放发布私钥、平台密钥或绕过后端鉴权的控制逻辑。
- 不要同时公开私有源码仓库、构建缓存或开发目录，否则分发混淆包并不能隐藏已公开的源码。第三方依赖的许可义务仍需遵守。
- 本机管理员能读 HA 配置和内存；代码混淆不能保护已下发的家庭密钥免受宿主机控制者访问，也不能代替后端权限校验和传输加密。
- 若要求核心逻辑根本不交到接收者手里，需另行设计受控服务端，通过鉴权 API 提供能力；这才是“不下发源码”的架构边界，而不是更换一个混淆工具。这会引入联网、运维与隐私成本，需单独确认，本次没有新增云服务、强制联网校验或远程封禁。
