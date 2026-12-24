<p align="center">
  <img src="assets/hero_banner.png" alt="ThinkHome Local：通过局域网将智轩设备接入 Home Assistant" width="100%" />
</p>

<h1 align="center">ThinkHome Local for Home Assistant</h1>

<p align="center">
  <a href="https://hacs.xyz/"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom" /></a>
  <a href="https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/#local-push"><img src="https://img.shields.io/badge/IoT%20Class-Local%20Push-green.svg" alt="IoT Class: Local Push" /></a>
  <a href="custom_components/thinkhome_p9s/manifest.json"><img src="https://img.shields.io/badge/version-1.0.0-blue.svg" alt="Version 1.0.0" /></a>
  <a href="https://github.com/yiios/ha-thinkhome-local/stargazers"><img src="https://img.shields.io/github/stars/yiios/ha-thinkhome-local?style=flat&amp;logo=github" alt="GitHub Star 数" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" /></a>
</p>

<p align="center">
  <b>把智轩的灯光、窗帘、空调和地暖接入 Home Assistant，用墙上的按键触发自动化。</b><br />
  通过局域网直连 P9S 网关，自动发现设备。无需厂商云服务、原厂 App 或抓包。
</p>

<p align="center">
  <a href="#快速安装">快速安装</a> ·
  <a href="#升级提醒">升级提醒</a> ·
  <a href="#支持的设备">支持的设备</a> ·
  <a href="#常用操作">常用操作</a> ·
  <a href="#自动化示例">自动化示例</a> ·
  <a href="#高级动作">高级动作</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="#交流与反馈">交流与反馈</a>
</p>

**安装要求：** 已接好总线设备的 ThinkHome P9S 网关，Home Assistant（HA）2024.1.0 或更高版本。建议 HA 和网关在同一网段。

