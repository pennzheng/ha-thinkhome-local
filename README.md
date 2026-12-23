<p align="center">
  <img src="assets/hero_banner.png" alt="ThinkHome P9S Local — 拯救已倒闭的智轩全屋智能" width="100%" />
</p>

<h1 align="center">ThinkHome P9S Local for Home Assistant</h1>

<p align="center">
  <a href="https://hacs.xyz/"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom" /></a>
  <a href="https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/#local-push"><img src="https://img.shields.io/badge/IoT%20Class-Local%20Push-green.svg" alt="IoT Class: Local Push" /></a>
  <a href="custom_components/thinkhome_p9s/manifest.json"><img src="https://img.shields.io/badge/version-0.7.3-blue.svg" alt="Version 0.7.3" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
</p>

<p align="center">
  <b>100% 纯局域网本地控制的智轩（ThinkHome）Home Assistant 集成</b><br />
  彻底脱离已停服的官方云端和 App，免抓包自动扫全屋，把埋在墙里的硬件重新接回手机与 Apple HomeKit。
</p>

<p align="center">
  <a href="#实机效果一览">实机效果</a> ·
  <a href="#v070-重点能力k8pro-墙面面板满血复活">K8pro 面板控制</a> ·
  <a href="#支持的设备清单">支持设备</a> ·
  <a href="#2-分钟快速上手">快速安装</a> ·
  <a href="#微信交流群与反馈">加入交流群</a>
</p>

---

## 实机效果一览

以下均为真实家庭环境接入后的手机实拍截图（已稳定托管全屋 40+ 实体，支持通过 HA 内置 HomeKit Bridge 桥接至苹果「家庭」App 与 Siri）：

<table>
  <tr>
    <td align="center" width="33.3%">
      <img src="assets/demo_homekit_living.png" alt="Apple HomeKit 客餐厅控制" width="260" />
      <br />
      <sub><b>Apple 家庭 · 客餐厅</b><br />灯光、电动窗帘、大金空调、海林地暖</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="assets/demo_homekit_bedroom.png" alt="Apple HomeKit 卧室多房间暖通" width="260" />
      <br />
      <sub><b>Apple 家庭 · 卧室区</b><br />多房间灯光、中央空调与地暖分室控温</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="assets/demo_ha_living.png" alt="Home Assistant 客餐厅控制" width="260" />
      <br />
      <sub><b>Home Assistant · 客餐厅</b><br />面板温湿度回显与全屋设备统一控制</sub>
    </td>
  </tr>
</table>

---

## 为什么做这个项目？

家里装了 **智轩（ThinkHome）** 全屋智能的朋友，应该都遇到了同一个现实问题：**厂商倒闭两年多了，官方云端彻底停服，App 登不上去、用不了。**

但埋在墙里和强电箱里的有线硬件——P9S 主机、灯控继电器、智能空开、K8pro 面板，以及接在总线上的中央空调、地暖和窗帘模块——本身都还是好的，因为云端关停就整套报废实在太可惜。

这个项目基于 **ThinkHome P9S 网关** 的本地通信协议实现，目标是做成一套装上就能长期稳定用的「救砖」方案：

- **纯局域网直连，永不怕停服**：直接与家里的 P9S 网关通信，不经过任何外部服务器，拔掉外网网线照样秒控。
- **免抓包、免导数据，30 秒自动扫全屋**：不需要从旧 App 导出配置，也不用自己查设备 ID。安装后点一下「自动扫描局域网」，就会自动发现网关并拉出总线上的全部设备——**全户型通用，家里接了什么就出什么**。
- **动态 IP 自愈，不用在路由器绑静态地址**：换路由器或重启导致网关 IP 变了，插件会按网关自身唯一编号重新在局域网把它找回来并自动续连。
- **无缝接入苹果 HomeKit**：打开 Home Assistant 自带的 **HomeKit Bridge**，就能用 iPhone「家庭」App、Apple Watch、HomePod 和 Siri 控制全屋，体验比停服前的官方 App 更顺手。

---

## 海林地暖面板解锁（v0.7.3）

在 HA 的「ThinkHome 中央地暖」设备页，找到「配置」下的「解锁地暖面板 #N」。先核对对应地暖实体的 `route` 属性，再按相同编号的按钮。P9X-DN 默认列出 1–4 路，更多分区随上报出现。只操作已确认对应房间的分区。

按钮只发送一次解锁指令，不改开关和设温。全局只读模式下无法发送。海林 9026 的 `panel_lock` 上报值为 0 表示解锁，2 表示全锁，空值表示尚未收到状态。已通过 P9S 固件离线回放，实际效果请以墙上能否调温为准。若提示未收到确认，先在面板上试调。

