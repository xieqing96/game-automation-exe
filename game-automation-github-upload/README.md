# 游戏自动化工具 PoC 骨架

图像/文字识别模拟点击方案的最小可运行框架。你只需补截图和账号配置，代码逻辑已经搭好。

## 目录结构

```
game-automation/
├── main.py              # 主入口，串联登录→切角色→日常任务
├── config.yaml          # 所有可变参数（账号、分辨率、模板路径、阈值）
├── requirements.txt     # Python 依赖
├── core/
│   ├── vision.py        # 图像模板匹配 + OCR 文字识别
│   ├── actions.py       # 鼠标键盘模拟 + 失败重试 + 防检测随机偏移
│   └── task.py          # 任务状态机基类（日志、计时、异常捕获）
├── tasks/
│   └── daily.py         # 示例任务：登录、切角色、日常任务
├── templates/           # 放你截取的模板图（见 templates/README.md）
├── logs/                # 运行日志自动写这里
├── .github/workflows/   # 云端打包 exe 的配置
└── admin-console/       # 云端账号管理后台（Web）
    └── index.html
```

## 账号管理后台（云端）

账号和设备绑定关系集中在云端 Web 后台管理，管理员用 WorkBuddy 账号登录。

- **入口**：WorkBuddy 应用卡片「账号管理台」，或发布后的 HTTPS 域名
- **功能**：游戏账号增删改查（账号/密码/3角色/状态/备注）、设备绑定管理（设备ID/设备名/绑定账号/吊销）、统计看板
- **数据**：云数据库 `game_accounts`（账号池）、`device_bindings`（设备绑定），RLS 保护，仅登录管理员可访问
- **技术**：单文件 HTML + WorkBuddy Cloud SDK（CDN），Auth 用 WorkBuddy 账号登录，Database 做 CRUD

> 注意：WorkBuddy 账号登录的回调只接受已发布的 HTTPS 域名，localhost/预览环境无法完成登录闭环，需发布后验证完整登录。

## 设备与账号绑定（自动分配 + 一机一号）

每台设备只登录自己绑定的账号，防止串号与重复登录触发风控。设备启动时的判定逻辑：

1. 采集本机硬件指纹 → 设备ID（CPU+主板+硬盘+MAC 组合哈希，单换配件仍可识别）
2. 凭设备ID联网向云端申请账号：
   - **已绑定** → 直接复用原账号（粘性绑定，换 IP/重启都不变）
   - **未绑定** → 从账号池按顺序分配一个空闲账号，写入绑定并锁定（一机一号）
   - **已吊销 / 账号池空** → 拒绝运行
3. 领取结果缓存在本机 `cloud_account_cache.json`，断网时仍可启动（仍校验设备ID）

**部署流程**：

1. 管理员在云端「账号管理台」后台录入账号池（账号/密码/3角色），保持状态为「启用」
2. 设备上直接运行程序即可——首次自动领号，无需人工干预
3. 要停用某设备：后台把该设备状态改为「吊销」，它下次领取会被永久拒绝
4. 要回收某账号：后台先把对应设备解绑/吊销，账号即回到空闲池

**安全设计**：
- 设备端只用 `publishableKey`（公开值）以匿名身份调用云端函数 `claim_device_account`，**拿不到整张账号表**，只能领取到自己设备ID对应的账号
- 分配逻辑在云端 `SECURITY DEFINER` 函数中完成，用行锁保证多设备并发不会抢到同一账号
- 设备ID 是硬件指纹，无法伪造；缓存文件拷到别的机器会因设备ID不匹配被拒
- 旧方案 `license_tool.py` 签发的本地 License 仍作为最后兜底保留（离线且无缓存时用），`SECRET_KEY` 部署前记得改

## 过场流程：自动选择大区 / 小区

启动器过场链在 `config.yaml → game.intro_steps` 配置，现在包含以下几步：

1. **启动器-点开始**：等到"开始"按钮（最长 180 秒），点击，按钮消失即通过
2. **活动公告-下一步**：等到"今日活动"，点"下一步"
3. **选择大区**：读取当前账号的 `region` 字段，OCR 扫描屏幕找到同名按钮（如"怀旧一区"），单击选中 → 点"确认选择" → 验证进入小区列表
4. **选择小区**：读取 `sub_area` 字段，匹配同名小区按钮（如"太湖仙岛"），单击 → 确认 → 验证进入登录页

选区服步骤由 `type: select_region / select_sub_area` 触发，**不依赖固定坐标**：
- 按钮文字精确相等优先，其次容忍 OCR 多识别个别字符
- 按钮文字中的空格会被忽略（游戏按钮可能显示成"下 一 步"）
- 匹配失败会按 `poll_interval` 重试，直到步骤 `timeout`

后台的账号表需把**大区名称、小区名称**与游戏里的按钮文案保持完全一致（如"怀旧一区"/"太湖仙岛"）。后台新增/导入 `region`、`sub_area` 字段后，领取到的账号字典里会带上这两个值。

> 若小区页确认后想二次校验登录页：在 `config.yaml` 的 `game.ready_text` 填登录页实际文字（如"登录"）。未配置且没有 `templates/login_button.png` 时，程序会把"选择小区"步骤的翻页校验结果作为就绪依据，不会白等超时。

