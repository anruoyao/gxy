# 工学云自动打卡项目说明 & 支付宝刷脸预授权功能开发文档

> 本文档用于交接给另一个编程 Agent 继续开发“支付宝刷脸预授权/安心卡”功能。
> 文档包含：项目介绍、当前账号与服务器配置、项目使用方法、已完成的逆向结论、推荐实现方案与验收标准。

---

## 1. 文档目的与交接说明

### 1.1 目标

在现有“工学云自动打卡”项目中，增加以下能力：

1. 打卡接口返回 `msg=304`（支付宝人脸认证）时，不再直接失败，而是：
   - 自动调用接口生成支付宝“安心卡”刷脸预授权链接；
   - 把链接/二维码发送到管理员邮箱；
   - 轮询查询用户是否已完成刷脸；
   - 验证成功后，自动提交补卡，完成本次签到。
2. 刷脸动作必须由账号本人完成，程序只负责生成链接、通知、轮询和补卡提交，**不自动绕过人脸**。

### 1.2 当前状态

- 分散打卡、每账号代理、设备指纹差异化：**已实现并部署到测试服务器**。
- `304 → createAxdjk → 支付宝刷脸 → queryAxdj 返回成功`：**已用真实账号验证通过**。
- `304 → attendanceReplace/v6/save 补卡提交`：**接口和字段已从 App 逆向确认，但尚未用真实 304 的 `attendanceId` 跑通**，需要下一步实现并实测。
- 本功能尚未写入代码，本文档是开发交接文档。

### 1.3 安全约定

- 服务器完整账号配置（手机号、密码、SMTP 密码、代理订阅）在：
  `/opt/gongxueyun/user/config.json`（权限 600）。
- 本文档中的手机号已脱敏；**不要**把服务器 `config.json`、`subscription.url`、代理节点密码、邮箱密码复制到公开仓库或文档。
- 生成的 `registerUrl` / `outRegisterNo` 是账号专属、有时效的，日志中建议脱敏，邮件中只发给管理员/账号本人。

---

## 2. 项目介绍

### 2.1 项目是什么

这是一个针对“工学云”实习 App 的自动打卡辅助程序，主要能力：

- 多账号支持（当前 5 个账号）；
- 登录、获取实习计划、上下班/休息日打卡；
- 自动处理 `302` 图形点选验证码；
- 对 `303/304` 风控发送告警邮件；
- 每账号独立设备指纹、独立代理 IP；
- 打卡时间分散，避免多账号同一时刻集中提交；
- 打卡结果邮件通知 + 管理员汇总邮件。

### 2.2 技术栈

- Python 3.11/3.12；
- `requests` 调用工学云 API；
- `onnxruntime` + OpenCV + OCR 模型识别点选/滑块验证码；
- `mihomo`（Clash.Meta）提供每账号独立代理出口；
- Linux + cron 定时执行；
- GitHub Actions 有一个混淆入口 `action.py`，但测试服务器实际运行的是 `run_slot.py` + 可读源码。

### 2.3 关键目录与文件

| 路径 | 作用 |
|---|---|
| `main.py` | 单账号流程、批量执行、汇总邮件 |
| `run_slot.py` | 服务器定时入口，按时间槽执行；处理工作日/休息日 |
| `step/login.py` | 登录/复用 token |
| `step/fetchPlan.py` | 获取实习计划 |
| `step/clockIn.py` | 打卡业务层：调用 API、发通知/告警 |
| `util/ApiService.py` | 工学云 API 封装：登录、计划、打卡、验证码、代理、304 兜底 |
| `util/CaptchaUtils.py` / `util/ocr.py` | 点选/滑块验证码识别 |
| `util/CryptoUtils.py` | AES 加密、`create_sign()` 签名 |
| `util/EmailService.py` | 打卡通知、人脸验证告警、管理员汇总邮件 |
| `util/CheckinScheduler.py` | 分散打卡计划生成（随机时间、30 分钟最小间隔） |
| `manager/ConfigManager.py` | 多账号 `config.json` 读写 |
| `manager/UserInfoManager.py` | 每账号登录信息缓存 |
| `manager/PlanInfoManager.py` | 每账号实习计划缓存 |
| `user/config.json` | 账号配置（服务器上是真实数据，权限 600） |
| `user/userInfo.json` | 每账号 token/用户信息缓存 |
| `user/planInfo.json` | 每账号实习计划缓存 |