## v0.7.0 重点能力：K8pro 墙面面板满血复活

官方停服后，最让人头疼的往往不是灯打不开，而是墙上的 K8pro 面板时间停着不动、晚上屏幕太亮关不掉、按键绑定也没法改。从 `v0.7.0` 开始，这些功能都可以在 Home Assistant 里直接本地接管：

<p align="center">
  <img src="assets/showcase_k8pro.png" alt="v0.7.0 K8pro 墙面面板与 P9S 主机控制界面" width="100%" />
</p>

- **自动 + 手动校时**：接入后自动同步时间，也可以在 P9S 主机页面随时点一下「同步面板时间」，让全屋墙面面板恢复准确时钟。
- **屏幕显示与夜间规则**：可独立开关每块面板的时间、温度、电量显示，统一配置夜间息屏/显示规则，以及背光与指示灯 RGB 配色（配置与诊断实体不会污染 HomeKit 界面）。
- **物理按键重绑 & 跨平台联动**：既能动态修改按键绑定的智轩灯控回路，也能在 HA 里接收物理按键事件（`thinkhome_p9s_button_press`），把闲置按键用来联动米家、绿米、HomeKit 等任意其他品牌设备。
- **内置温控屏绑定**：支持配置 K8pro 屏幕内置的空调、地暖、新风控制目标。

<details>
<summary>查看全部高级控制服务（供进阶自动化与调试使用）</summary>

在 Home Assistant 的 **开发者工具 → 动作（服务）** 中可调用以下 `thinkhome_p9s` 服务：

- **面板按键与指示灯**：`bind_panel_key`、`unbind_panel_key`、`start_panel_key_learning`、`cancel_panel_key_learning`、`set_panel_key_led`
- **面板屏幕、时钟与温控绑定**：`sync_time`、`set_panel_display`、`set_panel_light`、`bind_panel_climate`
- **场景、安防与调试**：`trigger_keypad_scene`、`set_security_arm`、`query_device`、`send_raw_command`
- **按键事件监听**：按下配置为虚拟按键的面板键时会触发 `thinkhome_p9s_button_press` 事件，可直接在 HA 自动化中作为触发条件。

</details>

---

## 支持的设备清单

只要设备接在 ThinkHome P9S 网关下，安装后都会自动识别并生成对应实体（完全向后兼容 `v0.4.3` 的实体与 HomeKit 房间映射）：

| 设备类型 | 常见型号 / 类别 | 接入 HA 后的主要功能 |
|---|---|---|
| **智能灯控 / 继电器** | P8C / 墙壁开关（1~64 路） | 多路灯光开关，状态实时双向同步 |
| **调光 / 双色温 / DALI** | DIMMER / CCT / DALI | 亮度 `0–100%` 与色温 `2700–6500K` 无极调节 |
| **RGBW 彩光灯带** | RGBW-2CH | RGB 彩光、亮度与色温调节 |
| **智能断路器 / 空开** | P9C | 远程通断电 + 电压 / 电流 / 功率 / 电量 / 功率因数 / 频率 / 温度监测 |
| **墙面面板 / 空气盒子** | K8pro / 环境传感器 | 温度（含负温）、湿度、光照度、PM2.5 / CO₂ / VOC / 甲醛 / PM10；校时、屏幕显示开关、夜间规则、背光/指示灯配色、物理按键重绑与虚拟按键事件、内置温控绑定 |
| **中央空调 / VRF** | P9X-KT | 开关机、制冷/制热/除湿/送风/自动、风速、摆风风向、调温（自动过滤空槽位） |
| **中央地暖** | P9X-DN | 开关机（自动兼容线缆反相）、`0.5°C` 步进调温、室温与水阀状态回显 |
| **中央新风 / 全热交换** | P9X-XF | 开关、4 档风速、6 种模式（自动/换气/全热/旁通/睡眠/除湿）及内置 PM2.5 / CO₂ |
| **多区背景音乐** | P9X-YY | 开关、播放/暂停/停止/上下曲、音量、静音、音源切换与曲目显示 |
| **电动窗帘 / 百叶帘** | P9X-CL | 开、关、暂停、`0–100%` 开合度控制及百叶角度调节 |
| **安防传感器** | SECURITY | 触发报警、电量检测及布撤防控制 |
| **智能门锁** | F1 门锁 | 门锁开关状态与控制 |
| **主网关诊断** | P9S | 网关在线状态、当前 IP、已发现终端数、心跳与状态帧统计 |

> 已在 Home Assistant `2026.11.2` + Apple HomeKit Bridge 实机长期验证通过，重启 HA 后实体状态与 HomeKit 房间归属均能正常保持。

