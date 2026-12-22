# 16｜QuantPilot AI 2.1 退市证券与历史成分可行性

**建议维持 Tier 0 每月 $0 的预算，先积累可追溯的历史成分和退出事件。** 扩展清单选的是今天已知的标的。即使每家企业都拿到了当年的财报，也无法由此还原当时可以买到的全部证券。当前[数据健康摘要](../../backend/data_gateway/health.py)保留 `survivorship_coverage_ratio: null`、`survivorship_warning: true` 和 `EXPLORATORY_SURVIVORSHIP_BIASED`。分母未知，不能把下载成功率当覆盖率，研究结论仍限探索用途。

## Tier 0 能补到哪里

- [SEC EDGAR 历史申报与财报](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)可按发行人编号 CIK 追溯已注销注册发行人在注销前公开的申报。应从历史申报索引发现发行人，保留旧名称、申报编号和披露时刻，结合 [Form 25、25-NSE](https://www.sec.gov/rules-regulations/exchange-delistings) 核查摘牌事件。仅用今日代码映射会漏掉消失的公司。一个发行人可能有多个证券类别，申报日期、摘牌生效日、最后交易日和清算日须分别核实。
- 手工或存档 CSV 可补历史成分、换股条款、现金对价和交易所公告。保留原始来源、版本、校验值与当时可见时间，仅限个人本地研究。只有今天整理出的名单或缺少生效时间的记录不能反推历史成分。
- Yahoo Finance 可补部分价格。退市旧代码可能没有历史行情，也可能已被复用。末次报价不能代表清算收入。缺失的最后成交价、退市收益或换股价值保留空值，单列受影响样本，不能删掉亏损标的、填零或把停牌价延续到期末。

## Tier 1 仅预留接口

| 候选来源 | 可补证据 | 接入前需核实 |
| --- | --- | --- |
| [Sharadar / Nasdaq Data Link](https://data.nasdaq.com/databases/SEP/documentation) | 在市和退市股票日线、代码变化、公司行动 | 复权口径、退市对价、修订版本及历史成分授权 |
| [Norgate Data](https://norgatedata.com/data-content-tables.php) | 部分订阅含退市证券和历史指数成分 | 场外仍交易的证券分类与交易所摘牌定义不同，需核对本机集成和套餐范围 |
| [Polygon / Massive](https://massive.com/docs/rest/stocks/tickers/all-tickers) | 可按日期查询证券，并由交易状态及最后交易日定位退出 | 历史深度、分页完整性和退出收益需另验，不能仅凭停用标记结算 |
| [CRSP](https://indexes.morningstar.com/research-data-products/crsp-us-stock-databases) | 活跃与非活跃证券长期序列、公司行动、证券级永久标识 PERMNO | 许可、数据格式版本、退市回报与总回报是否已合并，防止重复计算 |

本期不订阅、不申请密钥、不启用付费调用。候选接口按证券永久标识返回代码有效区间、成分进出、原始行情、退出事件及对价，分别记录 `effective_at`、`available_at_utc`、来源和版本。美国数据的覆盖结论不外推至港股、A 股或加密资产。

## 分阶段验收

1. **从今天留存原始证据。** 按市场和日期冻结成分与来源。回放只读 `available_at_utc <= cutoff` 的版本，再按生效区间确定成员。后续更正不能改写较早截面。行情只经 `LocalMarketStore.commit_bars(...)` 入库。
2. **用免费档案独立复核。** 按调仓日对照权威历史名单，将可核实身份、成员资格、价格和适用退出结算的证券日期数除以应有证券日期数。另报退市子集缺口。用同代码复用、破产、现金并购、换股及转场外交易样本检查时序与损益。没有独立分母就继续报 `null`。
3. **按范围解除限制。** [现行研究规则](07_multi_strategy_and_factor_research.md)要求未知或低于 95% 时保留偏差警示。跨过门槛仍需核查退市样本是否系统性缺失，未解决的终值不能宣称无偏。只有来源、版本、范围和独立复算都通过的区间才可声明已核验。免费资料不足时保留警示，将缺口作为未来授权采购的验收清单。