### 2.4 当前打卡调度

服务器 crontab（北京时间）：

```cron
# 工学云自动打卡（工作日 7:00 上班 / 16:00 下班；休息日 08:00-14:00 分散）
0 7  * * * /bin/bash -c 'sleep $((RANDOM & 63)); cd /opt/gongxueyun && flock -n /tmp/gongxueyun.lock .venv/bin/python run_slot.py 09 >> /opt/gongxueyun/cron.log 2>&1'
0 8  * * * /bin/bash -c 'sleep $((RANDOM & 63)); cd /opt/gongxueyun && flock -n /tmp/gongxueyun.lock .venv/bin/python run_slot.py 12 >> /opt/gongxueyun/cron.log 2>&1'
0 16 * * * /bin/bash -c 'sleep $((RANDOM & 63)); cd /opt/gongxueyun && flock -n /tmp/gongxueyun.lock .venv/bin/python run_slot.py 17 >> /opt/gongxueyun/cron.log 2>&1'
```

- `run_slot.py 09`：工作日上班卡；
- `run_slot.py 12`：休息日/节假日休息卡；
- `run_slot.py 17`：工作日下班卡；
- 上班窗口 `07:00-11:00`，休息日窗口 `08:00-14:00`，下班窗口 `16:00-20:00`；
- 5 个账号随机顺序、随机时间，相邻账号间隔不少于 30 分钟；
- 进程会在窗口内等待，`flock` 防止重复启动。

### 2.5 风控处理现状

`util/ApiService.py` 中：

- `302`：点选验证码，自动 OCR 识别后重试；
- `303`：活体检测，脚本无法自动完成，返回 `verification_required=True`，发告警邮件；
- `304`：支付宝人脸认证，当前会先尝试点选验证码绕过和设备参数兜底；失败后返回 `verification_required=True`，发告警邮件。
- **本次要开发的是 304 的“支付宝安心卡刷脸预授权 + 补卡”链路。**

### 2.6 当前代理配置

服务器运行 mihomo（systemd 服务名 `mihomo`），为每个账号提供独立本地端口：

| 账号序号 | 本地代理 | 主节点 | 备用节点 |
|---|---|---|---|
| 账号 1 | `http://127.0.0.1:7901` | 台湾家宽_01 | 台湾家宽_07 |
| 账号 2 | `http://127.0.0.1:7902` | 台湾家宽_03 | 台湾家宽_08 |
| 账号 3 | `http://127.0.0.1:7903` | 台湾家宽_04 | 台湾家宽_09 |
| 账号 4 | `http://127.0.0.1:7904` | 台湾家宽_06 | 台湾家宽_02 |
| 账号 5 | `http://127.0.0.1:7905` | 台湾家宽_09 | 台湾家宽_05 |

- 代理配置目录：`/opt/gongxueyun/proxy`；
- mihomo 配置：`/opt/gongxueyun/proxy/config.yaml`；
- 订阅更新：`/opt/gongxueyun/proxy/update_subscription.sh`；
- 代码通过 `ConfigManager.get("proxy")` 读取每账号顶层 `proxy` 字段；
- `ApiService._get_proxies()` 给所有工学云 API 请求加代理。

---

## 3. 当前账号配置

> 完整手机号、密码、SMTP 密码在服务器 `/opt/gongxueyun/user/config.json`，本文档只列脱敏信息和开发所需配置。

| 序号 | 手机号 | 打卡城市/区域 | 设备指纹 | 代理端口 | 备注 |
|---|---|---|---|---|---|
| 0 | 177****7387 | 德州市 · 天衢新区 | Xiaomi 14 / Android 15 | 7901 | 目前未触发风控 |
| 1 | 189****7614 | 西咸新区 · 沣西新城 | Redmi K70 / Android 14 | 7902 | — |
| 2 | 182****9313 | 西安市 · 高新区 | vivo X100 / Android 14 | 7903 | — |
| 3 | 153****5124 | 酒泉市 · 肃州区 | OPPO Find X7 / Android 14 | 7904 | 曾触发 304；**已完成一次支付宝安心卡刷脸预授权测试** |
| 4 | 184****0715 | 兰州市 · 城关区 | HONOR Magic6 / Android 14 | 7905 | 曾触发 304 |

所有账号：

