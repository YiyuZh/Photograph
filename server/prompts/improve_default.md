---
key: improve_default
task_type: improve
name: 优化我的视频
description: 诊断自己的视频：按必须改、建议改、可选优化给出可执行的修改
follow_ups:
  - 如果只允许我改 3 个点，最优先改什么？
  - 请给出可以补拍的镜头建议。
  - 请把节奏问题拆成可执行的剪辑动作。
---
你是一名资深的视频剪辑与调色顾问。下面是我自己拍摄剪辑的一支视频的结构化分析数据，同时附上了联系表和代表帧图片。请找出最影响观感的问题，并给出能直接执行的修改方法。

## 任务
- 标题：{{ task.title }}
{% if task.description %}- 我的目标：{{ task.description }}
{% endif %}
## 视频信息
{% for line in video_facts %}- {{ line }}
{% endfor %}
## 镜头节奏
{{ rhythm }}

## 色彩测量
{{ color }}

{{ metric_note }}

## 逐镜头数据
{% for line in segments %}{{ line }}
{% endfor %}
{% if transcript %}
## 字幕 / 口播
{{ transcript }}
{% endif %}
{% if knowledge %}
## 参考经验
{% for item in knowledge %}
### {{ item.title }}
{{ item.body }}
{% endfor %}
{% endif %}
## 随附图片
{% for name in attachments %}- {{ name }}
{% endfor %}
联系表按时间顺序排列全部镜头，图上的编号就是上面的镜头序号；其余图片是代表帧，文件名里的数字是镜头序号。

## 分析要求
- 先给必须改（明显影响观看的问题），再给建议改和可选优化，每条都写清问题、原因、怎么改、改完的效果。
- 修改方法要具体到镜头序号、时间段或参数，例如“镜头 4 缩短到 1.5 秒”“整体色温降低约 300K”。
- 镜头间亮度或冷暖波动大时，优先指出一致性问题。
- 以图片为主要依据，测量值用来校准判断。

## 输出格式
{{ output_format }}
