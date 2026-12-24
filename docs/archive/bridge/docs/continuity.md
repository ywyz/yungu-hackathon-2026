# 如何接续 kindergarten-manager-next

[项目首页](../README.md) · [定题依据](selection.md)

## 有哪些现成的工作可以沿用

老师在 [kindergarten-manager-next](https://github.com/ywyz/kindergarten-manager-next) 中已经做过游戏观察、记录倾听内容和安排活动。现场新作品需要解决一个具体的衔接问题，避免老师为新工具重新填写同一份资料。

| 已有工作 | 现场可以沿用的内容 | 留在原系统的事情 |
| --- | --- | --- |
| [游戏观察](https://github.com/ywyz/kindergarten-manager-next/blob/main/docs/specs/desktop-game-observation.md#L13-L28) | 一次活动的环境、教师核对过的过程片段、按顺序排列的照片、已有支持策略 | 完整观察表、五领域分析、批量导出 |
| [一对一倾听](https://github.com/ywyz/kindergarten-manager-next/blob/main/docs/specs/desktop-one-to-one-listening.md#L13-L20) | 一件作品对应的日期、图像和已核实的儿童表达 | 全学期档案、评价表、按班级汇总 |
| [日计划](https://github.com/ywyz/kindergarten-manager-next/blob/main/docs/modules/daily-plans.md#L89-L94) | 晨间谈话沿用“话题、问题设计”，室内区域游戏沿用已有栏目 | 全日安排、正式教案、反思、版本与打印 |
| [周计划](https://github.com/ywyz/kindergarten-manager-next/blob/main/docs/specs/desktop-weekly-plan.md#L20-L25) | 保留教师先确认日计划、再组织一周内容的习惯 | 周计划汇总、版式与导出 |

## 一条记录怎样回来

设想一次建构区游戏。下例为虚构材料。

1. **已经观察到的事**。小车开到纸板桥中间时，桥面向下弯。教师记下孩子说的“再加一块”，保留当时的照片。
2. **还不知道的事**。孩子想把积木放在哪儿，为什么想这样放？如果教师没有记到，留空，下一次先问孩子。
3. **明天的晨间谈话**。话题是“小车怎么过桥”。先出示第一张照片，请孩子指出纸板哪里弯了，再问“你说想加一块，能摆给我们看看吗？”等孩子先作选择，再做试验或展示对照图。
4. **下一次观察**。孩子实际把积木放在哪里？他如何判断自己的办法有没有用？活动发生后再记下结果，保留与原来设想不同的做法。

把例子换成橘子也一样。教师留下的是孩子关注的位置和当时的猜想，下一次打开时让孩子用新的照片检验它。

## 接续的边界

**现场**只使用按已有栏目编写的虚构示例或有权展示且已去除身份信息的物体照片。先用教师选取的短片段验证工作流程，输出可以复制回原栏目的文字。现场制作的新内容和沿用的已有设计分开说明，无需安装原软件。

**数据来源**必须分清。旧项目允许在部分场景拟写话语并提示教师复核，见[倾听记录说明](https://github.com/ywyz/kindergarten-manager-next/blob/main/docs/specs/desktop-one-to-one-listening.md#L3)。只有教师确认的原话才用引号呈现。教师概述、AI 建议和未经确认的推测要分别标识。来源不清或只有一张照片时，可提出问题，不能据此还原孩子说过什么。

**活动以后**再评估是否把验证有效的环节接回原项目。理想路径是从一条已保存记录发起，预览拟带入的内容，教师确认后只填入所选草稿。要检查原记录能否追溯、已有文字会不会被覆盖、取消后内容能否保持不变。这里描述的是后续集成设想，尚未连接原项目或读写任何业务数据。