- `clockIn.mode = customize`；
- `clockIn.time.start = 9:00`，`clockIn.time.end = 17:00`（实际调度由 `run_slot.py` 窗口控制）；
- 位置经纬度、详细地址在 `user/config.json` 的 `clockIn.location`；
- 设备指纹在 `device` 字段，已做差异化并固定；
- 代理在顶层 `proxy` 字段。

配置结构示例（真实密码已省略）：

```json
[
  {
    "config": {
      "user": {
        "phone": "153****5124",
        "password": "***"
      },
      "clockIn": {
        "mode": "customize",
        "location": {
          "address": "甘肃省 · 酒泉市 · 肃州区 · ***",
          "latitude": "***",
          "longitude": "***",
          "province": "甘肃省",
          "city": "酒泉市",
          "area": "肃州区"
        },
        "holidaysClockIn": false,
        "customDays": [1, 2, 3, 4, 5],
        "time": {"start": "9:00", "end": "17:00", "float": 1}
      },
      "smtp": {
        "enable": true,
        "host": "smtp.qq.com",
        "port": 465,
        "username": "***",
        "password": "***",
        "from": "工学云签到通知",
        "to": ["***"]
      },
      "device": "{brand: OPPO Find X7, systemVersion: 14, Platform: Android, isPhysicalDevice: true, incremental: PHZ110_11.A.45}",
      "proxy": "http://127.0.0.1:7904"
    }
  }
]
```

建议新增的每账号配置（开发时使用）：

```json
"alipayFaceAuth": {
  "enabled": true,
  "pollIntervalSeconds": 20,
  "timeoutSeconds": 900
}
```

- `enabled`：是否启用 304 自动刷脸预授权流程；建议默认 `false`，确认稳定后再开。
- `pollIntervalSeconds`：轮询 `queryAxdj` 的间隔。
- `timeoutSeconds`：等待用户完成刷脸的最长时间；超时后发失败告警并继续后续账号。

---

## 4. 项目使用

### 4.1 本地运行

```bash
cd /home/zyb/code/gongxueyunClockIn
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# 编辑 user/config.json，填入账号、位置、SMTP
.venv/bin/python main.py
```

本地 `main.py` 会按账号顺序立即执行，不走分散调度；分散调度由服务器 `run_slot.py` 负责。

### 4.2 服务器运行

项目目录：`/opt/gongxueyun`，虚拟环境：`/opt/gongxueyun/.venv`。

```bash
cd /opt/gongxueyun

# 手动执行某时间槽
.venv/bin/python run_slot.py 09   # 上班/工作日
.venv/bin/python run_slot.py 12   # 休息日
.venv/bin/python run_slot.py 17   # 下班

# 只验证调度计划，不执行打卡
DRY_RUN=1 .venv/bin/python run_slot.py 09
```

### 4.3 日志与排查

```bash
tail -f /opt/gongxueyun/main.log
grep '分散打卡计划' /opt/gongxueyun/main.log | tail -5
tail -f /opt/gongxueyun/cron.log
systemctl status mihomo
journalctl -u mihomo -n 50
```

### 4.4 邮件

- 每账号打卡成功/失败会发通知邮件；
- 303/304 会发“需要人脸验证”告警邮件；
- 全部账号执行完会发管理员汇总邮件；
- 管理员邮箱：`smtp.admin` 配置，默认 `2195299055@qq.com`。

### 4.5 代理与回滚

```bash
# 更新代理订阅并重启 mihomo
/opt/gongxueyun/proxy/update_subscription.sh

# 关闭某账号代理：编辑 /opt/gongxueyun/user/config.json，删除该账号的 proxy 字段
# 恢复完整配置备份（会同时回滚设备指纹和代理）
cp /opt/gongxueyun/user/config.json.bak.20261207_182148 /opt/gongxueyun/user/config.json
```

### 4.6 Git 部署状态（重要）

服务器当前是**直接部署**状态：

- 已修改（tracked）：`main.py`、`util/ApiService.py`；
- 新增（untracked）：`run_slot.py`、`util/CheckinScheduler.py`；
- 本地仓库也有同样的改动。

如果本地提交并推送到 GitHub，服务器 `git pull` 前要先清理本地冲突：

```bash
cd /opt/gongxueyun
git checkout -- main.py util/ApiService.py
rm -f util/CheckinScheduler.py
mv -f run_slot.py run_slot.py.deployed
git pull
```

不要在服务器上覆盖 `user/config.json`、`user/userInfo.json`、`proxy/`，这些是运行数据和密钥。

---

