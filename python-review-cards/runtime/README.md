# 用户代码运行环境（sidecar）

题目里的代码（**运行** / **评测**）在本目录下的虚拟环境中执行，而不是系统全局 Python。

| 路径 | 说明 |
|------|------|
| `requirements-runtime.txt` | 预装课程库清单（当前含 numpy） |
| `venv/` | 本地生成，勿提交；Windows 解释器为 `venv\Scripts\python.exe` |
| `card-user-data.json` | **用户注解便携镜像**（标记色 / 笔记 / 编辑器草稿 / 上次题库与题目）。与 exe 同目录的 `runtime\` 下；升级时必须保留，**禁止用空模板覆盖**。 |
| `notes-images/` | 笔记内嵌图片，随 `card-user-data.json` 一并保留 |

**权威存储（重启 / 重装 exe 也不会丢）**：

- Windows：`%LOCALAPPDATA%\PythonReviewCards\card-user-data.json`

应用启动时合并 AppData 权威文件与 `runtime` 便携镜像（同 key 取更长内容）；保存时先写 AppData，再写 `runtime`。保存前会与磁盘上已有内容做并集，避免贫瘠快照把丰富数据冲掉。

桌面两个文件夹：`PythonReviewCards-md`（prefs 推荐）与 `PythonReviewCards` 的 `runtime` 为 junction，共享同一份便携镜像。分发请用 `scripts\ship_to_desktop.bat`（只更新 exe/`_internal`，绝不覆盖用户 JSON）。

## 一次配置

在项目根目录执行：

```bat
scripts\setup_runtime.bat
```

或：

```bat
python main.py --setup-runtime
```

刷新依赖（改过 `requirements-runtime.txt` 后）再跑同一命令即可。

## 说明

这是**本地固定环境**，不是远程 OJ 沙箱：仍在本机跑代码，只是库集合由应用锁定，避免「系统里碰巧装了啥」的差异。
