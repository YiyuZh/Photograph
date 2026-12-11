# 内置知识库

这里的每个 Markdown 文件是一条内置知识，服务启动时同步进数据库；删掉文件，对应条目也会删除。页面里新建的条目存在数据库里，不在这个目录。

文件开头用 front matter 写元数据：

```markdown
---
title: 标题
category: 调色        # 调色 / 剪辑 / 镜头 / AI 生成 / 通用
tags: [节奏, 开头]
applies_to: [reference, improve]   # 适用的任务类型，省略表示都适用
priority: 10          # 越大越优先放进 Prompt
---
正文
```
