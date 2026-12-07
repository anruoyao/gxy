# 个人打卡网页

网页显示启用同步后本机定时任务的最近 50 条结果，不会补造历史记录。`304` 标记为需要支付宝人脸识别，`303` 和 `302` 分别为活体检测和图形验证码。定时程序报告成功不等于已经独立核实了平台记录。

## 配置

安装 `requirements.txt`。为网页和现有定时程序配置**相同**的随机密钥和 SQLite 路径；只有设置了这两项，定时程序才写网页状态。密钥用受限的环境文件注入，不要提交到 Git。网页进程另需配置固定的 HTTPS 地址：

```sh
ATTENDANCE_PORTAL_SECRET='<独立随机密钥，至少 32 字符>'
ATTENDANCE_PORTAL_DB='/var/lib/gongxueyun-portal/state.sqlite3'
ATTENDANCE_PORTAL_ORIGIN='https://checkin.example.com'
ATTENDANCE_PORTAL_CONFIG='/etc/gongxueyun-portal/accounts.json'
```

数据库所在目录仅供服务账号和现有定时程序访问（目录 `0700`、文件 `0600`，两项服务使用同一专用账号，或由已有的特权调度服务预先创建并设置文件所有权）。不要放在网站目录。密钥变化会使旧状态无法按手机号关联。

网页配置使用与现有账号文件相同的外层格式，但建议另建最小配置，不复制打卡密码、代理或缓存。示例：

```json
[
  {
    "config": {
      "user": {"phone": "13000000001"},
      "portal": {"login_email": "owner@example.com"},
      "smtp": {
        "enable": true,
        "host": "smtp.example.com",
        "port": 465,
        "username": "mailer@example.com",
        "password": "<专用 SMTP 凭据>"
      }
    }
  }
]
```

每个号码必须与定时程序配置一致。录入前核验收件地址属于本人，不使用共享管理员邮箱。页面只要求手机号，登录还需要打开邮箱里的限时一次性链接；不会把链接发给 `smtp.to` 或 `smtp.admin`。

在项目目录以专用服务账号运行，例如 `.venv/bin/gunicorn --bind 127.0.0.1:8000 portal_entry:app`。由现有 HTTPS 反代转发，保留公开 `Host`，关闭请求体日志，按真实客户端 IP 在反代限制登录频率（应用不信任客户端自报的转发头）。先用离线测试，再选一个已核验账号试点；不要覆盖服务器的账号文件、缓存、定时任务或未提交的本地变更。

## 支付宝入口和核验

默认只引导本人到工学云 App 内完成验证和签到。真实 `304` 的补卡闭环未在仓库证实；网页不使用逆向私有接口，不自动提交或补卡。

如果有平台授权的适配器，可配置 `ATTENDANCE_PORTAL_PROVIDER`（本地受信 Python 模块，工厂为 `create_provider()`）及账号的 `portal.provider_subject`。适配器提供：

- `start(subject, task)`：为此人、此任务签发 `(challenge, official_url, expires_epoch)`。返回有效期最多一小时的官方链接。HTTPS 主机须列在 `ATTENDANCE_PORTAL_VERIFY_HOSTS`；支付宝 App 深链也仅接受受支持的启动格式。
- `record(subject, task)`：只读校验此人、此计划、此北京时间日期与班次是否已有有效签到记录。查到返回 `True`；确定不存在返回 `False`；无法核实返回 `None`。
- `verified(subject, task)`：只读核对有效挑战是否由本人完成，并匹配同一任务；通过返回 `True`，明确未通过返回 `False`，未知返回 `None`。

`task` 包含 `id`、`day`、`kind`、`plan`，以及存在有效挑战时的 `challenge`。只有用户操作时调用适配器。即便已通过人脸，没有平台签到记录也不会标为已打卡。此仓库不包含真实的适配器；手机浏览器能否直接启动支付宝也需用实际授权链接验收。

## 本地验证

`python -m unittest discover -s tests -v`。测试使用临时数据库、假邮箱和假平台，不会发信或访问工学云。安装 Flask 后会运行网页用例。
