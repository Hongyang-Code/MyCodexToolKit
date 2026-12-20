# 发表渠道和 CCF 目录

先核对 [CCF 官方目录](https://www.ccf.org.cn/Academic_Evaluation/By_category/) 的版本、勘误、领域及适用论文类型。等级只作导航，同行评审状态和单篇质量另行判断。预印本标“不适用”，不能按拟投渠道评级。短文、研讨会和伴随活动不能自动沿用主会等级。用户要求历史等级时核实当年目录。

报告同时注明正式名称、可核实的简称、等级、目录版次和核查截止日期。可写“等级待核实”。仅在查清别名、正式名称和适用范围后才能报告“该版未收录”。数据库、出版社不等于发表渠道。

工具库不分发第三方目录全文或私人附件。没有本地目录时直接查官方来源，无法取证时如实标注。若用户已有合法来源的本地 JSON，以工具库根目录为基准执行以下命令。

```sh
python shared/references/ccf/lookup.py --catalog <本地目录JSON> <简称或全称>
python shared/references/ccf/lookup.py --catalog <本地目录JSON> --source <对应PDF>
```

第一条返回所有精确匹配。多条同名记录需核实具体学科和渠道。第二条验证结构、分组序号和 PDF 的 SHA256，无法证明副本真实或已纳入最新勘误。更新时保留旧版，记录来源、获取日期和限制。以下只演示字段，来源哈希须从真实 PDF 取得。

```json
{
  "edition": "示例版",
  "status": "unverified",
  "limitation": "仅为合成示例",
  "entries": [
    {"domain":"示例","kind":"conference","rank":"B","number":1,
     "full_name":"Example Symposium","abbreviation":"ES","page":1}
  ]
}
```

可选字段 `source_sha256` 放在顶层。每条记录的 `kind` 取 `conference` 或 `journal`，`number` 在各领域、类别、等级内从 1 连续编号。
