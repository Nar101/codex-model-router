# Codex Model Router

让你在 Codex CLI 里同时使用官方订阅模型和自定义 API 模型。

## 为什么需要这个工具

Codex CLI 的配置文件里，`model_provider` 这一行决定了所有请求发到哪。它只有一个值，所以你面临一个二选一：

- 选官方：能用 GPT-5.6 Sol/Luna/Terra，但不能用你自己买的 API 模型
- 选自定义：能用 GLM、DeepSeek、豆包等，但不能用官方模型

这个限制不是 bug，是 Codex 的架构设计。它发出请求时看的是"当前 provider 是谁"，而不是"你选的模型是谁"。

这个工具的解法是：在中间加一层。Codex 以为自己在跟一个 provider 通信，实际由这层根据你选的模型名，把请求送到正确的地方。

## 它怎么工作

```
你选了一个模型，Codex 发出请求
         |
         v
   本地路由服务（127.0.0.1:8788）
         |
         +-- 你选的是官方模型（如 GPT-5.6 Sol）
         |     路由服务把请求原样转给 ChatGPT 官方后端
         |     用的是你自己的官方登录凭证，消耗的是官方订阅额度
         |
         +-- 你选的是自定义模型（如 GLM-5.3 Flash）
               路由服务把请求转给对应的 API 服务商
               用的是你提前配好的 API key，消耗的是自定义额度
```

对你来说，体验就是在模型选择器里点哪个就用哪个，路由服务在背后自动送对了地方。

## 三个文件各自做什么

| 文件 | 一句话说明 |
|------|-----------|
| `codex-model-router.py` | 常驻后台的路由服务，根据模型名分流请求 |
| `codex-mode-toggle` | 一键切换"只用官方"和"官方+自定义都能用"两种模式 |
| `sync-router-models.py` | 官方出了新模型后，自动把它加进你的模型列表 |

## 安装

### 你需要准备什么

- macOS（因为用了 macOS 的 LaunchAgent 和 Raycast）
- Codex CLI 已安装并登录
- 至少一个自定义模型的 API key（比如火山引擎、智谱等）

> **注意**：当前版本只支持 macOS。核心路由服务是纯 Python，理论上 Windows 也能跑，但模式切换和开机自动启动用的都是 macOS 专属机制。如果你是 Windows 用户，需要自己写对应的 PowerShell 脚本和启动项。当前不提供 Windows 支持。

### 方式一：有 Raycast（推荐）

Raycast 是一个免费的 macOS 启动器。安装后你可以用一个快捷指令直接切换模式。

1. 从 [raycast.com](https://raycast.com) 下载安装 Raycast
2. 把 `toggle-codex-mode.sh` 放进 Raycast 的 Script Commands 目录（安装脚本会自动帮你放）
3. 在 Raycast 设置里启用这个脚本
4. 以后按 `Cmd+Space` 输入"切换 Codex"就能切换

### 方式二：没有 Raycast

不用装任何额外软件，直接在终端里跑：

```bash
# 切换模式（在官方和混合之间来回切）
~/.codex/bin/codex-mode-toggle toggle

# 查看当前是哪种模式
~/.codex/bin/codex-mode-toggle status
```

效果一样，只是没有 Raycast 的图形界面。

### 安装步骤

克隆仓库后跑一条命令：

```bash
git clone https://github.com/your-username/codex-model-router.git
cd codex-model-router
./install.sh
```

安装脚本会自动把所有文件放到正确位置、注册开机自启动。如果你有 Raycast，它还会帮你把切换脚本放到位。

安装后你需要配置自定义模型的 API 地址和密钥（见下方的"配置自定义模型"）。

## 使用

### 切换模式

只有两种模式：

- **official**：只用官方模型（GPT-5.6 Sol/Luna/Terra 等）
- **mixed**：官方模型和自定义模型都能用

对应的命令：

| 命令 | 作用 |
|------|------|
| `codex-mode-toggle toggle` | 自动切到另一个模式 |
| `codex-mode-toggle official` | 直接切到官方模式 |
| `codex-mode-toggle mixed` | 直接切到混合模式 |
| `codex-mode-toggle status` | 看看当前是哪个模式（不会切换） |

切换后 Codex 会自动重启一次，让新配置生效。

### 配置自定义模型

设置两个环境变量，让 router 知道你的自定义模型请求发到哪：

```bash
# API 的基础地址（不带 /responses 后缀）
export CODEX_MODEL_ROUTER_CUSTOM_BASE='https://your-api-provider.com/v1'

# API key：直接写或用命令获取
export CODEX_MODEL_ROUTER_CUSTOM_KEY='your-api-key'
# 或者如果 key 存在 Keychain 或别的地方，用命令读取：
# export CODEX_MODEL_ROUTER_CUSTOM_KEY_COMMAND='security find-generic-password -s my-key -w'
```

建议把这两行加到 `~/.zshrc` 里，然后重新打开终端生效。LaunchAgent 启动 router 时也会读取这些环境变量。

### 添加自定义模型

在 `~/.codex/codex-router-models.json` 的 `models` 数组里加一条，slug 用 `custom-` 前缀：

```json
{
  "slug": "custom-my-model",
  "display_name": "My Custom Model",
  "description": "A model from my own API provider",
  "default_reasoning_level": "medium",
  "supported_reasoning_levels": [
    {"effort": "medium", "description": "Balanced"}
  ],
  "shell_type": "shell_command",
  "visibility": "list",
  "supported_in_api": true,
  "priority": 50
}
```

然后重载 router 让它重新读取模型列表：

```bash
launchctl kickstart -k gui/$(id -u)/com.nar.codex-model-router
```

或者直接把模型信息告诉 Codex 或其他 AI 助手，让它帮你加。

## 安全性说明

- 每次切换前，脚本自动备份你的 Codex 配置文件
- 如果配置校验失败，脚本会拒绝写入并显示具体错误，不会搞坏你的配置
- 路由服务只监听本机 `127.0.0.1`，外部无法访问
- 官方模型的请求转发时不改内容、不改认证，用的就是你自己的官方订阅

## 已知限制

- 这不是 Codex 官方功能，属于社区方案。如果 Codex 以后原生支持按模型选 provider，这个工具就不需要了
- 自定义模型的列表不像官方模型那样自动更新，但你可以让 Codex 或其他 AI 助手帮你加，不需要手动改配置
- 路由服务多了一跳本地代理，理论上是额外故障点，但实际延迟几乎为零

## 备份与恢复

切换模式的脚本会把每次切换前的配置备份到 `~/.codex/backups/raycast-mode-toggle/` 目录。如果出了问题，把备份文件复制回 `~/.codex/config.toml` 就能恢复。