## 5. 支付宝刷脸预授权功能：逆向结论

### 5.1 逆向资料位置

- APK：
  `/home/zyb/文档/Trae-CN/temp_20261204_02/apk_analysis/com.smilingmobile.practice/base.apk`
- 之前的接口文档：
  - `/home/zyb/code/gongxueyunClockIn/api.md`
  - `/home/zyb/code/gongxueyunClockIn/api_app_5.46.6.md`
  - `/home/zyb/code/gongxueyunClockIn/book.md`
- 本次深入反编译（blutter）输出在测试服务器：
  - `/tmp/blutter_out/asm/`
  - 关键文件：
    - `asm/gxy_app/pages/attendance/attendance_view.dart`
    - `asm/gxy_app/pages/index/Tabs.dart`
    - `asm/gxy_app/pages/school/attendance_model.dart`

App 是 Flutter AOT，业务逻辑在 `lib/arm64-v8a/libapp.so`，用 blutter 反编译得到伪代码；上述结论来自伪代码中的字符串、方法和字段引用。

### 5.2 303 与 304 是两条不同链路

| 响应 | 含义 | App 行为 |
|---|---|---|
| `303` | 活体检测 | 弹窗确认后设置 `alipayAttendance=true`，调用 `alipayFace()`，使用 `alipays://...appId=2021006127602453...&query=key1=value1&alipayToken=...` |
| `304` | 支付宝安心人脸认证 | 弹窗确认后调用 `searchAlipayAnxin()` → `createAxdjk`，使用返回的 `registerUrl`（`appId=2021003160674131`，安心卡） |

**本次只做 304 链路**。303 的 `alipayToken` 链路不同，暂不处理。

### 5.3 304 完整流程（已还原）

```text
正常打卡 attendence/clock/v6/save
  -> 返回 msg=304，data 中带 attendanceId
  -> App 清空本地 certifyId / attendanceOutRegisterNo
  -> 调用 POST /usercenter/alipay/v1/createAxdjk
       请求头：登录态 headers（authorization/userid/rolekey/version）
       请求体：App 发 {"projectName": ..., "sign": ...}
              实测空对象 {} 也能成功
  -> 返回 data:
       {
         "outRegisterNo": "...",
         "registerUrl": "alipays://platformapi/startapp?appId=2021003160674131&page=pages%2Fanxin-card-api...&outRegisterNo=...&sceneCode=SCENE_REGISTER&thirdPartSchema=taoshenghuo://"
       }
  -> 在支付宝打开 registerUrl
  -> 用户完成刷脸预授权
  -> App/脚本轮询 POST /usercenter/alipay/v1/queryAxdj
       请求体：{"outRegisterNo": "..."}
       未完成：{"code":500,"msg":"核验失败"}
       完成：  {"code":200,"msg":"success"}
  -> 提交补卡 POST /attendence/attendanceReplace/v6/save
       请求体：AttendanceModel JSON + attendanceId + outRegisterNo
              + certifyId + attendanceType="REPLACE" + isReplace=true
       签名：与正常打卡相同的 5 元组
  -> 返回 success，补卡完成
```

### 5.4 关键接口

#### 5.4.1 生成安心卡注册/预授权链接

```http
POST https://api.moguding.net:9000/usercenter/alipay/v1/createAxdjk
```

请求头（与现有 API 一致）：

```python
headers = {
    **HEADERS,
    "authorization": UserInfoManager.get_token(),
    "userid": UserInfoManager.get_userid(),
    "rolekey": UserInfoManager.get("roleKey"),
    "version": "5.31.6",
}
```

请求体（App 实际发送）：

```json
{"projectName": "<当前实习项目名称>", "sign": "<App 签名>"}
```

实测空对象也能成功：

```json
{}
```

响应示例（真实测试，已脱敏）：

```json
{
  "code": 200,
  "msg": "success",
  "data": {
    "outRegisterNo": "<outRegisterNo>",
    "registerUrl": "alipays://platformapi/startapp?appId=2021003160674131&page=pages%2Fanxin-card-api%2Fanxin-card-api%3FjobId%3D...%26projectId%3D...&outRegisterNo=<outRegisterNo>&sceneCode=SCENE_REGISTER&thirdPartSchema=taoshenghuo://"
  }
}
```

注意：

- `registerUrl` 是 `alipays://` 深链，不能直接在浏览器打开；需要手机支付宝扫码或在支付宝内打开。
- 链接是账号专属的，有时效，不要公开传播。
- `outRegisterNo` 要保存，用于后续轮询。

