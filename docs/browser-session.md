# 浏览器会话与监督进程

[English](browser-session.en.md)

订阅出版社的全文只能在一只**已登录的真浏览器**里取：Cloudflare / WAF 的清关 cookie 同时绑 UA 与出口 IP、
寿命只有分钟到小时级，手工搬 cookie 是每站必输的竞速。这里让浏览器自己持有并续期会话，页面与 PDF 都在页内取，
凭据不离开浏览器。入口 `litcli/browser.py`（进程与租约在 `browser_proc.py`/`browser_client.py`）、
`litcli/commands/browser.py`，监督进程 `litcli/browser_broker.py`。

## profile 与登录

- 默认用**你自己的 Chrome profile**（`[browser].profile` 留空或写 `user`）：登录态本来就在里头。
  `litcli browser login <站点>` 只把站点开出来，等你按回车；`profile = "dedicated"` 才用本工具自己的专用目录。
- 在**你自己的 profile** 上 Chrome 不肯开调试口（`--user-data-dir` 指向它自己的默认目录时），所以 `login`
  开的是普通窗口、不建会话；`fetch` / `status` 改在无头实例里读同一份 cookie，登录态照样生效。
- 无头路径给拉起的那只浏览器一个私有的 `XDG_CONFIG_HOME`（`data_dir()/browser-xdg`）：它据此认定你 profile
  的路径不再是默认目录，调试口照开，cookie 仍写进你真实的 profile（cookie 在目录里，不在 config home 下）。
  目录同时显式带上 `--user-data-dir=<profile>`，否则 Chrome 自建一次性 `scoped_dir`、打开就丢。
- `[browser].enabled` 默认 **false**（走手工 cookie 路径）；`browser login/status` 会临时置 true。
- `[browser].headless = true` 时拉起隐藏实例；你自己启动的 Chrome 会被转发进去（窗口不出现）。
- 浏览器沿用 `[network].proxy`：清关绑出口 IP，两边必须同一出口。

## 监督进程与租约

- 每个 profile 只有一只浏览器，由一个常驻 broker（`browser_broker`）持有。命令先找在跑的 broker 接上（发现文件
  丢了也认它），顺手停掉同 profile 上多出来的实例；换了 `[browser].profile` 时，旧 profile 上的那只连同监督进程
  先停掉再起新的。
- 客户端通过一条常开的 `hello` 控制连接拿**租约**：连接 EOF 即释放，客户端被 SIGKILL 时内核也会替它做。broker
  是监督者不是代理——数据走各自到 CDP 端口的直连，`Session.page` / `Session.download` 不受 broker 影响。
- 你自己的 Chrome 已在该 profile 上运行却没有调试口时，`login` / `status` 抛 `ProfileBusy` 并退 **1**，提示
  关掉它，或用 `--remote-debugging-port=0` 启动。`login` 要替换一只正被别的命令持有的隐藏浏览器、且等不到
  它释放时才退 2。
- 协议版本不一致时，只有在没人持租约时才替换 broker；有人用就带告警继续。
- 没人用满 `[browser].idle_minutes`（默认 10；写 `0` 不按空闲退）broker 自行退出。

## 结束与 `browser stop`

命令结束只断租约，浏览器（和 broker）留着给下一条命令复用。`browser stop` 结束会话，浏览器去向只看是谁的：

| 浏览器来源 | `stop` 之后 |
|---|---|
| 接上你自己的 Chrome | 留着，打印 `your Chrome was left running` |
| 我们拉起的无头实例 | 关掉 |
| 我们拉起的有窗口实例 | 留着并给出 pid，关窗口即结束 |

## 取页与 PDF

- 页面是挑战页就等（`browser_fetch.py::_still_coming`），一旦是文档——内联查看器、被送回 `/abs/` 的无权页、登录页——就当场按它判，
  不拿固定秒数猜「没权限」还是「正在下载」。PDF 等待上限五分钟。
- 拿到、没有、出错都一样：结束前把会话页面归到 `about:blank` 再关，别把死掉的无权页和 `--pdf-renderer` 留着。
- 预签名的资源地址（`X-Amz-Expires`）加一行提示：几分钟就失效，重跑会领新的。
- 浏览器是**朴素下载失败后的兜底**，不是主路：它也失败时抛的是朴素那次的错，因为「这里是堵墙」才是读者要的
  原因。它同样兜底整站对无 JS 客户端回 403 的免 key OA 主机（如 MDPI）。

## 查看与登录

`litcli browser status` 没有会话时先把会话拉起来，开头几行是 `profile` / `source` / `profile_directory` /
`mode` / `headless` / `leases`，再逐站给 `signed in` / `signed out` / `gated` / `no answer`。`gated` 表示首屏
就是站点的机器人闸（托管挑战本会自己换页，判定前先等它过完，等不到就再导航一次；报出的 `gated` 是真过不去）。
站点清单见 `commands/browser.py` 的 `SITES`；ScienceDirect 另看 `SD_REMOTEACCESS` cookie 作为登录正证。

## 约定

- 不程序化过滑块/挑战，只等页面自己过；解不开的站点交人在可见窗口完成。
- 会话不跨 profile 搬 cookie；升级后旧专用目录的登录态不自动迁移，要沿用就显式 `profile = "dedicated"`。
