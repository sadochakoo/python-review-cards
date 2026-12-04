---
id: temp-convert
type: oj
title: 华氏度转摄氏度
tags: [basics, io]
timeout: 2
---

## 题目
从标准输入读入一个华氏温度（整数或小数），转换为摄氏度并输出，保留两位小数。

公式：`C = (F - 32) × 5 / 9`

## 输入说明
一行，一个数字 `F`。

## 输出说明
一行，摄氏度，保留两位小数。

## 测试点
### 1
stdin: |
  32
stdout: |
  0.00

### 2
stdin: |
  212
stdout: |
  100.00

### 3
stdin: |
  98.6
stdout: |
  37.00

## 初始代码
```python
f = float(input())
# TODO: 计算并打印摄氏度（保留两位小数）
```

## 参考答案
```python
f = float(input())
c = (f - 32) * 5 / 9
print(f"{c:.2f}")
```