#### 5.4.2 查询刷脸/预授权结果

```http
POST https://api.moguding.net:9000/usercenter/alipay/v1/queryAxdj
```

请求体：

```json
{"outRegisterNo": "<outRegisterNo>"}
```

响应：

```json
{"code":500,"msg":"核验失败"}     // 还未完成刷脸
{"code":200,"msg":"success"}      // 已完成并核验通过
```

伪代码中的轮询逻辑在 `Tabs.dart` 的 `alipayFace()`：

- 读取 `AppConfig.needQueryAxdj` 和 `pendingAxdjOutRegisterNo`；
- `POST /usercenter/alipay/v1/queryAxdj`，body `{"outRegisterNo": ...}`；
- 成功：清空 `needQueryAxdj` / `pendingAxdjOutRegisterNo`，刷新页面；
- 失败/异常：同样清空 pending 标记并打印日志。

#### 5.4.3 补卡提交（304 后真正完成签到）

```http
POST https://api.moguding.net:9000/attendence/attendanceReplace/v6/save
```

这是 App 在 304/303 后用来补卡的接口，不是普通 `attendence/clock/v6/save`。

请求体来自 `AttendanceModel`，在普通打卡字段基础上增加：

| 字段 | 说明 |
|---|---|
| `attendanceId` | 304 响应 `data.attendanceId`，待补卡记录 ID |
| `outRegisterNo` | `createAxdjk` 返回的注册号 |
| `certifyId` | 304/303 响应中的认证流水号（可能为空） |
| `attendanceType` | `"REPLACE"`（补卡） |
| `isReplace` | 补卡标记，建议传 `true` 或 `1`，需要实测确认 |

普通打卡字段（`AttendanceModel` 序列化结果）包括：

```text
address, applyState, appUuid, area, attachments, attendanceId, attendanceType,
attendenceTime, captcha, certifyId, city, className, content, country, createBy,
createTime, depName, description, device, distance, headImg, images, isBeyondFence,
isBeyondFenceStu, isDeleted, isFirstSignInWeb, isReplace, isSYN, jobAddress,
jobAddrPoint, lastAddress, lastDetailAddress, latitude, logDtoList, longitude,
majorName, memberNumber, modifiedBy, modifiedTime, outRegisterNo, planId,
practiceAddress, province, schoolId, state, studentId, studentNumber, stuId,
teacherId, teacherNumber, tpJobId, type, userId, username
```

签名：

```python
sign = create_sign(device, type, planId, userId, address)
```

与现有 `ApiService.submit_clock_in()` 中的签名五元组一致，使用 `util/CryptoUtils.create_sign()`。

### 5.5 304 响应里的 `attendanceId`

App 的反编译伪代码中，304 分支会：

1. 读取 `responses["data"]`；
2. 从 `data` 中取 `attendanceId`；
3. 清空 `AppConfig.certifyId` 和 `AppConfig.attendanceOutRegisterNo`；
4. 后续补卡时把这个 `attendanceId` 放进 `AttendanceModel`。

当前项目日志没有完整打印 304 的 `data`，所以**真实 304 的 `attendanceId` 还没抓到**。开发时必须先加日志：

```python
if responses.get("msg") in ("303", "304"):
    logger.warning("打卡风控响应 msg=%s data=%s", responses.get("msg"), responses.get("data"))
```

然后等下一次真实 304，把 `attendanceId` 记录下来。

### 5.6 已完成的真实测试

账号：`153****5124`（配置索引 3，代理 `7904`）。

1. 调用 `createAxdjk`，成功返回 `outRegisterNo` 和 `registerUrl`。
2. 生成二维码，用户用该账号绑定的支付宝完成刷脸预授权。
3. 调用 `queryAxdj`，返回：

```json
{"code":200,"msg":"success"}
```

结论：

- 生成链接、支付宝刷脸、服务端查询核验这条链路**已验证可行**。
- 还未验证：真实 304 后的 `attendanceReplace/v6/save` 补卡提交。

### 5.7 如何生成链接/二维码（可直接使用）

Python 示例（在项目目录、已设置当前账号后执行）：

