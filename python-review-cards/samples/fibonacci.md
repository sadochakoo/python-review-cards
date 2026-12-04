---
id: fibonacci-nth
type: oj
title: 第 n 个斐波那契数
tags: [basics, loop]
timeout: 2
---

## 题目
输入非负整数 `n`，输出第 `n` 个斐波那契数（从 0 开始：`F(0)=0, F(1)=1, F(2)=1, …`）。

保证 `0 ≤ n ≤ 40`。

## 输入说明
一行一个整数 `n`。

## 输出说明
一行一个整数 `F(n)`。

## 测试点
### 1
stdin: |
  0
stdout: |
  0

### 2
stdin: |
  1
stdout: |
  1

### 3
stdin: |
  10
stdout: |
  55

## 参考答案
```python
n = int(input())
a, b = 0, 1
for _ in range(n):
    a, b = b, a + b
print(a)
```