## 登录模块：输入账号 / 后缀序号 / 密码

登录页是「输入后缀登录」页签，控件顺序：账号输入框 → 后缀下拉框 → 密码输入框 → 进入游戏按钮。

- **后缀字段口径已改为序号**：后台填写 `1/2/3...`，表示选择下拉框里的第几个后缀（不用再填 `@game.sohu.com` 这类文字）。Excel 表头可用「后缀序号」或「后缀」，客户端会把值解析成整数再选。
- 输入框位置由 OCR 找「输入账号 / 输入密码 / 选择账号后缀」三个标签反推，两个账号标签间距还能推算窗口缩放，换分辨率也能用；OCR 失败才用 `config.yaml → game.login` 里的兜底坐标。
- 后缀选择：先展开下拉框，OCR 找候选域名文字按纵向排序，点第 N 项；识别不到时回退键盘 `Home + Down×(N-1) + Enter`。可用 `suffix_mode: keyboard` 强制只用键盘。
- 输入方式默认逐字符（`input_mode: type`）。如果游戏输入框不接收模拟按键，改成 `paste` 走剪贴板粘贴。
- 点「进入游戏」后，可用 `after_login_text` 填下一页独有文字做二次校验；留空则固定等待 `after_login_wait` 秒。

修改后台「后缀序号」字段或 Excel 导入模板后，需要重新发布管理后台才会生效。

**登录全流程**：启动 → 选大区 → 选小区 → 输入账号/后缀序号/密码 → 点登录页「进入游戏」→ 角色选择页默认选第一个角色 → 再点「进入游戏」才算登录成功。角色卡片右侧从上到下依次对应 1/2/3 号角色；默认优先用账号角色1的名称 OCR 匹配，匹配不到则按参考坐标点第一张卡片。

当前阶段 `game.only_login: true`，跑完登录即结束，不执行角色轮换与日常任务。后续开发角色切换时把它改成 `false`。

## 落地四步走

### 第 1 步：准备 Windows 运行环境

三选一：
- **公司 Windows 测试机**（最推荐）：装好游戏客户端和 Python 3.10
- **Mac 装 Parallels/VMware 虚拟机**：适合没有实体 Windows 机器
- **Windows 云主机**：注意要带 GPU，否则游戏跑不起来

### 第 2 步：采集模板图 + 填配置

1. Windows 上以 1920x1080 打开游戏
2. 按 `templates/README.md` 截取 4 张模板图，放进 `templates/` 目录
3. 编辑 `config.yaml`：
   - `accounts` 填账号密码，每个账号配 3 个角色
   - `screen_width/height` 改成游戏实际分辨率
   - `match_threshold` 先保持 0.85，识别不准再调

### 第 3 步：本地跑通 PoC

在 Windows 机器上：
```bash
pip install -r requirements.txt
python main.py
```

看 `logs/` 下的日志和控制台输出，验证：
- 模板识别率是否 ≥ 95%
- 登录流程是否走通
- 角色切换是否正常

**紧急停止**：把鼠标移到屏幕左上角，pyautogui 会自动停止。

### 第 4 步：打包成 exe（必须在 Windows 上构建）

> PyInstaller 不支持跨平台。当前开发机是 macOS，无法直接产出 Windows exe；请用下面任一种 Windows 构建方式。

**方式 A（推荐，无需本地配环境）**：
1. 在 GitHub 新建仓库，把本项目文件上传（`.github/workflows/build.yml` 必须一起传）
2. 进入仓库 **Actions** 页面，手动触发 **Build Windows exe**
3. 构建完成后下载 artifact `game-automation-windows`，解压得到 `game-automation.exe`、`config.yaml`、`templates/`
4. 把解压后的**整个文件夹**拷到 Windows 测试机，双击 `game-automation.exe`

**方式 B（Windows 本机一键打包）**：
1. 安装 Python 3.10（安装时勾选 "Add Python to PATH"）
2. 双击项目根目录的 `build_windows.bat`
3. 生成的 `game-automation-windows.zip` 就是交付包

**运行前检查**：
- `config.yaml` 必须与 exe 在同一目录（程序已按 exe 目录解析配置、缓存和 License）
- `game.exe_path` 要指向真实的 `D:/XTLBBCZ/Launch.exe`，不要写桌面快捷方式
- 首次运行 PaddleOCR 会联网下载识别模型（约 20MB），账号领取也走云端，测试机需能联网
- 紧急停止：把鼠标移到屏幕左上角

## 调整指南

| 现象 | 怎么改 |
|---|---|
| 识别不到按钮 | 降低 `config.yaml` 的 `match_threshold`（如 0.75） |
| 误识别别的按钮 | 提高 `match_threshold`（如 0.92），或重截更独特的模板 |
| 点击后游戏没反应 | 增大 `action_delay`，给游戏更多反应时间 |
| 登录卡在验证码 | 测试服给账号开白名单绕过（找研发） |
| 想加新任务 | 继承 `core/task.py` 的 `BaseTask`，实现 `run_task()` |

## 下一步（PoC 跑通后）

1. 补 `parallel` 多开模式，压测单机能并行几个客户端
2. 加掉线检测 → 自动重登的状态机分支
3. 加任务完成度校验（识别奖励数字变化，确认真的领到了）
4. 加运行看板，实时看 N 个账号的执行进度