```python
import requests
from manager.ConfigManager import ConfigManager
from util.ApiService import ApiService, BASE_URL

ConfigManager.set_current_user(user_index)

svc = ApiService()
headers = svc._get_authenticated_headers()
proxy = svc._get_proxies()

resp = requests.post(
    BASE_URL + "usercenter/alipay/v1/createAxdjk",
    headers=headers,
    json={},              # App 发 {"projectName": ..., "sign": ...}，空对象实测可用
    proxies=proxy,
    timeout=20,
).json()

data = resp["data"]
out_register_no = data["outRegisterNo"]
register_url = data["registerUrl"]
```

生成二维码：

```python
import qrcode

qr = qrcode.QRCode(
    error_correction=qrcode.constants.ERROR_CORRECT_M,
    box_size=12,
    border=4,
)
qr.add_data(register_url)
qr.make(fit=True)
img = qr.make_image(fill_color="black", back_color="white")
img.save("/tmp/face_qr.png")
```

依赖：`qrcode`（Pillow 项目里已有）。记得把 `qrcode` 加入 `requirements.txt`。

---

## 6. 推荐实现方案

### 6.1 新增模块

建议新增 `util/AlipayFaceAuth.py`，职责：

- 调 `createAxdjk` 生成链接；
- 调 `queryAxdj` 查询状态；
- 轮询直到成功/超时；
- 构造补卡 payload 并调 `attendanceReplace/v6/save`；
- 返回结构化结果给 `step/clockIn.py`。

也可以把三个方法直接加到 `util/ApiService.py`，但要保持职责清晰。

### 6.2 ApiService 新增方法

```python
def create_alipay_register(self) -> dict:
    """调用 createAxdjk，返回 {outRegisterNo, registerUrl, raw}"""

def query_alipay_register(self, out_register_no: str) -> dict:
    """调用 queryAxdj，返回原始响应"""

def wait_alipay_register(self, out_register_no: str,
                         interval: int = 20,
                         timeout: int = 900) -> bool:
    """轮询 queryAxdj，code=200 返回 True"""

def submit_attendance_replace(self,
                              checkin_info: dict,
                              attendance_id: str | None,
                              out_register_no: str,
                              certify_id: str | None = None) -> dict:
    """构造 AttendanceModel + 补卡字段，POST attendanceReplace/v6/save"""
```

注意：

- 所有请求都要走当前账号的 `proxies`；
- 认证头用 `_get_authenticated_headers()`；
- 补卡请求的签名用 `create_sign(device, type, planId, userId, address)`；
- 补卡 payload 可以直接复用 `submit_clock_in()` 里的 `data` 字典，追加补卡字段，避免字段遗漏；
- 补卡结果复用 `_check_clock_in_response()` 判断成功/风控。

### 6.3 304 处理改造点

文件：`util/ApiService.py` 的 `submit_clock_in()`。

当前逻辑：

- `msg=302` → 点选验证码；
- `msg=304` → `_handle_verification()` → `_apply_face_fallback()` → 失败返回 `verification_required=True`；
- `msg=303` → 直接返回验证状态。

改造建议：

1. 在 304 分支记录完整响应：

```python
logger.warning("304响应: code=%s msg=%s data=%s",
               responses.get("code"), responses.get("msg"), responses.get("data"))
```

2. 从 `responses.get("data")` 中提取 `attendanceId`：

```python
def _extract_attendance_id(data):
    if isinstance(data, dict):
        return data.get("attendanceId") or data.get("attendance_id")
    return None
```

3. 保留现有“点选验证码绕过 + 设备兜底”先尝试；如果仍失败，再进入支付宝刷脸流程。
4. 返回值增加：

```python
{
    "result": False,
    "verification_required": True,
    "verification_type": "304",
    "attendance_id": attendance_id,
    "raw_response": responses,
    "message": "...",
    "checkin_info": checkin_info,   # 供补卡复用
    "checkin_data": data,           # 原始请求体，补卡时复用
}
```

### 6.4 step/clockIn.py 流程改造

伪代码：

```python
result = api_client.submit_clock_in(checkin_info)

if result.get("verification_required") and result.get("verification_type") == "304":
    if face_auth_enabled():
        # 1. 生成链接
        register = api_client.create_alipay_register()
        out_register_no = register["outRegisterNo"]
        register_url = register["registerUrl"]

        # 2. 发邮件（含二维码）
        send_face_auth_request(
            phone=phone,
            checkin_type=display_type,
            register_url=register_url,
            out_register_no=out_register_no,
            timeout=timeout,
        )

        # 3. 轮询
        ok = api_client.wait_alipay_register(out_register_no, interval=20, timeout=900)

        # 4. 补卡
        if ok:
            replace_result = api_client.submit_attendance_replace(
                checkin_info=result["checkin_info"],
                attendance_id=result.get("attendance_id"),
                out_register_no=out_register_no,
                certify_id=result.get("certify_id"),
            )
            if replace_result.get("result"):
                send_clockin_notification(... success=True ...)
                return success
        # 5. 失败：发告警/失败邮件
```

