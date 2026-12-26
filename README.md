# harness2-codex

A Codex skill for comparing fixes against a working baseline and keeping verified lessons inside one project. The skill is written in Chinese. Its optional Python helper runs locally with the standard library.

**同一个问题改了几轮，怎么知道这次真的更好？** 这个技能让 Codex 保留原版，用相同输入验证改动，查清哪些做法有效，再决定是否值得在当前项目复用。

## 安装

在 Codex 中发送下面这句请求。

```text
请用 $skill-installer 安装 https://github.com/elaina5201314qaq-max/harness2-codex/tree/main/skills/harness2-codex
```

也可以将 [skills/harness2-codex](skills/harness2-codex) 整个目录复制到 Codex 用户技能目录下，保留目录名。下一轮输入 `$harness2-codex` 即可显式使用。仅在使用项目经验工具时需要 Python 3.10 或更高版本。

## 什么时候用

- 同一故障反复出现，或修好一处却破坏了另一个已验收的功能。
- 需要比较不同方案，尤其是速度、正确性和返工成本互相牵制时。
- 项目进入下一阶段，需要找回可复用的验证方法，或停用已经过时的经验。

简单问答、常规小改和首次普通报错可以直接处理。技能允许按需触发，安装不会编辑你的全局规则。若需要固定触发条件，可在自己的 `AGENTS.md` 中加入下面一条。

> 遇到反复返工、验收退化或明确要求实测对照时，使用 `harness2-codex`。限定在当前项目内复核经验，并将原方案保留为候选。

## 一个例子

```text
$harness2-codex 比较这几个 CSV 导出方案。必须保留 200 行和表头顺序，
耗时目标低于 1 秒。只根据这次验收判断，先别写文件。
```

| 相同输入 | 耗时 | 导出行数 | 表头顺序 | 决策 |
| --- | ---: | ---: | --- | --- |
| 原版 | 1.90 s | 200 | 正确 | 保留作对照 |
| A · 缓存并跳过空值 | 0.50 s | 193 | 正确 | 丢行，拒绝 |
| B · 批量写入 | 0.95 s | 200 | 正确 | 本次达标 |
| A + B | 0.42 s | 193 | 正确 | 丢行，拒绝 |

这组示例中，B 是唯一满足全部条件的版本。单次结果还不足以判断稳定性。A 同时改了两个环节，无法直接归因。只读请求到此结束。

## 项目经验与隐私

优先使用已有项目经验文档。需要独立存储时，[经验工具](skills/harness2-codex/scripts/lessons.py) 按显式指定的项目根目录工作。查询空项目不会创建文件。首次保存会创建以下两个本地文件。

| 文件 | 用途 |
| --- | --- |
| `.harness2/lessons.jsonl` | 每次修订追加一行，保留前后差异、验证方法、适用范围与历史版本 |
| `.harness2/.gitignore` | 默认让 Git 忽略本目录的未跟踪文件 |

检索最多返回三条有效记录。更新时检查版本号，旧版本写入会被拒绝。停用后历史仍可查看。使用方法见[项目经验指南](skills/harness2-codex/references/lessons.md)。

经验以明文保存在项目内。写入前请移除凭证、私密材料和完整日志。Git 忽略规则不影响已跟踪的文件和其他同步服务。工具本身不联网，也不会判断证据是否真实。实际验证由执行任务的智能体负责。

## 验证

在仓库根目录运行以下命令，测试仅使用临时的示例项目。

```sh
python -B -X utf8 -m unittest discover -s tests
```

## 设计来源

本项目独立实现，借鉴了 Google Research 的 [Harness²](https://github.com/google-research/harness2) 和[研究论文](https://arxiv.org/abs/2610.14224) 中通过执行差异改进工作方法的思路。这里保留原始结果参与比较，允许拒绝全部改动，按需要进行局部验证。无需安装原研究框架、运行基准测试或另外配置模型服务。本项目与 Google Research 无隶属关系。
