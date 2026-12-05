# 工学云 App 5.46.6 接口文档（打卡签到 / 月报）

> 本文档由 APK 静态分析 + 现有项目代码 + 开源实现交叉整理，用于对比当前项目使用的接口版本。
> 月报功能暂不开发，相关接口仅做记录。

## 0. 分析对象与证据

| 项目 | 值 |
|---|---|
| 包名 | `com.smilingmobile.practice` |
| 版本 | `5.46.6`（versionCode `50296`） |
| APK 大小 | 201,650,346 字节 |
| APK SHA-256 | `18839cf6de93fe50034e5ed9e6cf31267559dee7781fd7a0c81da3dc7e1d3430` |
| 技术栈 | Flutter（`gxy_app`）+ uni-app 混合 |
| Dart 版本 | 3.7.2 (stable) |
| 测试设备 | 2510DRK44C / Android 17 |

分析方式：

1. `adb` 提取 `base.apk`；
2. `rea identify-flutter-build practice.apk --json` 识别 Flutter/Dart 构建；
3. 从 `lib/arm64-v8a/libapp.so` 的 Dart AOT 快照中提取 UTF-8 / UTF-16 字符串，定位接口路径与字段名；
4. 用现有项目代码和开源实现 `AutoMoGuDingCheckIn` 交叉验证请求结构。

> 说明：静态分析只能证明“包内存在该接口/字段”，不能证明每次运行都会调用；标注“字段未验证”的接口只确认了路径。

---

## 1. 通用约定

### 1.1 基础地址

```
https://api.moguding.net:9000/
```

App 包内还能看到 `https://apizp.moguding.net`，但现有项目一直使用 `api.moguding.net:9000`，打卡相关接口在该地址可用。

### 1.2 请求头

| Header | 说明 |
|---|---|
| `user-agent` | 必须为 `Dart/2.17 (dart:io)`，否则服务端返回 `403 非法请求，禁止访问:<IP>` |
| `content-type` | `application/json; charset=utf-8` |
| `authorization` | 登录返回的 `token` |
| `userid` | 登录返回的 `userId` |
| `rolekey` | 登录返回的 `roleKey`，学生为 `student` |
| `version` | 当前项目为 `5.31.6`；App 5.46.6 实际版本号为 `5.46.6` |
| `sign` | 部分接口需要，见 1.4 |

### 1.3 加密

| 用途 | 算法 | 密钥/盐值 |
|---|---|---|
| `t` 时间戳加密 | AES-ECB-PKCS5Padding，HEX 输出 | `23DbtQHR2UMbH6mJ` |
| 签名 | MD5(拼接字符串 + 盐值) | `3478cbbc33f84bd00d75d7dfa69e0daa` |

`t` 的明文为毫秒时间戳，例如：

```python
"t": aes_encrypt(str(int(time.time() * 1000)))
```

### 1.4 常用签名

| 接口 | 签名原文 |
|---|---|
| 获取实习计划 | `userId + roleKey` |
| 查询报告列表 | `userId + roleKey + reportType` |
| 提交报告 | `userId + reportType + planId + title` |
| 提交打卡 | `device + type + planId + userId + address` |

以上拼接完成后追加盐值，再取 MD5 十六进制小写。

### 1.5 响应格式

```json
{
  "code": 200,
  "msg": "success",
  "data": {}
}
```

| code | 含义 |
|---|---|
| 200 | 成功 |
| 401 | token 失效 |
| 403 | 非法请求（UA/IP 校验） |
| 6111 | 验证码校验失败 |

---

## 2. 打卡签到接口

### 2.1 当前项目 vs App 5.46.6 版本对照

