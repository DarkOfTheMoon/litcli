# 参与开发

[English](contributing.en.md)

本文件是「怎么改这个仓」的唯一出处：跑命令、提交、加后端、发版。架构与后端索引见
[`AGENTS.md`](../AGENTS.md)。

## 运行与命令

**依赖不是约束**：网络层统一走 `httpx`（连接池 / HTTP/2 / 代理 / 显式超时），重试交 `tenacity`（429 与
5xx 指数退避），站点节律交 `pyrate-limiter`，HTML/XML 解析交 `lxml`；`tomllib`、`subprocess` 等标准库照用。
选型标准是「能不能把事解决好」，不比依赖数量。包要求 Python ≥ 3.15（`requires-python`，CI 只跑 3.15.2），
本机系统 Python 是 3.12、需另装 3.15 并用它跑 `python3`（`uv python install 3.15` 或发行版包）。生产走标准包安装（`pyproject.toml`
声明入口点 `litcli = "litcli.cli:main"`）；**本机 Python 3.12 受 PEP 668（externally-managed）限制**，
`install.sh` 用 **`pip install --break-system-packages --user .`（非 editable）**：安装时把源码**复制**为
冻结快照到 `~/.local`，生产 `litcli` 与仓库源码**解耦**（生产期间改源码不波及已装版本）；发布新版本重跑
安装。依赖同样装进用户站点（`--user`），不动系统包。开发在仓库内走 `./bin/litcli`（独立用源码，互不影响）。
PDF 文本抽取需系统装了 `pdftotext`（poppler-utils）。

```bash
# 生产方式(推荐):./install.sh = pip install --break-system-packages --user .(复制快照,无 venv)
./install.sh
litcli <子命令>

# 开发方式:仓库内直接跑(免安装,任意 cwd 可用;与生产快照隔离)
./bin/litcli <子命令>            # wrapper:把项目根注入 sys.path
python3 -m litcli.cli <子命令>  # 等价

# 跑全部测试（unittest，非 pytest）
python3 -m unittest discover -s tests

# 跑单个模块
python3 -m unittest tests.test_backends

# 跑单个用例
python3 -m unittest tests.test_models.TestModels.test_to_csl

# lint（ruff，规则集固定在 pyproject.toml 的 [tool.ruff]，不依赖外部配置）
ruff check litcli tests

# 校验已发布的 Release（消费者视角：下载附件、核对 SHA256、临时 venv 装包跑真实命令）
scripts/verify_release.sh vX.Y.Z
```

CLI 帮助用 `./bin/litcli --help`。

## 测试约定

- 测试是 `unittest`，一律 `python3 -m unittest`，不用 pytest；全部测试是 `python3 -m unittest discover -s tests`。
- 新功能若要在领域层「输入某数据 → 输出统一模型」，优先做成纯函数（不 I/O、不联网），便于离线单测；现有
  测试都走构造数据、不连真库。站点解析拆「纯函数 + 薄适配」，纯函数克住改版面。
- 网络后端用 `tests/http_stub.stub()` 注入 `httpx` 传输，不开 socket；对后端辅助打桩要打在**使用它的命令
  模块**（如 `litcli.commands.data.get_backend`），不在 `litcli.cli`。
- 每个后端模块的模块级 docstring 至少三行，`tests/test_agents_docs.py` 钉住。
- `tests/test_docs.py` 钉住两份 README 的各级标题条数一致、`README`/`docs/**` 的每个 `.md` 链接都有英文
  孪生；`tests/test_skill_commands.py` 钉住 `skills/litcli/SKILL.md` 的命令表与后端名。改对应面会同时把它们
  变成红，别只改一边。
- 所有 `.py` 文本一律英文：注释、docstring，以及任何用户可见字符串（`print`/argparse `help`/`raise` 异常
  消息）都要英文——CLI 输出也走英文。例外是**站点语言的样例串**（CNKI / 豆瓣 / Z-Library / DOAB 等的
  fixture HTML、页面提示语、挑战页正文）保持原语言，不译成英文，否则解析断言就不再对应真实页面。
  AGENTS.md、`skills/`、`config.example.toml` 保持中文；`README.md`（中文）与 `README.en.md`（英文入口页）
  成对维护，两份都在才动。标识符统一英文；按载体区分语言，不混用。

## 技能分发

`skills/litcli/SKILL.md` 是面向学术库互操作的技能**唯一源**（纯 markdown、不绑定 agent）。`install.sh` 按
探测到的 agent 各自格式分发（Claude 技能目录 / Codex prompt / Cursor `.mdc` / Gemini 上下文标记块），并始终
留一份中立副本 `~/.local/share/litcli/skill/SKILL.md`。加分发目标时改 `install.sh` 的 `install_skill` 分支，
别再往源路径里嵌 agent 名。

## 实现约定

- 新增落盘路径一律走 `litcli/paths.py`（`config_dir` / `safe_filename` / `target_path`），别在命令里手拼。

## 提交

- **一次改动只留一条提交**：审查、修复、文档补齐都先做完，再一次性提交；发现要改就 `commit --amend` 后
  `push --force-with-lease`，不补 `fix:`/`style:` 类修补提交。顺序是审查 → 修复 → 全量测试 → 一次提交 →
  push；怕成果丢失用本地提交做检查点、审完 amend 合并再推。
- commit 信息英文；MR 标题与描述中文。MR 描述里 `~` 一律转义为 `\~`。
- 写 `AcademicItem` 新增字段时，同步检查 `to_csl`/`from_csl`/`merge_items` 是否该感知该字段。

## 加一个后端

按形态选基类，五步走完才算加完：

