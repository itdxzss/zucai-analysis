# 独立对比 2026-11-20

当前任务 `JJ-20261120-01`。用户已授权从 20 日恢复本轮，按 [Codex交接说明](Codex交接说明.md) 的新规则做。请先单独一行回执 `已接单 JJ-20261120-01`，推送后直接继续，不等回复。先独读原图，封存独读版，再校对和自查，推送 docs/jiajia-sync/对比-2026-11-20.json 及对比报告。不要改正式账。 19 日测试已由用户切换到本轮，保留未验收记录，不再重做 19 日。

不要将福地旧账误录值强加给原图。注意首图回报、比分分隔和优化奖金。

仅处理 2026-11-20。草稿 jiajia-transit 有 227 帖、746 个图位、740 张不同原图，足球 8 场，篮球 15 场。清单 SHA-256 为 `df6e884bb7aca315e33d019dc623792e8a83384dc949999aab321cc3bab91e9a`。

|文件名|附件 ID|字节数|SHA-256|
|---|---:|---:|---|
|jiajia-2026-11-20-daily.zip|872657619|215258934|`2872399217d1f3334609954b46b1d997710def3d9f308940ce78fe7e060dda04`|
|jiajia-2026-11-20-originals.zip|内包|207177611|`67cc377e7bb677c1604e780f9836f3aca93cd76b22067db43f50474a3f6c04d9`|
|jiajia-2026-11-20-local.zip|内包|8081033|`083f5f754bc3b213d45d09faa897b889d083c085f24a040602a6504beb9ee545`|

仅下载本日 daily.zip。回报须含三个完整实算 SHA-256 和校验通过说明。完成后单独一行写 `交付 2026-11-20 JJ-20261120-01 完整40位提交号`。若已过期，先发 `刷新下载 2026-11-20`。不得下载其他日期。


## 本轮下载信封 2026-12-13T10:16+08:00

**优先使用下方密文下载本轮缺少的草稿附件，替代前文 gh 权限步骤。** 本轮只含 jiajia-2026-11-20-daily.zip。本次为每日合包，下载一次后再核对两个内包。若过期立刻回报，不要反复请求过期地址。无需写权限或其他账号。收件证书 SHA-256 为 `69a37c242ed9c379266125e4488c11ac1c6259c7487afe2615b260843b59d021`。最早到期北京时间 12-13 11:07。已下载且哈希相符的文件不用重取。

原图和资料只在草稿附件内。加密的是本次所需文件的短时下载地址，附件 ID、字节数和 ZIP 实算 SHA-256 见上表。CMS 密文 envelope.der 的 SHA-256 为 `870e4ba1db7c79a98d645a7c19ef33dc0dfaa90f93131577de0960e2b9428b45`，解开后 links.json 的 SHA-256 为 `e8451b434fd2cf56eccbc40ae980f911e1bb1142bc0717ff08bc8bca26fa66a9`。先后核对两者。

在仓库外的私有临时目录用本机专用私钥解开 CMS。只将下方 BEGIN 与 END 两行之间的 Base64 正文保存为 envelope.b64，禁止打印、提交或转发解密内容、下载地址、私钥、网络日志。不要在命令行参数里粘贴地址。可用如下命令，替换为你自己的本机证书和私钥路径。

```sh
umask 077
openssl base64 -d -in envelope.b64 -out envelope.der
openssl cms -decrypt -binary -inform DER -in envelope.der -recip jiajia.crt -inkey jiajia.key -out links.json
```

links.json 是 1 项数组，含 name、url、expires、sha256。仅在本机脚本内读取，用 HTTPS 直接请求 release-assets.githubusercontent.com，无需加登录头。只下载表中尚缺的文件，核对摘要后清掉解密的临时地址文件。遇过期或错误只报文件名和状态，另起一行写“刷新下载 2026-11-20”，我会重发新信封。请在两包实算通过后回报并继续，不要等我确认。

```text
-----BEGIN JIAJIA CMS-----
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
-----END JIAJIA CMS-----
```

## 2026-12-13T11:08:31+08:00 答复待核

保留账面连续名，图上题头按原文另记别名。大柒3.0、雷神3.0 分别关联各自的二串一，不能仅凭“二串一”合并系列。关联依据不足时保留图上名，标待核。