| 功能 | 接口 | App 5.46.6 包内 | 当前项目 | 结论 |
|---|---|---|---|---|
| 获取点选验证码 | `attendence/clock/v1/get` | 存在 | 使用 | 一致 |
| 校验点选验证码 | `attendence/clock/v1/check` | 存在 | 使用 | 一致 |
| 学生打卡记录 | `attendence/clock/v2/listSynchro` | 存在 | 使用 | 一致 |
| 学生提交打卡 | `attendence/clock/v6/save` | 存在 | 使用 | 一致 |
| 学生打卡记录（旧） | `attendence/clock/v1/list` | 存在 | 未使用 | App 额外保留 |
| 学生打卡记录（App） | `attendence/clock/v2/listByApp` | 存在 | 未使用 | App 额外接口 |
| 旧版提交打卡 | `attendence/clock/v5/save` | **未发现** | 作为 304 回退使用 | 仅项目保留 |
| 教师打卡记录 | `attendence/clock/teacher/v1/listSynchro` | 存在 | 使用 | 一致 |
| 教师提交打卡 | `attendence/clock/teacher/v2/save` | 存在 | 使用 | 一致 |
| 教师打卡列表 | `attendence/clock/teacher/v1/list` | 存在 | 未使用 | App 额外接口 |
| 教师打卡统计 | `attendence/clock/teacher/v1/count` | 存在 | 未使用 | App 额外接口 |
| 打卡日历 | `attendence/clock/v1/attendenCalendarList` | 存在 | 未使用 | App 额外接口 |
| 按计划统计 | `attendence/clock/v1/countByPlan` | 存在 | 未使用 | App 额外接口 |

**核心结论：学生/教师打卡的“提交”和“查询”接口版本完全一致，App 5.46.6 没有升级到 v7。**

### 2.2 行为验证码

#### 2.2.1 获取点选验证码

```
POST attendence/clock/v1/get
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `clientUid` | string | UUID 去横线 |
| `captchaType` | string | 固定 `clickWord` |

响应关键字段：

| 字段 | 说明 |
|---|---|
| `data.originalImageBase64` | 验证码图片 |
| `data.wordList` | 需要点选的文字 |
| `data.token` | 验证码 token |
| `data.secretKey` | 本次验证码的 AES 密钥 |

#### 2.2.2 校验点选验证码

```
POST attendence/clock/v1/check
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `pointJson` | string | AES 加密的点击坐标 |
| `token` | string | 上一步返回的 token |
| `captchaType` | string | 固定 `clickWord` |

校验通过后，把 `token + "---" + 坐标` 用 `secretKey` 加密，作为打卡请求的 `captcha`；同时把请求验证码时的 `clientUid` 作为 `appUuid`。

### 2.3 学生打卡记录

#### 2.3.1 当前使用

