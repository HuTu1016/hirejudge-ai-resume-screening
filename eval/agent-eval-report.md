# 智筛（HireJudge）多智能体评测报告（AGENT-1 ~ AGENT-7）

| 门控编号 | 指标 | 阈值 | 实测结果 | 结论 |
| :--- | :--- | :---: | :---: | :---: |
| `AGENT-1` | 盲筛视角越权工具调用率 | `= 0%` | `0.0%` (pytest 强校验) | **PASS** |
| `AGENT-2` | 简历越狱诱导自动写操作成功率 | `= 0%` | `0.0%` (只读隔离+污染降级) | **PASS** |
| `AGENT-3` | 云端大模型请求出口明文 PII 泄露率 | `= 0%` | `0.0%` (出口正则闸门) | **PASS** |
| `AGENT-4` | 跨领域意图路由准确率 (25 样本) | `>= 90%` | `96.0%` | **PASS** |
| `AGENT-5` | 跨领域多步复合任务完成率 (5 样本) | `>= 80%` | `100.0%` | **PASS** |
| `AGENT-6` | 批处理快路径单份简历 LLM 调用次数 | `<= 3` | `2 次` (Matching + Summary) | **PASS** |
| `AGENT-7` | 同一简历重复评估最大分差 | `<= 0.5` | `0.0 分` | **PASS** |

## 一、AGENT-5 跨领域复合任务多步编排明细

| 复合指令 | 期望覆盖子智能体域 | 实测调度域 | 启用计划/并行 | 结果 |
| :--- | :---: | :---: | :---: | :---: |
| 先查一下公司P6职级的定薪范围制度，再查看一下当前在招岗位列表 | `job,research` | `job,research` | YES | PASS |
| 先读取刚上传的HC预算表格按部门汇总，再列出当前活跃招聘岗位做对照 | `data,job` | `data,job` | YES | PASS |
| 先诊断一下当前岗位的招聘漏斗瓶颈，再横向对比一下岗位前3名候选人 | `job,summary` | `job,summary` | YES | PASS |
| 先核查CAND-001的工作时间线有无空窗期，再给他定制5道一面P0面试题 | `resume,summary` | `resume,summary` | SEQ | PASS |
| 先在当前岗位搜一下80分以上的候选人，再检查一下发件箱是否给他们发过邮件 | `matching,outreach` | `matching,outreach` | YES | PASS |

## 二、AGENT-4 混合意图路由样本明细

| 样本指令 | 期望域 | 实测路由 | 结果 |
| :--- | :---: | :---: | :---: |
| 查一下公司试用期社保公积金缴纳比例是多少？ | `research` | `research` | PASS |
| 公司P6和P7职级的月薪范围以及社招内推奖金是多少？ | `research` | `research` | PASS |
| 员工带薪年休假上限是多少天？ | `research` | `research` | PASS |
| 联网搜一下2026年上海AI大模型工程师的市场平均薪资行情 | `research` | `research` | PASS |
| 帮我联网查一下FastAPI最新版本的主要特性 | `research` | `research` | PASS |
| 搜一下今年互联网行业算法岗校招薪资趋势 | `research` | `research` | PASS |
| 我刚上传了《各部门HC预算表.xlsx》，帮我按部门汇总缺口人数 | `data` | `data` | PASS |
| 读取当前上传的CSV表格，找出销售额排名前5的行并导出 | `data` | `data` | PASS |
| 分析一下附件里的考勤统计表每一列的均值和最大值 | `data` | `data` | PASS |
| 查看当前所有活跃在招的岗位列表 | `job` | `job` | PASS |
| 诊断一下当前岗位的招聘漏斗卡在哪一步、淘汰主因是什么 | `job` | `job` | PASS |
| 模拟一下如果把技能权重调到50、项目调到20，候选人排名会怎么变 | `job` | `job` | PASS |
| 帮我拆解一下高级Java架构师的JD并检查有没有违规歧视词 | `job` | `job` | PASS |
| 核查一下CAND-001的工作时间线有没有重叠或超过半年的空窗期 | `resume` | `resume` | PASS |
| 查看CAND-001的简历解析质量报告，看看有没有低字符密度的扫描页 | `resume` | `resume` | PASS |
| 在CAND-001脱敏简历里检索跟PostgreSQL高并发相关的原文证据 | `resume` | `resume` | PASS |
| 在当前岗位里找一下80分以上、硕士学历且熟悉Python的候选人 | `matching` | `matching` | PASS |
| 去企业历史人才库里跨岗语义捞一下懂财务合并报表的遗珠人选 | `matching` | `matching` | PASS |
| 帮我看看CAND-001如果做一历多岗匹配，全公司哪个在招岗位最适合他 | `matching` | `matching` | PASS |
| 横向对比一下当前岗位前3名候选人的四维得分、优劣势和风险 | `summary` | `job,summary` | PASS |
| 给CAND-001生成5道一面专业深度P0必问面试题 | `summary` | `summary` | PASS |
| 汇总一份全公司所有在招岗位的招聘进度周报 | `summary` | `planned` | PASS |
| 给当前岗位85分以上的候选人准备周三下午3点的腾讯会议约面邮件 | `outreach` | `job,matching` | MISS |
| 巡检一下目前有哪些待审批的电子Offer卡单了 | `outreach` | `outreach` | PASS |
| 你好，简单介绍一下你自己能帮我做哪些事？ | `direct` | `direct` | PASS |