---

## 2 分钟快速上手

### 第一步：安装插件

#### 方式一：通过 HACS 安装（推荐）

1. 打开 Home Assistant 的 **HACS** → 右上角菜单 → **自定义存储库（Custom repositories）**。
2. 填入仓库地址，类别选择 **集成（Integration）**：
   ```text
   https://github.com/yiios/ha-thinkhome-local
   ```
3. 添加后搜索 **ThinkHome P9S Local** 并下载。
4. **重启 Home Assistant**。

#### 方式二：手动安装

下载本仓库（或在 [Releases](https://github.com/yiios/ha-thinkhome-local/releases) 下载压缩包），将 `custom_components/thinkhome_p9s` 整个目录复制到 `<HA 配置目录>/custom_components/` 下，然后重启 Home Assistant。

### 第二步：扫描并接入全屋设备

1. 打开 **设置 → 设备与服务 → 添加集成**，搜索 **ThinkHome P9S Local**。
2. 选择 **「自动扫描局域网 P9S 网关」**（如果你在路由器后台已经查到网关 IP，也可以直接手动填写）。
3. 添加成功后稍等 **约 30 秒**，后台扫完总线，家里的灯、空开、温湿度、空调、地暖、窗帘就会陆续自动浮现。
4. 按自己家的房间给各个实体改名、分配区域即可开始使用。

### 第三步：接入苹果「家庭」App 与 Siri（可选）

在 HA 中添加内置的 **HomeKit Bridge** 集成，勾选需要暴露的灯光、开关、空调、地暖和窗帘，用 iPhone 扫描 HA 通知栏里的配对二维码，就能直接通过「家庭」App 和 Siri 语音控全屋了。

---

## 使用小贴士（Tips）

- **保持在同一局域网**：Home Assistant 需要和 P9S 网关处于同一局域网网段内；如果用 Docker 部署 HA，请使用 `host` 网络模式。
- **刚添加完稍等片刻**：绑定网关只需 2 秒，但后台把总线上所有硬件逐个拉出来通常需要 **15–45 秒**，刷新页面即可看到全部设备。如果后续家里新增了硬件，可以在集成的 **「配置」** 里勾选 **「立即触发一次 P9S 全总线实时重扫」**。
- **偶发自动扫描不到网关时**：P9S 的网络模块在空闲时偶尔会有约 15–30 秒的短暂重启窗口，等十几秒重新扫一次，或在路由器里查到 IP 后手动填写即可。
- **智能空开（断路器）注意防误触**：默认所有空开都允许通断控制，建议接入后第一时间把 **冰箱、弱电箱、路由器** 等关键回路改名标注好；如果刚装上只想先看用电数据、担心误操作，可以在集成的 **「配置」** 中开启 **「全局只读观测模式」**。
- **新设备适配与一键导出诊断信息**：如果家里有未识别的设备型号（如显示 `HW_0xXXXX`）、实体一直「未知」或空调分区未出现，无需拆线接 485——直接在 HA 集成卡片右上角 `⋮` 点击 **「下载诊断信息」**（已自动脱敏 IP / MAC / 设备序列号中间位，保留硬件型号码与原始协议帧样本），或点击 **「启用调试日志」** 操作一次目标设备后再停用下载日志，发到 Issue / 交流群即可快速适配。

---

## 微信交流群与反馈

本项目按 [MIT License](LICENSE) 完全开源免费。如果你家或小区用的也是智轩 ThinkHome 系统，欢迎加入微信交流群一起聊——无论是部署排查、HomeKit / HA 自动化联动玩法，还是家里有新风、背景音乐或其他型号需要共同适配，群里沟通都比翻帖子快得多。

<p align="center">
  <img src="assets/wechat_qr.png" alt="微信扫码加入智轩 ThinkHome 智能家居交流群（微信号：limo-on）" width="260" />
</p>

<p align="center">
  微信扫码或搜索微信号 <b><code>limo-on</code></b> 添加好友<br />
  添加时请备注 <b>「智能家居交流群」</b>，我会拉你入群做实时交流
</p>

遇到 Bug 或希望提交新设备适配，也欢迎直接提 [GitHub Issue](https://github.com/yiios/ha-thinkhome-local/issues) 或 PR，大家一起把这套硬件彻底盘活。

---

## 免责声明

- 本项目为社区开源的本地控制集成，与原厂商无任何关联。
- 操作智能断路器（空开）等强电回路前请务必先确认负载用途，谨慎操作；本软件按 [MIT License](LICENSE) 开源提供，使用风险由使用者自行承担。