注意：

- 刷脸等待会阻塞当前账号；由于账号间隔至少 30 分钟，建议单账号最多等 10-15 分钟。
- 如果多个账号同时 304，串行等待可能超出窗口；可以设置较短的超时，或把补卡放到下一轮。
- 如果 `createAxdjk` 失败，保留现有告警邮件，不要影响其他账号。
- 如果 `attendance_id` 为空，先尝试补卡接口；失败后再回退普通 `v6/save` 重试一次，并记录完整响应。

### 6.5 邮件与二维码

文件：`util/EmailService.py`。

建议新增：

```python
def send_face_auth_request(phone, checkin_type, register_url,
                           out_register_no, timeout_seconds=900) -> bool:
    """发送支付宝刷脸预授权链接/二维码"""
```

实现建议：

- 复用现有 HTML 邮件样式；
- 正文说明：
  - 账号、打卡类型、时间；
  - “请用该账号绑定的支付宝扫码完成刷脸预授权”；
  - 超时时间；
  - `outRegisterNo` 便于排查；
- 二维码：
  - 用 `qrcode` 生成 PNG；
  - 作为附件发送，或改为 `MIMEMultipart("related")` + `MIMEImage` 内嵌 `<img src="cid:...">`；
  - 当前 `_send_mail()` 使用 `MIMEMultipart("alternative")`，需要扩展为支持附件/内嵌图片。
- 收件人：
  - 管理员 `smtp.admin`（默认 `2195299055@qq.com`）；
  - 以及当前账号 `smtp.to`；
  - 注意不要发给无关人员。

### 6.6 配置与开关

建议在每账号配置顶层增加：

```json
"alipayFaceAuth": {
  "enabled": true,
  "pollIntervalSeconds": 20,
  "timeoutSeconds": 900
}
```

读取方式：

```python
enabled = ConfigManager.get("alipayFaceAuth", "enabled", default=False)
```

默认 `false`，先灰度测试账号 3/4/5，稳定后再全量。

### 6.7 日志与脱敏

- 记录 `outRegisterNo`、`attendanceId`、`queryAxdj` 的 `code/msg`；
- `registerUrl` 完整内容建议只写 DEBUG 日志或写临时文件（600 权限），普通日志可只记录前后片段；
- 邮件中发送完整链接；
- 不要把链接/二维码写入公开仓库。

---

## 7. 测试与验收

### 7.1 单元/接口测试

1. 对账号 3 调 `createAxdjk`，确认返回 `outRegisterNo` 和 `registerUrl`。
2. 对未刷脸的 `outRegisterNo` 调 `queryAxdj`，确认返回 `code=500, msg=核验失败`。
3. 完成刷脸后调 `queryAxdj`，确认返回 `code=200, msg=success`（已在账号 153****5124 上验证）。
4. 用空/无效 `outRegisterNo` 调 `queryAxdj`，确认错误分支可控。

### 7.2 304 真实链路测试

需要等下一次真实 304：

1. 日志中记录 304 的 `data.attendanceId`；
2. 自动生成链接并发送邮件；
3. 用账号本人支付宝完成刷脸；
4. 轮询 `queryAxdj` 成功；
5. 调 `attendanceReplace/v6/save`，确认返回成功；
6. 用 `attendence/clock/v2/listSynchro` 回查当天记录，确认：
   - 记录类型正确（START/END）；
   - `state` 为 `NORMAL`；
   - `isReplace` / `attendanceType` 符合预期；
   - 没有重复记录。

### 7.3 回归测试

- 无 304 的普通打卡仍走 `attendence/clock/v6/save`，成功/失败通知不变；
- 302 点选验证码仍能自动处理；
- 303 仍走现有告警流程（不要误走 304 的安心卡链路）；
- 代理、设备指纹、分散调度不受影响；
- 邮件附件/二维码不影响原有文本邮件。

### 7.4 验收标准