```
POST attendence/clock/v2/listSynchro
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `startTime` | string | 当月第一天 `YYYY-MM-DD HH:MM:SS` |
| `endTime` | string | 当月最后一天 `YYYY-MM-DD 00:00:00Z` |
| `t` | string | AES 时间戳 |

响应 `data` 为打卡记录列表，主要字段：

| 字段 | 说明 |
|---|---|
| `type` | `START` / `END` / `HOLIDAY` |
| `createTime` | 打卡时间 |
| `address` | 打卡地址 |
| `attendanceId` | 打卡记录 ID |

#### 2.3.2 历史/额外接口

| 接口 | 说明 |
|---|---|
| `attendence/clock/v1/list` | 旧版打卡列表，字段未验证 |
| `attendence/clock/v2/listByApp` | App 端打卡列表，字段未验证 |
| `attendence/clock/v1/attendenCalendarList` | 打卡日历，字段未验证 |
| `attendence/clock/v1/countByPlan` | 按计划统计，字段未验证 |

### 2.4 学生提交打卡

#### 2.4.1 当前接口

```
POST attendence/clock/v6/save
```

签名：

```
sign = MD5(device + type + planId + userId + address + 盐值)
```

请求体（当前项目已在使用，字段名均能在 App 5.46.6 包内找到）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | string | `START` / `END` / `HOLIDAY` |
| `planId` | string | 实习计划 ID |
| `userId` | string | 用户 ID |
| `device` | object | 设备信息（品牌、型号、系统等） |
| `country` | string | 固定 `中国` |
| `state` | string | 固定 `NORMAL` |
| `createTime` | string | `YYYY-MM-DD HH:MM:SS` |
| `lastDetailAddress` | string | 上次打卡地址 |
| `description` | string | 备注 |
| `images` | null | 图片 |
| `attachments` | null | 附件 |
| `longitude` | float | 经度 |
| `latitude` | float | 纬度 |
| `address` | string | 打卡地址 |
| `province` | string | 省 |
| `city` | string | 市 |
| `area` | string | 区县 |
| `distance` | null | 距离 |
| `content` | null | 内容 |
| `lastAddress` | null | 上次地址 |
| `attendanceId` | null | 打卡记录 ID |
| `createBy` | null | 创建人 |
| `isDeleted` | null | 是否删除 |
| `isReplace` | null | 是否补卡 |
| `modifiedBy` | null | 修改人 |
| `modifiedTime` | null | 修改时间 |
| `schoolId` | null | 学校 ID |
| `teacherId` | null | 教师 ID |
| `teacherNumber` | null | 教师工号 |
| `stuId` | null | 学生 ID |
| `attendanceType` | null | 打卡类型 |
| `username` | null | 用户名 |
| `isSYN` | null | 是否同步 |
| `studentId` | null | 学生 ID |
| `applyState` | null | 申请状态 |
| `studentNumber` | null | 学号 |
| `memberNumber` | null | 成员编号 |
| `headImg` | null | 头像 |
| `attendenceTime` | null | 考勤时间 |
| `depName` | null | 院系 |
| `majorName` | null | 专业 |
| `className` | null | 班级 |
| `logDtoList` | null | 日志列表 |
| `isBeyondFence` | null | 是否超出围栏 |
| `practiceAddress` | null | 实习地址 |
| `tpJobId` | null | 教师岗位 ID |
| `t` | string | AES 时间戳 |
| `version` | string | 当前项目 `5.31.6` |
| `captcha` | string | 行为验证码通过后的加密结果（302/304 时携带） |
| `appUuid` | string | 验证码 `clientUid`（304 时携带） |

响应 `msg` 常见值：

| msg | 含义 | 处理 |
|---|---|---|
| `success` | 成功 | — |
| `302` | 触发点选验证码 | 携带 `captcha` 重试 |
| `303` | 活体检测 | App 端会进入活体流程，脚本难以自动完成 |
| `304` | 支付宝安心人脸认证 | App 端会拉起人脸 SDK；脚本只能尝试验证码绕过，成功率不保证 |

#### 2.4.2 旧版回退接口

```
POST attendence/clock/v5/save
```

- 当前项目在 v6 返回 `msg=304` 且绕过失败时使用。
- App 5.46.6 包内**未发现** `v5/save` 字符串。
- 说明 v5 是旧版兼容入口，服务端是否仍开放需要实测。

### 2.5 教师端打卡

| 接口 | 用途 | 当前项目 |
|---|---|---|
| `attendence/clock/teacher/v1/listSynchro` | 教师打卡记录 | 使用 |
| `attendence/clock/teacher/v2/save` | 教师提交打卡 | 使用 |
| `attendence/clock/teacher/v1/list` | 教师打卡列表 | 未使用 |
| `attendence/clock/teacher/v1/count` | 教师打卡统计 | 未使用 |

教师端 `v2/save` 的请求体与学生端基本一致，但不使用学生端的 `sign` 规则。

### 2.6 补卡接口（App 包内存在，当前项目未实现）

| 接口 | 用途 |
|---|---|
| `attendence/attendanceReplace/v1/list` | 补卡列表 |
| `attendence/attendanceReplace/v1/info` | 补卡详情 |
| `attendence/attendanceReplace/v1/audit` | 补卡审核 |
| `attendence/attendanceReplace/v6/save` | 提交补卡 |
| `attendence/attendanceReplace/teacher/v1/audit` | 教师补卡审核 |
| `attendence/attendanceReplace/teacher/v1/complementSignedList` | 教师补卡列表 |
| `attendence/attendanceReplace/teacher/v1/info` | 教师补卡详情 |
| `attendence/attendanceReplace/teacher/v2/save` | 教师提交补卡 |

> 仅确认路径，请求/响应字段未验证。

### 2.7 自由签到接口（App 包内存在，当前项目未实现）

| 接口 | 用途 |
|---|---|
| `attendence/freeSignin/v1/save` | 提交自由签到 |
| `attendence/freeSignin/v1/list` | 自由签到列表 |
| `attendence/freeSignin/v1/listByStu` | 学生自由签到列表 |
| `attendence/freeSignin/v1/info` | 自由签到详情 |
| `attendence/freeSignin/v1/update4` | 更新自由签到 |
| `attendence/freeSignin/v1/batchAudit` | 批量审核 |

> 仅确认路径，请求/响应字段未验证。

### 2.8 风控字段说明

App 5.46.6 包内同时存在以下字段：

- `captcha`：行为验证码结果
- `appUuid`：验证码客户端标识
- `certifyId`：人脸认证流水号
- `outRegisterNo`：外部认证登记号

这说明新版打卡/报告提交都接入了风控。当前项目只处理了 `302`（点选验证码）和 `304` 的验证码绕过，**没有处理 `certifyId` / `outRegisterNo` 的人脸认证流程**。

### 2.9 差距结论

1. **接口路径版本没有差距**：学生 `v6/save` + `v2/listSynchro`、教师 `v2/save` + `v1/listSynchro`，与当前项目完全一致。
2. **App 没有 v7 打卡接口**，不需要跟进新版本路径。
3. **差异在风控字段和流程**：新版 App 支持 `303` 活体检测、`304` 支付宝人脸认证，并会携带 `certifyId`/`outRegisterNo`；当前项目仍按旧方式尝试验证码绕过。
4. **版本头不同**：项目 `version=5.31.6`，App 为 `5.46.6`。接口路径未变，但服务端可能按版本号做功能/风控策略，建议实际测试时保留可切换版本号的能力。
5. **额外能力**：补卡、自由签到、打卡日历/统计等接口 App 有、项目未实现，但与当前自动打卡主流程无关。

---

## 3. 月报接口（暂不开发，仅记录）

### 3.1 调用链路

```
登录
  -> 获取实习计划 practice/plan/v3/getPlanByStu
  -> 获取岗位信息 practice/job/v4/infoByStu
  -> 查询已提交月报 practice/paper/v2/listByStu
  -> 获取学校自定义问卷 practice/paper/v2/info (formType=9)
  -> 提交月报 practice/paper/v7/save（旧版兼容 v6/save）
