# QuantPilot AI 专业研究工作台开发计划

2026-12-12 第一轮取证。基线为仓库 `a2c9ea2`。源代码链接固定到审阅提交。商业产品页面只证明公开描述与当时的报价。社区帖子是待复现的个人经历。下列产品选择、成本和门槛都是设计建议，尚无付费或留存实测结论。

## 用户为何明天再来

优先服务有固定观察池、每周复盘策略的个人研究者。早上打开昨日保存的列表，找到收盘后发生的变化，点进图表核对证据，再用同一规则回测、开启模拟并核对昨天的提醒。次日直接回答“哪条判断改变了、成本后还成立吗、模拟和预期为什么不同”。行情延迟、没有变化、证据不足和服务异常必须区分。

价值假设是减少反复输入与盯盘时间，同时让每个研究判断能复查。基础版本保留来源、延迟、费用、风险与完整计算口径。待验证的收费对象是更多持续监测任务、更长历史和批量复盘。先确认数据许可、每活跃用户的数据与计算成本、提醒到达率。禁止按预测收益收费或用样本内高收益宣传。报价不能证明用户愿意付费。

## 九项取舍与独立验收

| 参考及证据等级 | 本项目现状与决策 | 独立验收及维护成本 |
|---|---|---|
| [LEAN 调用顺序](https://github.com/QuantConnect/Lean/blob/ae2f7e1d9e381c3b77f0506757271d1f6d4bcaaf/Algorithm/QCAlgorithm.Framework.cs#L153-L243) 由信号构造目标，经风控再交给执行器，源码确认 | 必须统一。复用 universe_resolver、signals、portfolio_target_service、risk_overlay、backtest/execution_model 和 metrics。shadow_engine 的四处成交仍另算费用，导致模拟偏差 | 相同输入逐笔对账，单列分批卖出、无成交、跳空和末日强平。维护成本高，须维护各市场交易规则与历史口径版本 |
| [TradingView 行情接口](https://www.tradingview.com/charting-library-docs/latest/connecting_data/datafeed-api/) 公开历史读取及实时订阅约定。[套餐](https://www.tradingview.com/pricing/)按提醒额度区分 | 必须统一标的、交易所、时区、复权、周期与收盘时间。复用 data_gateway 与 closed_bars。暂缓更换图表库，先核对授权和现有图表 | 连续切换美股、港股、加密及周期，延迟返回的旧请求不得覆盖新图。对照源数据检查复权日、夏令时和未收盘柱。维护成本高，主要是数据许可、日历与订阅清理 |
| [TrendSpider](https://trendspider.com/) 展示扫描、策略及提醒，[报价](https://trendspider.com/pricing/)区分扫描周期及提醒数。内部实现未知 | 必须复用 dsl_compiler 编译结果。扫描、图标、回测、提醒保存规则版本和理由，避免重新手写条件 | 固定同一批闭合行情逐时比较四处命中集合。边界等值、跨周期和缺失值均要测。中等成本，需维护规则迁移及缓存失效 |
| [Koyfin 套餐](https://www.koyfin.com/pricing/) 免费档列出两年财务与一年预期，页面显示每月 39 美元档提供十年财务及预期 | 必须补证券身份、币种、行业分类版本、财报期间、发布及修订时间。复用 research/service 与 evidence_provenance。付费预期数据延后 | 从原始财报复算同业估值，公告前不得出现未来数据。负利润、跨币种、重述和缺数单独测试。高成本，先覆盖有授权的市场 |
| [Composer](https://www.composer.trade/pricing/) 免费档可构建及回测，Advanced 页面列每月 10 美元和最多五条自动策略 | 必须打通已有自然语言、结构化条件、回测、模拟、提醒。复用 ai_strategy_copilot。自动化止于模拟 | 输入含糊描述要求澄清。修改规则应使旧回测资格失效。禁用模型后已确认规则仍可运行。中等成本，控制模型调用和版本兼容 |
| [AI Hedge Fund](https://github.com/virattt/ai-hedge-fund/blob/4b9a91e472baa05fe7c6fed0804fee8370b2fdb0/hedge_fund/risk/limits.py#L127-L147) 源码独立限制持仓和暴露 | 必须隔离解释与风控。已有 research/roles 和 trading/risk_guard。推迟扩充角色，优先让每条研报结论可追溯 | 删除证据或制造来源冲突后应标注未知。模型提出超限仓位时独立拒绝。中等成本，主要是证据时效与回归样本 |
| [yg_quant 因子检验](https://github.com/YunGou-Group/yg_quant/blob/7e3553d5a311de1821f0ed725d0b5d5b076f8caf/FactorEvaluates/metrics/ic_metric.py) 提供 Pearson、排序相关和重叠持有期误差处理，[归因](https://github.com/YunGou-Group/yg_quant/blob/7e3553d5a311de1821f0ed725d0b5d5b076f8caf/StrategyEngine/attribution/brinson.py#L237) 分析行业贡献 | 必须先修复 analyzer 截止日越界。保留盲测解封记录。再检验行业中性、换手与容量约束，优化器与等权比较 | 改变截止日之后全部价格，过去结果不变。按最大持有期隔离训练与验证。超额收益逐项核对配置、选择、交互、费用和残差。高成本，需历史成分与时点数据。相关性不能证明因果 |
| [VeighNa 事件分发](https://github.com/vnpy/vnpy/blob/45710294136b82e006475ec0c245105a7655b3de/vnpy/event/engine.py#L57-L82)与[订单对象](https://github.com/vnpy/vnpy/blob/45710294136b82e006475ec0c245105a7655b3de/vnpy/trader/object.py#L112-L145) 分开 | 必须复用 trading/journal、execution_service 和 protections。先在现有数据库实现事件去重与账本核对，暂缓外部消息系统 | 重放乱序、重复成交、部分成交后撤单和进程重启。现金与仓位只变一次，终态不回退。高成本，需迁移与恢复演练。真实交易持续关闭 |
| [QuantDinger](https://github.com/OpenByteInc/QuantDinger/blob/46d7bcc0ab17ce7ccdb0867ff726dbedbd0947a5/backend_api_python/app/routes/backtest_center.py#L624-L674) 有历史、详情和回放接口。仅核对服务端 | 必须让策略工作台可恢复上次研究。复用策略中心和已有记录，先核查匿名记录与私人记录隔离 | 刷新、跨页返回、云端重试应恢复相同参数及结果。两账号互不可读。中等成本，重点是结果保留期限、授权与兼容 |

## 用户反馈转成待复现的失败用例

- [TradingView 提醒迟到](https://www.reddit.com/r/TradingView/comments/1wt8hpk/late_alerts/)和 [TrendSpider 扫描刷新质疑](https://www.reddit.com/r/Daytrading/comments/1mv240v/tendspider_mixed_reviews_worth_it/)提示要分别记录行情时间、计算时间、通知提交和送达，页面展示上次成功刷新时间。现有工作日两次快照不能承诺盘中实时提醒。
- [Koyfin 导出限制](https://www.reddit.com/r/koyfin/comments/1e5dlsv)提示按字段核对展示、存储、导出许可。[Composer 回测质疑](https://www.reddit.com/r/LETFs/comments/1y9923k/)提示用真实成交时点和成本复核。两项都没有独立复现。
- [LEAN 标的变更报告](https://github.com/QuantConnect/Lean/issues/10326)与 [QuantDinger 终态订单报告](https://github.com/OpenByteInc/QuantDinger/issues/450)用于构造入池、退池与成交舍入边界测试。不能据此声称当前版本仍有同一缺陷。

## 交付顺序与边界

1. 保持[现有云端架构](DEPLOYMENT.md)，通过 GitHub 对齐前后端运行版本。隔离本机研究与云端管理。先锁定时点与成交样本，旧结果保留原版本，不批量重写历史账本。
2. 每次研究保存标的集合及生效日期、数据版本、规则摘要、执行假设和费用版本。信号只能读取当时可用信息。下一根可成交开盘执行。停牌、限价、整手、部分成交和费用统一由成交模块处理。按成交更新现金与仓位，再计算绩效。风控拒绝、未成交和无信号分别留痕。
3. 同一规则串起图表、扫描、验证、模拟和通知。提醒以用户、规则版本、标的、周期、收盘时间去重。关闭浏览器仍应运行。先验证已有定时频率，覆盖不了的周期明确禁用。发送失败保留原因和重试记录。
4. 研报每条数字绑定原始来源、时点和换算方式。盲测、归因、模拟对账完成前不新增综合评分。只使用现有统一评分入口。先观察长回测对日常查询的影响，再决定是否拆分任务进程。

## 页面验收台账

以下为源码入口与测试任务，均待真实用户验证。每个子页独立留存入口、身份、数据时间、完成与否、点击数、耗时、错误、返回路径和证据。旧链接也要验证上下文保留。不得把七页视觉基线当作全部任务覆盖。

| 入口 | 任务及必要证据 |
|---|---|
| / | 从自选变化进入个股，返回后列表和筛选保持，过期快照明确提示 |
| /screener | 保存筛选，次日复查新增与移除，核对同一时刻成分 |
| /trend | 从趋势进入图表，保留标的和周期，核对收盘状态 |
| /stock/[symbol] | 对照行情、指标、财务、同业和报告来源，切换标的后无串数据 |
| /research | 旧入口跳转至指定标的报告，保留参数 |
| /predictions | 核对预测生成时点、可复查样本与历史偏差，不与正式评级混淆 |
| /strategy | 我的策略恢复版本。创建逐测自然语言、可视化规则、脚本沙箱。验证逐测单股、组合、样本外、成本压力、多股对比。高级研究检查盲测污染和缺数 |
| /signals | 机会、简报、监控逐项追溯触发原因，重复刷新不得产生重复通知 |
| /trading | 从模拟持仓追到账本与风险，验证实际资金入口关闭及权限边界 |
| /settings | 逐项验证保存、刷新恢复、断连和密钥只写，匿名用户不可读私人信息 |
| /login 与 /admin | 分别验证登录、过期、退出、拒绝越权及返回原任务 |
| /privacy | 核对本地与云端数据存放、删除说明是否匹配实际操作 |
| /terms | 核对数据许可、模拟限制与实际入口一致 |

建议先用同任务、同数据的现有版本建立基线。按用户去重，记录自主完成数和尝试数，报告中位耗时、最慢一成耗时、误操作及退出点。首轮可用性测试每类至少五人，单独列示原始分母。关键数据对账和权限用例要求全通过。复访按首次保存研究后的第 7 天和第 28 天重新打开且完成复查统计。另做透明价格访谈和自愿付费试点，分开报告表达兴趣、真实付费和续用。不得采集密钥、持仓明细或私有策略原文。

## 证据缺口

尚未完成九款产品逐项交互实测、付费账户体验、开源项目逐一运行、全量子页枚举与真实用户研究。已读代码不等于运行成功。每次复测补充版本、入口、步骤、预期、实际、脱敏截图或日志、成本和是否保留。未获授权不购买订阅、不连接实盘、不对外发送提醒。
