# Markdown 题目模板规范

本文说明「Python 复习卡片」应用可导入的 `.md` 格式，便于人工或 AI 批量出题。

## 文件约定

- 一题一个 `.md` 文件；可整夹导入。
- UTF-8 编码。
- 文件必须以 YAML front matter 开头（首行 `---`）。

## Front matter

```yaml
---
id: unique-slug          # 必填，题目唯一标识
type: oj                 # 必填：oj | lib
title: 显示标题           # 推荐
tags: [basics, io]       # 可选，列表或逗号分隔字符串
timeout: 2               # 可选，单测超时秒数，默认 2
order: 10                # 可选，整夹导入时的排序（见下方「卡片顺序」）
---
```

| type | 含义 |
|------|------|
| `oj` | 编程题，需「测试点」；界面提供「评测」 |
| `lib` | 库/API 练习，无强制测试点；可「查看答案」 |

用户代码在 `runtime/venv` 固定环境中运行（OJ / lib 相同）。lib 题请使用该环境已预装的包（`runtime/requirements-runtime.txt`，默认含 numpy），不要假设系统全局已 `pip install`。

## 卡片顺序（整夹导入）

导入文件夹时按下列优先级排序（PPT 课件建议用数字前缀）：

1. **文件名数字前缀**（最高优先）：如 `001-intro.md`、`12_foo.md` → 按前缀数值排序  
2. front matter 的 **`order`**（整数）  
3. 否则按文件名（再按 `id`）稳定排序  

单文件导入不受影响。

## 正文分节

用二级标题 `##` 分节。推荐节名（中英文等价）：

| 推荐中文 | 英文别名 | 说明 |
|----------|----------|------|
| 题目 | prompt / problem | 题干（可含示例） |
| 输入说明 | input | oj：输入格式 |
| 输出说明 | output | oj：输出格式 |
| 测试点 | tests | oj：见下 |
| 初始代码 | starter / template | 打开题目时填入编辑器 |
| 参考答案 | answer / solution | 「查看答案」展示的代码 |

未识别的 `##` 节名会被忽略（不影响导入）。

## 测试点（仅 oj）

在「测试点」节下，每个用例一个 `###` 标题（数字编号）：

```markdown
## 测试点
### 1
stdin: |
  32
stdout: |
  0.00

### 2 边界
stdin: |
  0
stdout: |
  -17.78
```

规则：

- `stdin` / `stdout` 支持 YAML 字面量风格：键后写 `|`，下一行起为内容（常见缩进 2 空格）。
- 评测时会去掉每行行尾空白，并忽略末尾多余空行后再比较。
- 程序通过**标准输入**读题，向**标准输出**写答案（`print`）。

## 参考答案 / 初始代码

优先使用 fenced code block：

````markdown
## 参考答案
```python
print("hello")
```
````

若无代码块，则整节文本视为代码。

## 完整 oj 模板（可复制给 AI）

````markdown
---
id: your-id
type: oj
title: 题目标题
tags: [topic]
timeout: 2
---

## 题目
（题干）

## 输入说明
（输入格式）

## 输出说明
（输出格式）

## 测试点
### 1
stdin: |
  （输入）
stdout: |
  （期望输出）

## 初始代码
```python
# TODO
```

## 参考答案
```python
# 完整解法
```
````

## 完整 lib 模板

````markdown
---
id: your-lib-id
type: lib
title: 库用法标题
tags: [numpy]
---

## 题目
说明要练习的 API，以及成功时大致应看到的输出。
可注明依赖：`pip install xxx`。

## 初始代码
```python
# import ...
```

## 参考答案
```python
# 参考写法
```
````

## AI 出题提示词示例

> 按下列 Markdown 模板出 5 道 Python 基础 oj 题，每题含至少 3 个测试点与参考答案；id 用英文短横线；tags 标明知识点。模板：……（粘贴上方 oj 模板）