**当前版本：** 1.0.0。从旧版升级请先看[升级提醒](#升级提醒)，无需重新添加网关。

## 快速安装

### 第一步：安装集成

**推荐用 HACS 安装。** 打开 **HACS → 右上角菜单 → 自定义存储库**，粘贴下方地址，类别选择 **集成（Integration）**。添加后搜索 **ThinkHome Local**，点击下载。

```text
https://github.com/yiios/ha-thinkhome-local
```

<details>
<summary>没有 HACS？手动安装</summary>

从 [Releases](https://github.com/yiios/ha-thinkhome-local/releases) 下载压缩包并解压。把 `thinkhome_p9s` 文件夹放进 HA 配置目录下的 `custom_components/`。如果没有这个目录，先创建它。

检查文件路径：`custom_components/thinkhome_p9s/manifest.json`。不要多套一层仓库目录，也不要改文件夹名。

</details>

安装完成后，**重启 Home Assistant**。

### 第二步：添加网关

1. 打开 **设置 → 设备与服务 → 添加集成**，搜索 **ThinkHome Local**。
2. 选择 **自动扫描局域网内的网关**。如果要填写网段前缀，例如网关 IP 是 `192.168.1.50`，就填 `192.168.1`。发现多台网关时，按 IP 和编号选择。
3. 扫不到时，返回上一步，选择 **手动输入网关的局域网 IP**。默认 TCP 端口是 `3030`。
4. 添加成功后等待约 45 秒，再打开 **设置 → 设备与服务 → ThinkHome Local** 查看设备。以后网关 IP 变了，集成会按网关编号尝试重新连接。

### 第三步：确认设备和房间

> **家里有智能断路器（空开）？** 添加后默认允许控制。不要靠逐个拉闸来辨认回路，尤其是冰箱、路由器等设备的供电回路。只想查看状态时，在网关的集成条目中打开 **配置 → 全局只读观测模式**。开启后仍能接收状态，但不能控制设备或校时。

先在墙上开关一盏灯，看看 HA 中哪个开关跟着变化。这个开关就是 HA 里的一个「实体」。确认对应关系后，给实体改名、分配房间。如果未开启只读模式，再从 HA 开关这盏灯，确认灯能响应。有些设备要等第一次上报状态才会出现。

**想用 iPhone 控制？** 在 HA 中添加 **HomeKit Bridge**，选择已确认的灯光、窗帘、空调等实体，再用 iPhone「家庭」App 扫描 HA 提供的配对二维码。建议先不要把门锁和关键供电回路加入 Apple 家庭。

<table>
  <tr>
    <td align="center" width="33.3%">
      <img src="assets/demo_ha_living.png" alt="Home Assistant 客餐厅控制" width="260" />
      <br />
      <sub><b>Home Assistant · 客餐厅</b><br />温湿度、灯光、空调、地暖和窗帘</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="assets/demo_homekit_living.png" alt="Apple HomeKit 客餐厅控制" width="260" />
      <br />
      <sub><b>Apple 家庭 · 客餐厅</b><br />灯光、电动窗帘、大金空调和海林地暖</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="assets/demo_homekit_bedroom.png" alt="Apple HomeKit 卧室多房间暖通" width="260" />
      <br />
      <sub><b>Apple 家庭 · 卧室区</b><br />卧室灯光、各房间的空调和地暖</sub>
    </td>
  </tr>
</table>

## 升级提醒

> **如果自动化里有 `thinkhome_p9s.set_security_arm`，请先停用或移除该动作。** 旧指令实际修改的是传感器灵敏度，不能布防或撤防，本版已移除。`set_trigger_sensor_cfg` 也不能代替它。防区的 `armed` 只能用来查看设备上报的布撤防状态。

**更新集成后重启 HA 即可。** 默认名称会自动改为 **ThinkHome Local**，自定义名称会保留。安装目录、动作和事件仍使用 `thinkhome_p9s`，请勿重命名目录或批量替换自动化中的前缀。

| 之前使用的功能 | 升级后请检查 |
|---|---|
| 定时校时自动化 | 确认 HA 时区正确。本版会在收到网关时间后按需[自动校时](#面板时间不准怎么办)，可停用原来的定时任务，避免重复发送 |
| 空调或影音自动化 | 在实体页面核对风速档位和信号源。可选项现在取决于设备型号，旧自动化里的名称可能需要更新 |
| 电表传感器 | 第 1 路沿用原来的实体 ID。使用其他回路时，请重新核对回路编号和单位 |

本版还支持[用面板控制空调、地暖和新风](#面板显示与按键)、[控制已有的调光组](#灯光与调光组)、[用电量查询和告警联动](#自动化示例)，以及[上传本地场景](#高级动作)。

## 支持的设备

日常开关、调光和调温可以直接在设备页操作。表中的「动作」可在脚本或自动化中调用；「只读」表示只能查看状态。实际功能取决于设备型号、接线和固件。

| 设备 | 常见型号或类型 | 在 HA 中可以做什么 |
|---|---|---|
| 灯控与继电器 | P8C、墙壁开关 | 分路开关灯，在墙上操作后查看对应状态 |
| 四路调光 | P4DC | 每路可单独开关、调节亮度（0–100%），不支持调色温 |
| 调光与双色温灯 | DIMMER、CCT、DALI | 单独控制每路灯或已有的灯组；部分型号可调色温 |
| 彩光灯带 | RGBW | 调节亮度、颜色和色温；通过动作设置模式和渐变时间 |
| 智能断路器与电表 | P9C | 分合闸，按回路查看电量、电压、电流、频率、功率因数、各类功率和保护状态 |
| 墙面面板 | K8pro、KSwitch | 设置屏幕、背光和指示灯，校时、绑定按键、联动温控设备或查询电量。功能因面板而异 |
| 环境与人体感应 | K8pro、环境传感器、PIR | 查看温湿度、光照、PM2.5、PM10、CO₂、VOC、甲醛、噪声或人体移动状态 |
| 中央空调 | P9X-KT | 分区开关、设置模式、温度、风速和摆风，重新扫描分区 |
| 中央地暖 | P9X-DN | 分区开关和调温（每档 0.5 °C），查看室温和阀门状态，解锁海林 9026 面板 |
| 中央新风与全热交换 | P9X-XF | 设置风速、模式、送排风和旁通，查看滤网、温湿度、空气质量和故障 |
| 多区影音 | P9X-YY 等 | 在音乐分区查看和切换曲目。播放器、功放和投影仪分别提供相应的控制按钮 |
| 窗帘与百叶帘 | P9X-CL | 开、关、暂停，调节开合度和百叶角度；可通过动作控制旧款窗帘或设置电机参数 |
| 防区与安防传感器 | `0x31` | 查看报警、开门超时、低电量、防拆和信号强度。布撤防状态只读 |
| 传统有线电锁 | `0x22` | 开锁、关锁、查看锁状态和震动告警；通过专用动作消警、对码或清码 |
| 热水器与机械新风 | AO 热水器、`0x14` 机械新风 | **只读**：查看水温、目标温度和加热状态，或机械新风的档位和电源状态 |
| 红外与无线模块 | `0x41`、`0x51` | 学习或发送遥控按键，支持松下空调红外键号映射 |
| 网关 | P9S | 查看连接状态、扫描分区、同步面板时间、上传本地场景 |

调光组、保护状态、场景上传和面板联动已通过离线测试，尚未在所有型号上实测。**网关收到指令不等于设备执行成功**，首次使用时请现场确认。

## 常用操作

[面板校时](#面板时间不准怎么办) · [显示与按键](#面板显示与按键) · [调光](#灯光与调光组) · [空调与地暖](#空调分区与地暖面板) · [电表和告警](#电表和告警)

### 面板时间不准怎么办

<p align="center">
  <img src="assets/showcase_k8pro.png" alt="K8pro 校时：网关上报后按需校正，也可在 ThinkHome 主机的配置中手动同步，结果请在面板上核对" width="100%" />
</p>

**平时不用定时校时。** 网关上报时间时，集成会与 HA 的本地时间比较。如果日期或时间不一致、日期无效，或网关使用旧格式，集成会发出校时指令。没有收到时间上报时，不会自动校时。

如果 K8pro 面板显示的时间不对：

1. 先核对 HA 的时间和时区。面板上没有时钟时，先打开该面板的 **屏幕显示时间**。这个开关只控制显示，不负责校时。
2. 等扫描结束，确认未开启只读模式，在网关设备页点击 **ThinkHome 主机 → 配置 → 同步面板时间**。这会同步该网关下的所有面板，不能只选一块。
3. **到面板前核对时间。** HA 无法读取面板实际显示的时间。如果只有一块面板不准，不要为它修改整个 HA 的时区。

<details>
<summary>如何判断是否发过校时指令？</summary>

在 **开发者工具 → 状态** 中找到「同步面板时间」按钮，查看它的属性。也可以[下载诊断文件](#如何反馈问题)。

| 想确认什么 | 查看哪些字段 |
|---|---|
| 何时发的？谁触发的？ | `clock_sent_at` 是发送时间。`clock_source` 为 `gateway_report` 表示自动校时，`button` 表示手动点击，`service` 表示调用动作 |
| 发给网关的时间是多少？ | `last_time_sync`，在诊断文件中叫 `last_time_sync_iso`。如果调用 `sync_time` 时指定了带时区的时间，集成会先转换成 HA 所在时区的时间 |
| 网关快了还是慢了？ | `gateway_report_at` 是最后收到时间上报的时刻。`gateway_offset_seconds` 为正表示网关偏快，为负表示偏慢，日期无效则显示未知 |
| 校时后网关又上报过吗？ | `gateway_report_after_send` 表示最近一次上报是否晚于最近一次校时。`gateway_report_prior_send_at` 是该次上报之前最后一次校时的时间。两者都不能证明面板已同步 |
| 为什么时间看起来正确，仍然触发校时？ | 集成比较日期和时间，精确到秒，不比较星期。年份使用旧格式也会触发校时。`gateway_year_order` 和 `clock_sent_year_order` 分别记录收到和发出的年份字节序 |
| 能读到面板时间吗？ | `panel_clock_status` 为 `no_readback` 表示无法读取 |

扫描期间，集成只记录最近一次上报的结果，扫描结束后再决定是否发送 HA 当前时间。同一秒内不会重复自动校时。只读模式下或检测到网关正在升级时，自动和手动校时都不会发送指令。

有多台网关时，请在调用 `thinkhome_p9s.sync_time` 时指定 `coord_id`。留空会选中全部网关，只要其中一台处于只读模式，所有网关都不会收到本次指令。

</details>

### 面板显示与按键

| 想做什么 | 怎么设置 |
|---|---|
| 让 K8pro 显示时钟或温度 | 在这块面板的设备页，分别打开 **屏幕显示时间** 或 **屏幕显示温度** |
| 让面板显示用电量 | **屏幕显示用电量** 是实验性功能，新建时默认禁用。启用并打开它后，如果面板支持电量查询，还需[配置自动化](#自动化示例)来指定电量传感器 |
| 调整夜间指示灯、背光或按键颜色 | 在网关设备页设置。这些设置会影响同一网关下的所有面板 |
| 给按键换个用途 | 可以绑定灯光、窗帘、本地场景或 HA 自动化。先记下原来的用途，建议先用闲置按键试试[单击开关落地灯](#自动化示例) |
| 用 KSwitch 控制空调、地暖或新风 | 调用 `bind_kswitch_target`，选择同一网关下的分区。默认由 HA 转发操作并同步状态。如果面板已经直接连接温控设备，设置 `direct_connection: true`，避免重复控制 |

### 灯光与调光组

**P4DC 单路调光：** 在设备页找到 **亮度 CH1** 至 **亮度 CH4**，拖动对应滑块。调到 0% 会关灯，也可以用对应的「调光灯」实体开关。直接开灯时优先恢复该路上次的非零亮度。如果集成启动后还没收到过非零亮度，则使用 100%。

**控制已有的灯组：** 先用墙上的按键操作一次整个灯组。HA 收到灯组亮度或关灯状态后，才会出现「调光组 #N」。收到有效色温后，才可以调节整组色温。开灯时同样优先恢复上次的非零亮度，没有记录时使用 20%。集成不会创建灯组或更改组内成员。

### 空调分区与地暖面板

**空调少了一个房间，或刚换过室内机？**

1. 用墙上的线控器调整一次温度，看 HA 中有没有对应分区。只识别到空调品牌时，HA 还不能确定有哪些分区。
2. 如果仍然缺少分区，在网关设备页点击 **配置 → 重新发现空调分区**。约 90 秒后查看 **诊断 → 空调分区扫描**。「收到」是本次找到的分区总数，「新增」是其中第一次发现的分区数。扫描不会删除旧分区。
3. **找不到这个按钮？** 在集成条目的 **配置** 中勾选 **空调分区延长扫描**。集成会重新连接这台网关并扫描 90 秒。两种扫描都不会给室内机对码或分配地址。

**如何解锁海林 9026 地暖面板？**

1. 查看该房间地暖实体的 `route` 属性，确认分区编号。P9X-DN 默认列出第 1–4 路，其他分区在上报状态后出现。
2. 打开 **ThinkHome 中央地暖 → 配置**，点击对应的 **解锁地暖面板 #N**。例如 `route` 是 2，就点「解锁地暖面板 #2」。这不会改变开关状态或设定温度。
3. 查看 `panel_lock`：`0` 表示已解锁，`2` 表示全锁。如果状态未知或未收到确认，先到墙上试着调温。

### 电表和告警

- **查看用电量：** 按设备和回路编号（`route`）选择电表。统计用电量时选单位为 `kWh` 的传感器，不要用「电量原始计数」。
- **查看用电异常：** 收到相应状态后，HA 会分别显示「电表通信故障」「过载保护」「上下限保护」和「电表预警」。集成不会根据这些信号自动分合闸。
- **查看防区和电锁告警：** 低电量和防拆各有一个传感器。传统电锁的 `alarm` 表示曾收到震动告警，发送消警指令后仍需现场确认。

<details>
<summary>电表和防区的状态值怎么读？</summary>

| 属性 | 含义 |
|---|---|
| `protection` | `clear` 正常，`lower` 低于下限，`upper` 高于上限 |
| `status` | `normal` 正常，`standby` 待机，`warning` 预警 |
| `transmitter_battery_fault` | 发射器电池故障，与布撤防无关 |

</details>

## 自动化示例

前两个例子是自动化，第三个是脚本。**请把示例中的设备编号、按键号和实体 ID 换成你家的实际值。** 不知道设备编号时，可以先看[如何查找编号](#高级动作)。

**如何监听事件？** 在 **开发者工具 → 事件** 中输入事件名，开始监听，再操作一次面板。用收到的数据填写自动化中的 `event_data`。保存后请从面板触发测试，直接在 HA 中运行动作不会提供面板事件数据。

<details>
<summary>示例一：单击墙上的按键，打开或关闭落地灯</summary>

1. 找一个闲置按键。在 **开发者工具 → 动作**（旧版叫「服务」）中选择 `thinkhome_p9s.bind_panel_key`，填写面板编号和按键号，手势选 `single`，目标类型选 `ha_event`。这会更改该按键的绑定。
2. 监听 `thinkhome_p9s_button_press`，单击按键，记下 `terminal_id`、`key_num` 和 `gesture_name`。
3. 新建一条空白自动化，切换到 YAML 编辑器，粘贴以下内容。替换按键数据和落地灯的实体 ID，保存后再按一次按键。

```yaml
alias: 客厅面板单击切换落地灯
trigger:
  - platform: event
    event_type: thinkhome_p9s_button_press
    event_data:
      terminal_id: "101BE203CCCC0001"
      key_num: 3
      gesture_name: single
action:
  - service: light.toggle
    target:
      entity_id: light.living_room_floor_lamp
```

</details>

<details>
<summary>示例二：在 KSwitch 面板上查看今日用电量</summary>

1. 监听 `thinkhome_p9s_energy_query`，在面板上查询电量。确认能收到事件，记下面板编号 `terminal_id` 和分区编号 `route`。
2. 选择一个单位为 `kWh`、统计**今日用电量**的传感器。不要用电表的累计读数。如果面板显示其他周期，请选取相同周期的数据。
3. 新建自动化，替换下面的两个编号和所有 `sensor.energy_today`。传感器不可用、单位不匹配或读数超出范围时，这条自动化不会发送数据。

```yaml
alias: 面板查询今日用电
trigger:
  - platform: event
    event_type: thinkhome_p9s_energy_query
    event_data:
      terminal_id: "AA03000000000062"
      route: 1
condition:
  - condition: template
    value_template: >-
      {{ is_number(states('sensor.energy_today')) and
         state_attr('sensor.energy_today', 'unit_of_measurement') == 'kWh' and
         0 <= (states('sensor.energy_today') | float(0)) <= 16777.215 }}
action:
  - service: thinkhome_p9s.set_kswitch_energy
    data:
      tid: "{{ trigger.event.data.terminal_id }}"
      route: "{{ trigger.event.data.route }}"
      key_num: 64
      kwh: "{{ states('sensor.energy_today') }}"
```

</details>

<details>
<summary>示例三：用仪表盘按钮调高电视音量</summary>

假设红外模块的 5 号键已经学会了电视的「音量加」。新建一个 HA 脚本，在 YAML 编辑器中粘贴以下内容，替换模块编号、通道和按键号。使用无线模块时，把 `family` 改为 `"0x51"`。保存后把脚本添加到仪表盘，点击按钮，确认电视音量是否变化。

```yaml
alias: 客厅电视音量加
sequence:
  - service: thinkhome_p9s.send_ir_key
    data:
      tid: "AA03000000000041"
      family: "0x41"
      route: 1
      key_num: 5
      action: 1
```

</details>

<details>
<summary>查看全部 4 个事件及字段说明</summary>

每个事件都包含集成条目编号 `entry_id`、网关编号 `coord_id` 和设备编号 `terminal_id`。

| 事件 | 何时触发 | 主要字段 |
|---|---|---|
| `thinkhome_p9s_button_press` | 按下已绑定为 HA 虚拟按键的面板按键 | `key_num` 是按键号，`gesture_name` 是手势名称，`gesture` 是手势编号 |
| `thinkhome_p9s_energy_query` | 面板查询用电量，且网关就绪、允许写入 | `route` 是面板分区，`key_num` 为 64。需要自行选择电量传感器 |
| `thinkhome_p9s_work_reminder` | 设备正在运行，且上报的运行时长大于零。每次运行只提醒一次 | `route` 是回路编号，`minutes` 是运行分钟数 |
| `thinkhome_p9s_security` | 防区或电锁主动上报告警或重启 | `route` 是分区，`family` 是设备类型，`event` 是具体事件 |

- 运行提醒在设备停止、时长归零或同一路 P9C 明确上报关闭后重新计数。网关重连不会重复提醒，重新加载集成则会清空提醒记录。
- 安防事件包括 `alarm`（报警）、`open_timeout`（开门超时）、`battery_low`（低电量）、`tamper`（防拆）、`transmitter_restart`（发射器重启）和 `lock_vibration`（电锁震动）。

</details>

## 高级动作

打开 **开发者工具 → 动作**（旧版叫「服务」），搜索 `thinkhome_p9s.`。例如，要同步面板时间，搜索 `thinkhome_p9s.sync_time`。各动作的参数和取值范围见 [services.yaml](custom_components/thinkhome_p9s/services.yaml)。

**在哪里找设备编号？** 打开 **开发者工具 → 状态**，搜索目标实体，查看右侧的属性。

| 要填的参数 | 在哪里找 |
|---|---|
| `tid`、`panel_tid`、`target_tid` | 分别填写设备、面板或目标设备的 `terminal_id`。复制完整的 16 位十六进制编号，不要用 HA 的 `entity_id` 或诊断文件中带星号的编号 |
| `coord_id` | 在「网关在线状态」的属性中查看。家里有多台网关时，请确认面板、目标设备和场景都在同一台网关下 |
| `route` | 对应设备的分区或回路编号，不是房间号 |

支持 `wait_ack` 的动作可以等待设备回复。**超时只表示没有收到确认，不代表指令没执行。** 请先查看设备实际状态，不要给开锁、清码、断电或场景上传设置自动重试。

<details>
<summary>展开全部 41 个动作（按用途分组）</summary>

- **面板按键与指示灯**：`bind_panel_key`、`unbind_panel_key`、`start_panel_key_learning`、`cancel_panel_key_learning`、`set_panel_key_led`
- **面板屏幕、时钟与温控绑定**：`sync_time`、`set_panel_display`、`set_panel_light`、`bind_panel_climate`
- **调光 / 彩光**：`set_dimmer_group`、`set_dimmer_config`、`set_dimmer_period`、`set_rgbw_mode`、`set_rgbw_period`
- **空调 / 地暖 / 新风**：`set_ac_mode`、`set_floor_mode`、`set_fresh_air`、`set_panel_lock`
- **窗帘 / 传统电锁**：`set_curtain_legacy`、`set_curtain_function`、`set_curtain_config`、`set_legacy_lock`
- **影音**：`set_music_tcon`、`set_music_option`
- **传感器与用电参数**：`set_trigger_sensor_cfg`、`set_quantify_sensor_cfg`、`set_power_detection_power`、`set_power_detection_cfg`
- **终端底座与墙面面板**：`set_system_base_setting`、`set_kswitch_state`、`set_kswitch_energy`、`set_kswitch_setting`、`set_wall_switch`
- **KSwitch / 本地场景**：`bind_kswitch_target`、`unbind_kswitch_target`、`upload_local_pattern`
- **红外 / 无线**：`send_ir_key`、`send_panasonic_ir_key`
- **场景与调试**：`trigger_keypad_scene`、`query_device`、`send_raw_command`

</details>

<details>
<summary>绑定、场景上传和设备设置的注意事项</summary>

**KSwitch 温控绑定**

- 用 `bind_kswitch_target` 绑定、`unbind_kswitch_target` 解绑。`bound_type` 可选 `ac`（空调）、`floor_heat`（地暖）或 `fresh_air`（新风）。
- 默认会把设置写入面板，HA 收到面板返回的对应关系后才更新绑定。`wait_ack` 决定动作是否等待这条回复。只想修改 HA 中的记录时，设置 `write_panel: false`。

**上传本地场景**

1. 调用 `upload_local_pattern`，选择一个未使用的场景号（1–63）。有多台网关时必须指定 `coord_id`。
2. 每个场景可以包含 1–128 个动作。`value` 可以是 24 位整数或 6 位十六进制字符串。
3. 集成先检查所有参数，再逐项上传。每一项都要等网关确认后才会继续。**中途失败时，已写入的内容不会自动撤销。** 请先检查网关上的场景，再决定是否重新上传。
4. 上传完成后，请在目标网关上测试场景能否离线执行。

**设备设置与限制**

- 传统电锁返回 `code_action: 1` 表示对码，`0` 表示清码。收到回复不代表操作成功，请现场核对。
- 窗帘、地暖、传统电锁和防区实体的 `settings` 保存设备上报的设置。环境传感器的 `settings_by_route` 按分区保存关联值、阈值和校准偏移量。自动化里无需再把偏移量加到测量值上。
- 目前不支持控制 AO 热水器和机械新风，也不支持初始化地暖或给触发传感器对码、清码。`query_device` 不能主动查询开关、调光、彩光、热水器和机械新风。状态为「未知」不代表设备已关闭或读数为零。

</details>

## 常见问题

### 扫不到网关怎么办

确认 HA 与网关在同一网段，局域网没有开启客户端隔离。如果用容器运行 HA，请检查容器网络是否允许 UDP 1011 和 TCP 3030 通信。知道网关 IP 时也可以直接手动添加。

### 网关在线，为什么有些设备没出现

先在墙上操作一次对应设备，看看 HA 中是否出现新实体。「网关在线状态」的 `discovered_terminals` 属性显示已发现的设备总数。刚接入新设备时，可以在集成条目的 **配置** 中勾选 **立即重新扫描整个总线**。如果只是少了空调分区，先试试[单独扫描空调分区](#空调分区与地暖面板)。

### 设备时常断线，指令会自动重发吗

不会。即使没有收到回复，集成也不会自动重发指令。长时间没有收到网关心跳或设备状态时，集成会在执行部分控制操作前尝试重连并核对网关身份。请先确认设备的实际状态，再决定是否重试。

### 为什么升级后风速选项或影音按钮变了

空调会按型号显示可用风速，无法识别型号时使用通用档位。影音设备的按钮也会随类型变化：

- **播放器**：播放、暂停、停止。
- **功放**：音量、静音、信号源。
- **投影仪**：电源、信号源。
- **时序器**：不提供通用播放按钮和整机电源开关。

### 如何反馈问题

1. 打开 **设置 → 设备与服务 → ThinkHome Local**，在对应网关的条目菜单中选择 **下载诊断信息**。
2. 记下 HA 和集成版本、设备型号、操作时间、预期结果，以及面板和 HA 实际显示的状态。如果需要调试日志，启用后复现一次问题，随即停用。
3. **分享前检查隐私信息。** 诊断文件会遮盖部分 IP、MAC 地址和设备编号，但原始报文与调试日志中可能仍有设备标识。请先遮盖敏感内容，再[提交问题](https://github.com/yiios/ha-thinkhome-local/issues)。

<details>
<summary>如何查看诊断文件？</summary>

| 问题 | 建议查看 |
|---|---|
| 网关重连、状态延迟 | `gateway.heartbeat_sessions` 记录当前和过去的连接。`cmd06_writes` 是对应的心跳应答次数。`last_ac_status_s` 表示从连接建立到最后一次收到空调状态经过了多少秒 |
| 缺少空调分区 | `ac_scan` 是最近一次扫描结果。`terminals` 中的 `ac_routes` 列出集成启动以来发现的分区。`ac_routes_last_session` 只记录最近一次连接中主动上报状态的有效分区，不含控制回复和空分区 |
| 空调档位或型号不符 | `ac_last_da_report`、`px_profile`、`px_operating_mode` 分别记录最近的配置、识别信息和运行模式。空值表示尚未收到相关信息。空调实体还提供 `panel_lock` 和 `raw_error_code` |
| 面板控制了错误的房间 | 在 `kswitch_bindings` 中核对面板、目标设备和分区编号。时间不准时请看[面板校时说明](#面板时间不准怎么办) |

</details>

## 交流与反馈

遇到问题或希望支持新设备，欢迎[提交 GitHub Issue](https://github.com/yiios/ha-thinkhome-local/issues)。如果想交流安装经验、分享自动化或 HomeKit 用法，也可以加入微信交流群。

<p align="center">
  <img src="assets/wechat_qr.png" alt="微信扫码加入智轩 ThinkHome 智能家居交流群（微信号：limo-on）" width="260" />
</p>

<p align="center">
  微信扫码或搜索微信号 <b><code>limo-on</code></b> 添加好友，备注「智能家居交流群」。
</p>

## Star 趋势

<a href="https://www.star-history.com/#yiios/ha-thinkhome-local&amp;Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=yiios/ha-thinkhome-local&amp;type=Date&amp;theme=dark" />
    <img src="https://api.star-history.com/svg?repos=yiios/ha-thinkhome-local&amp;type=Date" alt="ThinkHome Local 在 GitHub 上的累计 Star 数随时间的变化" width="100%" />
  </picture>
</a>

## 免责声明

- 本项目由社区维护，按 [MIT 许可证](LICENSE) 免费开源，与设备厂商无关。
- 操作智能断路器等强电设备前，请确认回路用途和所连接的设备。使用本集成的风险由使用者自行承担。