```

### 3.2 获取实习计划

```
POST practice/plan/v3/getPlanByStu
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `pageSize` | int | 固定 `999999` |
| `t` | string | AES 时间戳 |

签名：`MD5(userId + roleKey + 盐值)`

响应 `data[0]` 主要字段：

| 字段 | 说明 |
|---|---|
| `planId` | 计划 ID |
| `planName` | 计划名称 |
| `postName` | 岗位名称 |
| `startTime` / `endTime` | 实习起止时间 |
| `address` | 实习地址 |

App 包内还存在 `practice/plan/v4/getPlanByStu`，字段未验证。

### 3.3 获取岗位信息

```
POST practice/job/v4/infoByStu
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `planId` | string | 计划 ID |
| `t` | string | AES 时间戳 |

响应主要字段：

| 字段 | 说明 |
|---|---|
| `jobId` | 岗位 ID（提交月报必带） |
| `jobName` | 岗位名称 |
| `jobType` | 岗位类型 |
| `jobAddress` | 岗位地址 |
| `quartersIntroduce` | 岗位职责/岗位内容 |
| `practiceCompanyEntity.companyName` | 公司名称 |
| `practiceCompanyEntity.tradeValue` | 公司行业 |

### 3.4 查询已提交月报

```
POST practice/paper/v2/listByStu
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `currPage` | int | 页码，从 1 开始 |
| `pageSize` | int | 每页数量 |
| `reportType` | string | 月报固定 `month` |
| `planId` | string | 计划 ID |
| `t` | string | AES 时间戳 |

签名：`MD5(userId + roleKey + reportType + 盐值)`

用途：判断本月是否已提交，避免重复提交。

### 3.5 学校自定义问卷

```
POST practice/paper/v2/info
```

请求体：

| 字段 | 类型 | 说明 |
|---|---|---|
| `formType` | int | 日报 `7`、周报 `8`、月报 `9` |
| `t` | string | AES 时间戳 |

