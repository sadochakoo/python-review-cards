# Python 复习卡片

导入 Markdown 课程题目，像闪卡一样练习：左侧看题，右侧写代码并运行。支持两类题：

| 类型 | 说明 |
|------|------|
| **oj** | 编程题，按 stdin/stdout 测试点自动评测 |
| **lib** | 库 / API 练习，自由运行；可查看参考答案 |

MVP 目标平台：**Windows x64**。技术栈：Python 3.10+ + **PySide6**。

> **运行模型（重要）**  
> 题目代码在应用自带的固定环境 `runtime\venv` 中执行（OJ / lib 共用），不依赖系统里碰巧装了哪些包。  
> 这仍是**本机本地执行**，不是远程 OJ；隔离 = 固定应用环境，不是 Docker / 云端沙箱。

## 安装（Windows）

1. 安装 [Python 3.10+](https://www.python.org/downloads/)（勾选 *Add python.exe to PATH*）。
2. 打开 PowerShell 或「命令提示符」，进入本目录：

```bat
cd path\to\python-review-cards

REM 1) GUI 依赖（启动界面用）
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

REM 2) 题目运行环境（用户代码 / 评测用，含 numpy 等）
scripts\setup_runtime.bat
```

也可：`python main.py --setup-runtime`。

改过 `runtime\requirements-runtime.txt` 后，再执行一次 setup 即可刷新。

### 两个环境别搞混

| 环境 | 用途 |
|------|------|
| `.venv` | 启动 PySide6 界面（开发/运行 app） |
| `runtime\venv` 或 `runtime\venv-3.11` 等 | 执行卡片里的用户代码与 OJ 评测（按所选 Python 版本） |

## 运行

```bat
.venv\Scripts\activate
python main.py --samples
```

或指定文件 / 文件夹：

```bat
python main.py samples
python main.py samples\temp-convert.md
```

界面操作：

- **文件 → 导入 Markdown 文件 / 导入文件夹**
- 左侧列表或工具栏 **上一题 / 下一题** 切换
- **运行** / **评测**：在 sidecar 环境（`runtime\venv-X.Y`）中执行（状态栏会显示运行环境）
- **查看答案**：确认后显示参考答案
- **颜色标注**：`F1` 红 · `F2` 黄 · `F3` 蓝 · `F4` 绿 · `F5` 紫；也可右键列表/题面 → 选颜色或清除。标注按卡片 `id` 保存在 `runtime\card-user-data.json`
- **我的注解**：知识点下方可写笔记，失焦或短时防抖后自动保存（同上 JSON）
- **帮助 → 选择 Python 版本…**：检测本机已装解释器，或浏览 `python.exe`；选择会写入 `runtime\python-choice.json` 并创建对应 venv
- **帮助 → 配置 / 刷新运行环境** / **运行环境说明**：刷新依赖、查看状态与预装库

整夹导入时，优先按文件名数字前缀排序（如 `001-xxx.md`），其次 front matter `order`，否则按文件名。详见 [Markdown 模板规范](docs/markdown-template.md)。

## 预装课程库

清单文件：`runtime/requirements-runtime.txt`（保持精简）。

当前默认：

- `numpy`

扩展：编辑该文件后重新 `scripts\setup_runtime.bat`。

## Markdown 题目格式

每题一个 `.md` 文件。文件开头为 YAML front matter，正文用 `##` 分节。

完整说明见：[Markdown 模板规范](docs/markdown-template.md)，也可参考 `samples/`。

最小 **oj** 示例：

````markdown
---
id: hello-add
type: oj
title: 两数之和
tags: [basics]
---

## 题目
读入两个整数，输出它们的和。

## 输入说明
一行两个整数 `a b`。

## 输出说明
一行一个整数。

## 测试点
### 1
stdin: |
  1 2
stdout: |
  3

## 参考答案
```python
a, b = map(int, input().split())
print(a + b)
```
````

最小 **lib** 示例：无需「测试点」；用户自由运行，需要时点「查看答案」。库题应使用 `runtime` 中已预装的包。

可用节名（中英文均可）：题目 / 输入说明 / 输出说明 / 测试点 / 初始代码 / 参考答案。

front matter：`id`、`type`（`oj` \| `lib`）、`title`、`tags`、`timeout`、可选 `order`。

## 示例题目

| 文件 | 类型 | 说明 |
|------|------|------|
| `samples/temp-convert.md` | oj | 华氏 → 摄氏 |
| `samples/fibonacci.md` | oj | 第 n 个斐波那契数 |
| `samples/numpy-zeros.md` | lib | numpy 全零矩阵（用 runtime 预装 numpy） |
| `samples/_TEMPLATE.md` | — | 空白模板 |

## 打包成 Windows 桌面程序（.exe）

**必须在 Windows x64 本机打包。** 当前若在 Linux / 云端开发环境，无法产出真正的 Win64 `.exe`。

一键脚本（推荐 **onedir** 文件夹分发，方便附带 `runtime`）：

```bat
cd python-review-cards
scripts\build_windows.bat
```

完成后：

```
dist\PythonReviewCards\PythonReviewCards.exe   ← 双击运行
dist\PythonReviewCards\_internal\              ← 勿删
dist\PythonReviewCards\runtime\venv\           ← 题目运行环境（脚本会预置）
dist\PythonReviewCards\samples\
```

请把整个 `dist\PythonReviewCards\` 打成 zip 发给用户，**不要只拷贝单个 exe**。

### exe 与 runtime

| | 说明 |
|--|------|
| 位置 | `runtime\` 在 **exe 同目录** |
| 预置 | `build_windows.bat` 会在 dist 内创建 `runtime\venv` 并安装 numpy |
| 补救 | 若缺失：打开 exe → **帮助 → 选择 Python 版本** 或 **配置 / 刷新运行环境**（需系统已装对应 Python） |
| 选版本 | 菜单可选本机 3.10/3.11/… 或浏览 `python.exe`；未安装的版本会给出中文提示 |

onedir（默认）vs onefile：onedir 启动更快、易附带 runtime；onefile 单文件好看但临时目录不利于 sidecar，MVP 不用。

精简步骤文档：仓库内可对照 Project 的 `docs/build-exe.md`。

## 目录结构

```
python-review-cards/
  main.py
  requirements.txt
  requirements-build.txt    # 含 pyinstaller
  scripts/
    setup_runtime.bat       # 开发：创建/刷新 runtime\venv
    build_windows.bat       # Windows：打出 dist\...\exe
  runtime/
    requirements-runtime.txt
    venv/                   # 本地生成，勿提交
  app/
  samples/
  docs/
```

## 许可

教学 / 个人复习用途，按需修改。
