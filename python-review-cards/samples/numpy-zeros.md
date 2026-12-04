---
id: numpy-zeros
type: lib
title: 用 numpy 创建全零矩阵
tags: [numpy, array]
---

## 题目
练习使用 `numpy` 创建一个形状为 `(2, 3)` 的全零数组（dtype 默认即可），并打印该数组。

`numpy` 已预装在应用的 **runtime\\venv** 中（首次请运行 `scripts\\setup_runtime.bat`）。
右侧「运行」会使用该固定环境，**无需**向系统 Python 执行 `pip install numpy`。

不会自动评测；遇到困难可点击「查看答案」。

## 参考答案
```python
import numpy as np

arr = np.zeros((2, 3))
print(arr)
```