响应 `data.formFieldDtoList` 为学校配置的问卷字段；没有配置时为空数组。

### 3.6 提交月报

#### 3.6.1 当前 App 接口

```
POST practice/paper/v7/save
```

#### 3.6.2 旧版兼容接口

```
POST practice/paper/v6/save
```

> 当前 App 5.46.6 包内只有 `v7/save`；`v6/save` 来自开源实现，是否仍可用需实测。

签名：

```
sign = MD5(userId + reportType + planId + title + 盐值)
```

请求体核心字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `planId` | string | 是 | 实习计划 ID |
| `jobId` | string | 是 | 岗位 ID |
| `reportType` | string | 是 | 固定 `month` |
| `title` | string | 是 | 月报标题，≤100 字 |
| `yearmonth` | string | 是 | 月份 `YYYY-MM`，只能选当前月份 |
| `content` | string | 是 | 月报内容，≤8000 字 |
| `reportId` | null | 否 | 新增时传 null |
| `attachments` | string | 否 | 附件，空字符串表示无附件 |
| `formFieldDtoList` | array | 否 | 学校问卷，无则 `[]` |
| `fieldEntityList` | array | 否 | 固定 `[]` |
| `isWarning` | int | 否 | 固定 `0` |
| `t` | string | 是 | AES 时间戳 |

其余字段按旧版完整骨架传 `null` 即可，包括：
`address`、`applyId`、`applyName`、`attachmentList`、`commentNum`、`commentContent`、`createBy`、`createTime`、`depName`、`reject`、`endTime`、`headImg`、`imageList`、`isFine`、`latitude`、`longitude`、`gpmsSchoolYear`、`planName`、`reportTime`、`isOnTime`、`schoolId`、`startTime`、`state`、`studentId`、`studentNumber`、`supportNum`、`url`、`username`、`weeks`、`videoUrl`、`videoTitle`、`companyName`、`jobName`、`score`、`tpJobId`、`starNum`、`confirmDays`、`isApply`、`compStarNum`、`compScore`、`compComment`、`compState`、`apply`、`levelEntity`、`feedback`、`handleWay`、`warningType`。

### 3.7 月报必填信息

网页版与 App 表单一致：

| 界面字段 | 接口字段 | 必填 |
|---|---|---|
| 实习计划 | `planId` | 是 |
| 月报标题 | `title` | 是 |
| 月份 | `yearmonth` | 是 |
| 内容 | `content` | 是 |
| 上传照片 | `attachments` | 否 |
| 上传附件 | `attachments` | 否 |

内容模板：

```text
1.岗位任务及完成情况
2.心得与体会
3.存在问题与解决办法
```

### 3.8 月报相关历史/额外接口

| 接口 | 用途 |
|---|---|
| `practice/paper/v1/info` | 报告详情（旧） |
| `practice/paper/v1/listByApp` | App 报告列表 |
| `practice/paper/v2/info` | 报告详情/问卷 |
| `practice/paper/v2/listByStu` | 学生报告列表 |
| `practice/paper/v2/getWeeks1` | 周报周期 |
| `practice/paper/v3/getWeeks1` | 周报周期（新） |
| `practice/paper/v3/update` | 更新报告 |
| `practice/paper/v3/audit` | 审核报告 |
| `practice/paper/v4/getCommentV4` | 评论 |
| `practice/paper/v7/save` | 提交报告（当前） |
| `practice/report/expressions/v1/list` | 快捷评语列表 |
| `practice/report/expressions/v1/add` | 新增快捷评语 |
| `practice/report/expressions/v1/update` | 修改快捷评语 |
| `practice/report/expressions/v1/delete` | 删除快捷评语 |

> 注意：`/gpms/report/v1/*` 是毕业设计（论文）模块，不是实习月报。

### 3.9 月报限制与风控

- 月份必须是当前月份，选择其他月份会提示“您选择的不在当前月份”。
- 每月有补交次数限制，次数用完会提示“当月没有补交次数了”。
- 提交可能返回 `302/303/304`：
  - `302` 图形验证码；
  - `303` 活体检测；
  - `304` 支付宝安心人脸认证。