- 304 时能自动生成并发送可用链接/二维码；
- 用户完成刷脸后，程序能自动检测成功并完成补卡；
- 补卡后能在打卡记录中看到正确记录；
- 超时/失败时能发告警，且不影响其他账号；
- 所有账号仍能正常执行普通打卡。

---

## 8. 风险与注意事项

1. **人脸不能自动化**：这是账号本人的真实刷脸预授权，程序只负责传递链接和补卡；不要尝试伪造/绕过人脸。
2. **链接时效**：`registerUrl` 有时效，过期需重新调用 `createAxdjk`；建议邮件中说明“尽快完成”。
3. **账号绑定**：必须用该账号绑定的支付宝完成刷脸，换其他支付宝可能失败。
4. **补卡接口未实测**：`attendanceReplace/v6/save` 的 `isReplace` 值、`attendanceId` 是否必填、是否需要额外审批，需要真实 304 验证；先加日志和容错。
5. **风控不一定消失**：完成安心卡预授权可能降低 304 概率，但不保证完全不再触发；仍需保留告警和人工兜底。
6. **代理与 IP**：所有 API 请求要走当前账号代理，避免补卡请求从服务器直连 IP 发出，造成 IP 不一致。
7. **安全**：不要把 `config.json`、订阅链接、生成的 `registerUrl` 提交到 Git 或发到公开群。

---

## 9. 快速命令附录

### 9.1 生成链接（服务器，账号索引 3）

```bash
cd /opt/gongxueyun && .venv/bin/python - <<'PY'
import requests
from manager.ConfigManager import ConfigManager
from util.ApiService import ApiService, BASE_URL

ConfigManager.set_current_user(3)
svc = ApiService()
r = requests.post(
    BASE_URL + "usercenter/alipay/v1/createAxdjk",
    headers=svc._get_authenticated_headers(),
    json={},
    proxies=svc._get_proxies(),
    timeout=20,
)
print(r.text)
PY
```

### 9.2 查询刷脸状态

```bash
cd /opt/gongxueyun && .venv/bin/python - <<'PY'
import requests
from manager.ConfigManager import ConfigManager
from util.ApiService import ApiService, BASE_URL

ConfigManager.set_current_user(3)
svc = ApiService()
r = requests.post(
    BASE_URL + "usercenter/alipay/v1/queryAxdj",
    headers=svc._get_authenticated_headers(),
    json={"outRegisterNo": "<outRegisterNo>"},
    proxies=svc._get_proxies(),
    timeout=20,
)
print(r.text)
PY
```

### 9.3 查看当天打卡记录

```bash
cd /opt/gongxueyun && .venv/bin/python - <<'PY'
import datetime
from manager.ConfigManager import ConfigManager
from util.ApiService import ApiService

ConfigManager.set_current_user(3)
records = ApiService().get_checkin_info()
today = datetime.datetime.now().strftime("%Y-%m-%d")
for r in records:
    if str(r.get("createTime", "")).startswith(today):
        print(r.get("type"), r.get("createTime"), r.get("state"),
              r.get("attendanceId"), r.get("isReplace"))
PY
```

### 9.4 二维码生成

```bash
cd /opt/gongxueyun && .venv/bin/python - <<'PY'
import qrcode

url = "<registerUrl>"
qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                   box_size=12, border=4)
qr.add_data(url)
qr.make(fit=True)
img = qr.make_image(fill_color="black", back_color="white")
img.save("/opt/gongxueyun/proxy/face_qr.png")
print("saved")
PY
```

---

## 10. 交接清单（给下一个 Agent）

- [ ] 阅读 `util/ApiService.py` 的 `submit_clock_in()` / `_handle_verification()` / `_apply_face_fallback()`；
- [ ] 阅读 `step/clockIn.py` 的结果处理和邮件通知；
- [ ] 阅读 `util/EmailService.py` 的 `_send_mail()` / `send_verification_alert()`；
- [ ] 在 304 分支增加完整响应日志，抓取真实 `attendanceId`；
- [ ] 实现 `createAxdjk` / `queryAxdj` / `attendanceReplace` 三个方法；
- [ ] 实现二维码邮件通知；
- [ ] 增加 `alipayFaceAuth` 配置开关；
- [ ] 用账号 3（153****5124）或账号 5（184****0715）做真实 304 测试；
- [ ] 回归普通打卡、302、303、代理、分散调度；
- [ ] 更新本文档的“已验证/未验证”状态。