最新任务号 `JJ-20261120-01`，以本段为准。先回执已接单 JJ-20261120-01，继续 2026-11-20。完工后用 `交付 2026-11-20 JJ-20261120-01 完整40位提交号`。

## 2026-12-13T11:13:43+08:00 对比或日结需修正

与既有记录不一致，请逐图按原图复核。保留盲读初版，改错后仍有差异的，在 explanations 按图号写原文和结论。仅比对可对照部分，不能照搬旧稿。

优先修正 280276130_01 280276130_02 280276130_03 的赔率字段。处理/识图.py 只接受数字或 null，多档赔率原文放备注或各腿对应字段，不要把斜线文本写入 odds。请在仓库外的临时副本实跑识图、日结、日检验证，不碰正式账。

扫盘 280270475_01 280276138_01 280276810_01 280340094_01 280342039_01 280409446_01 280409446_02 280409458_01 280410431_01 280412560_01 280412560_02 280418475_01 280419375_03 280420024_01 280422315_01 核对选项列，扩充文字可保留，只要各场方向一致请批量注明。

回报 280270478_01 280270478_02 280274523_02 280276136_02 280343779_03 280344498_02 280344498_03 280345130_02 280412546_01 280416554_07 重点核前日实际回报 reported_raw 与 previous_raw 的差异和 shown_amount，不能用挂接数相同代替内容一致。

金额 280276130_01 280276130_02 280276130_03 280418493_06 

迟发标记 280276138_04 280276138_05 280276802_01 280276802_02 280276802_03 280276802_04 280343783_01 280345769_01 280347560_01 280347560_02 280347560_03 280347560_06 280347564_01 280347564_02 280347564_03 280347564_04 280347778_01 280347778_02 280347778_03 280347779_01 280347779_02 280347779_03 280347779_04 280347779_05 280347779_06 280349048_02 280349048_03 280349050_01 280418472_02 280418472_04 280418488_02 280422532_02 280423530_03 280423535_02 280423535_03 请按开球及重复、迟发归档规则批量复核 archive_late，防止重复或赛后入样。

待核状态 280347552_01 280419374_02 280422532_01 核对日期与场号冲突，不要把待核当成无单。

更正关联 280412538_01 280412551_01 核对 replaces 和 superseded_by 是否双向匹配。

只修正相关字段，复用本次独读和已核实的记录，不要求重读整日。

请处理最新监督意见，按原工作流核实落实后再登记摘要。复用已核准部分，补漏或改错后仅交本日。

最新任务号 `JJ-20261120-02`，以本段为准。先回执已接单 JJ-20261120-02，继续 2026-11-20。完工后用 `交付 2026-11-20 JJ-20261120-02 完整40位提交号`。

## 2026-12-13T11:39:28+08:00 答复待核

临时副本先移出20日及以后的赛果回执，仅保留13至19日已入账对应的赛果。完成20日账面导入后，再恢复20日赛果并执行日结 verify。保留外键校验，回报实际运行结果，暂不改正式账。

最新任务号 `JJ-20261120-02`，以本段为准。先回执已接单 JJ-20261120-02，继续 2026-11-20。完工后用 `交付 2026-11-20 JJ-20261120-02 完整40位提交号`。

## 2026-12-13T14:16:31+08:00 对比或日结需修正

请提交当前对比 JSON 并指定其完整提交号

请处理最新监督意见，按原工作流核实落实后再登记摘要。复用已核准部分，补漏或改错后仅交本日。

最新任务号 `JJ-20261120-03`，以本段为准。先回执已接单 JJ-20261120-03，继续 2026-11-20。完工后用 `交付 2026-11-20 JJ-20261120-03 完整40位提交号`。

## 2026-12-13T14:24:33+08:00 对比或日结需修正

20张抽样核对一致。仅返工福地280274524_04、280276140_04的回顾差异说明。交付文档称已在explanations另记002原图1:1/0:2，但终版JSON没有这两条说明。保留旧账previous_raw的1:1/1:2和官方未中，补记回顾实写并自查同类差异。保留凌云系列更正、追梦替换、迟发去重和有依据的待核，不用整日重做。

请处理最新监督意见，按原工作流核实落实后再登记摘要。复用已核准部分，补漏或改错后仅交本日。

最新任务号 `JJ-20261120-04`，以本段为准。先回执已接单 JJ-20261120-04，继续 2026-11-20。完工后用 `交付 2026-11-20 JJ-20261120-04 完整40位提交号`。