1. **选基类**：普通 HTTP 源继承 `HttpBackend`；订阅出版社（页面带 `citation_*` 与 PDF 锚点，无论有没有
   机器人闸）一律继承 `_gated.GatedBackend`——它本身派生自 `_entitled.EntitledBackend`，页面解析、PDF
   选取、OA 标记、拒绝原因与闸判定都在基类里，子类只写站点事实（主机、URL 形状、PDF 路径、标题后缀）。
   Playwright 渲染的源继承 `backends/playwright.py` 的 `PlaywrightBackend`。**旧的「订阅出版社继承
   `_entitled`」说法已过时。**
2. **实现**：写 `search`/`get`（订阅出版社另有 `get_attachment`）、`normalize_key`、模块级 docstring，
   覆盖 `capabilities`（只读就 `{"read"}`；图谱轴另写 `GraphSource` 方法）。
3. **注册**：普通免 key 源加进 `config._OPTIONAL_BACKENDS`（名字与类名）；订阅出版社加进
   `publishers._PUBLISHER_SPECS`（归一器、URL 形状、DOI 前缀、提示语）；两条路最终都由
   `config._registry()` 暴露成注册表键。
4. **四份清单同一次提交一起改**：`README.md` + `README.en.md`、`skills/litcli/SKILL.md`、
   `config.example.toml`，以及 `tests/` 里对应的解析用例。
5. **写机制文档**：`docs/backends/<名>.md` 与 `.en.md` 一对，前两行是钉死的 `Gate: <闸>` 与
   `Key: <normalize_key 真正产出的形态>`，然后写机制与陷阱；最后跑 `python3 scripts/docs_index.py --write`
   刷新 `docs/backends/README.md`。

`Gate` 只用代码里的词（`cf` / `waf` / `anubis` / `altcha` / `ddos-guard` / `browser` / `none`），不写近义词；
`GatedBackend` 子类的 `Gate` 必须等于 `GATE_KIND`，`Key` 必须等于 `KEY_FORMS`。

## 发版

只在用户明确要求时切版——日常改动提交、推送、CI 绿即止，不顺手发版。发版走 `scripts/release.sh`，不手工
改版本号/打 tag。流程是门禁（在 master 且与 origin 齐平、工作区干净、测试绿、ruff 干净、能出包、
`CHANGELOG.md` 的 `[Unreleased]` 非空、目标 tag 未占用）→ 改 `litcli/_version.py` + 把 `[Unreleased]` 收成
带日期的版本段 → 提交 `chore(release): bump to X.Y.Z, harvest changelog`（`--bump none` 时是
`chore(release): cut release vX.Y.Z, harvest changelog`）→ 打 tag → 构建 `dist/`（sdist + wheel）与
`SHA256SUMS`。开始前先自检 `ruff` 与 `build` 模块（缺了脚本会直接给出 `pip install -e '.[dev]'`）。
`--check`/`--dry-run` 只跑门禁与预演，`--push` 才外发：推 master + tag 到 `origin`，配了 `github` 镜像
remote 时也推它；设了 `GITEE_TOKEN` 或 `~/.config/litcli/gitee.token` 才建 Gitee Release 并挂产物；切版时
没 token，事后用 `--release-only` 给已推的 tag 补建，不改提交；它同样要求 HEAD 等于该 tag、工作区干净，
重建 `dist/` 后**先复用已存在的 Release**再补传缺的附件，附件传失败即算失败，最后照样跑消费者验证。
二进制产物只与 `--binary` 一起发；带 `--binary` 时脚本会等 CI 出另一平台的安装器（需要 `gh`），CI 红或
缺产物即中止（tag 已推，修好后用 `--release-only` 补发）。发布后自动跑 `scripts/verify_release.sh` 做
消费者验证，不过就算发布失败。`github` 是 CI 镜像仓，**按名字硬编码**在 `release.sh` 的推送列表里；新加
别的 remote 不会被自动推送，要同步得自己推。日常改动本身**不**往 CHANGELOG 里随手加，收版时统一补
`[Unreleased]`。

### 二进制安装器

`packaging/` 是冻结构建的全部输入——`entry.py`（PyInstaller 入口）、`litcli.spec`（onedir，`collect_all`
收 playwright/jieba）、`installer/linux-header.sh`（自解压安装器前言，构建时把 tar.gz 追加到 `__PAYLOAD__`
之后）、`installer/litcli.iss`（Inno Setup，按用户装到 `%LOCALAPPDATA%\Programs\litcli`）。构建：
`scripts/build_binary.sh`（Linux）/ `scripts/build_binary.ps1`（Windows），二者都自己装、自己跑、自己卸来做
验收。Chromium 不随包，由 `litcli backends install-browser` 或安装器的可选项下载，落在 Playwright 缓存里；
`backends install-browser --check` 无头启动一次并报版本，CI 的 `binary` job 在真下载后必跑它（冻结包里的
driver 路径解析是这条链最容易坏的一环）。

`--binary` 发版必须同时给出 Linux `.run` 与 Windows `setup.exe`：本机只构建得动本平台那个，另一个由 CI
（推送后取 `installer-windows-latest` 产物）或 `--installer <path>`（Windows 机器手建）提供，缺任一平台
脚本就拒绝发布，`--release-only` 同样补取。**发布前另做一次人工 Windows 验收**（CI 只做静默安装，覆盖不到
向导）：双击安装走完向导 → 新开终端 `litcli --version` 与 `litcli backends` 正常（PATH 生效、无需管理员）
→ 勾选 Chromium 任务时 `litcli backends install-browser --check` 启动成功 → 控制面板卸载后目录与 PATH 项都
清掉。