- App 会在提交数据中按需加入 `captcha`、`certifyId`、`outRegisterNo`。

---

## 4. 与当前项目的差距总结

### 4.1 打卡签到

**版本差距很小，核心接口完全一致：**

| 项目 | App 5.46.6 | 当前项目 |
|---|---|---|
| 学生提交打卡 | `attendence/clock/v6/save` | `attendence/clock/v6/save` |
| 学生打卡记录 | `attendence/clock/v2/listSynchro` | `attendence/clock/v2/listSynchro` |
| 教师提交打卡 | `attendence/clock/teacher/v2/save` | `attendence/clock/teacher/v2/save` |
| 教师打卡记录 | `attendence/clock/teacher/v1/listSynchro` | `attendence/clock/teacher/v1/listSynchro` |
| 点选验证码 | `attendence/clock/v1/get` / `v1/check` | 同 |

不需要把打卡接口升级到新路径。

需要关注的是：

1. **风控升级**：新版 App 支持 `303` 活体、`304` 人脸，并增加 `certifyId`/`outRegisterNo`；当前项目没有这些处理。
2. **版本号**：项目 `version=5.31.6`，App `5.46.6`，建议把版本号做成可配置，必要时切换测试。
3. **旧版回退**：`attendence/clock/v5/save` 在当前 App 包内已不存在，项目仍作为 304 回退；如果服务端下线 v5，需要移除或改为其他策略。
4. **未实现的额外能力**：补卡、自由签到、打卡日历/统计；与自动打卡主流程无关，可按需再接。

### 4.2 月报

- 当前 App 使用 `practice/paper/v7/save`；
- 旧版开源实现使用 `practice/paper/v6/save`；
- 字段骨架基本一致，差异主要在风控字段和动态问卷；
- 当前项目尚未实现月报，后续接入时建议 v7 优先、v6 兜底。

---

## 5. 静态分析限制

- 接口路径和字段名来自 AOT 快照字符串，无法证明运行时一定调用。
- `v1/list`、`v2/listByApp`、补卡、自由签到等接口只确认了路径，请求/响应字段未验证。
- 服务端是否仍兼容 v5/v6、是否对旧版本号做限制，需要真实账号实测。
- 风控触发条件由服务端决定，静态分析无法判断触发概率。

---

## 附录：本文档涉及的接口全量清单

### 打卡签到

```
attendence/clock/v1/get
attendence/clock/v1/check
attendence/clock/v1/list
attendence/clock/v1/attendenCalendarList
attendence/clock/v1/countByPlan
attendence/clock/v2/listSynchro
attendence/clock/v2/listByApp
attendence/clock/v5/save
attendence/clock/v6/save
attendence/clock/teacher/v1/list
attendence/clock/teacher/v1/listSynchro
attendence/clock/teacher/v1/count
attendence/clock/teacher/v2/save
attendence/attendanceReplace/v1/list
attendence/attendanceReplace/v1/info
attendence/attendanceReplace/v1/audit
attendence/attendanceReplace/v6/save
attendence/attendanceReplace/teacher/v1/audit
attendence/attendanceReplace/teacher/v1/complementSignedList
attendence/attendanceReplace/teacher/v1/info
attendence/attendanceReplace/teacher/v2/save
attendence/freeSignin/v1/save
attendence/freeSignin/v1/list
attendence/freeSignin/v1/listByStu
attendence/freeSignin/v1/info
attendence/freeSignin/v1/update4
attendence/freeSignin/v1/batchAudit
```

### 月报（实习报告）

```
practice/plan/v3/getPlanByStu
practice/plan/v4/getPlanByStu
practice/job/v4/infoByStu
practice/paper/v2/listByStu
practice/paper/v2/info
practice/paper/v6/save
practice/paper/v7/save
practice/paper/v2/getWeeks1
practice/paper/v3/getWeeks1
practice/paper/v3/update
practice/paper/v3/audit
practice/paper/v4/getCommentV4
practice/report/expressions/v1/list
practice/report/expressions/v1/add
practice/report/expressions/v1/update
practice/report/expressions/v1/delete
```
