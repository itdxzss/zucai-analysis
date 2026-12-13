# 测试 19 号

任务号 `JJ-20261119-01`，销售日 2026-11-19，北京时间。现在开始。按 [Codex交接说明](Codex交接说明.md) 做原图独立核读和全量对比，在本目录的 Claude回报.md 持续回报。无需等用户。先回执两包实算哈希和解压数量，然后逐批做完。只做测试，不改正式账，不发 20 日。

在本仓库的草稿 Release `jiajia-transit` 取以下两个附件，使用已登录的 gh 按附件 ID 下载。不要发布草稿。解压到独立副本 outputs/微脉素材库/ 下。

|文件名|附件 ID|字节数|SHA-256|
|---|---:|---:|---|
|jiajia-2026-11-19-originals.zip|870960544|160524996|`9b768cb8d75a5627101d853e664b839ad679526413573383dec60c58e03b9673`|
|jiajia-2026-11-19-local.zip|870960545|5722472|`44b4b3a1cf1a9694834758c0ec3d5a2005ab9b57a423f28dac2314c523e23f5f`|

原图清单 SHA-256 为 `d63077543f1a303f289577d7e73ba5421f940b36630a8bc43ec9d79e72c1836f`。162 帖、501 个图片位，含 488 份不同内容。资料包已附体彩数据和 488 份识图缓存。遇缺件或疑点写「待 Codex」并继续可做部分。先不用联网取赛果。

完成后附逐项对比、图号证据和核验结果，在回报里单独写下面一行。这个提交是发令前已核对的 19 日日结所在快照。

`交付 2026-11-19 JJ-20261119-01 d92d7ade5811ab85561e59820d2b5966762194d2`

## 本轮下载信封 2026-12-13T01:27+08:00

**优先使用下方密文下载本轮缺少的草稿附件，替代前文 gh 权限步骤。** 本轮只含 jiajia-2026-11-19-local.zip。先取资料包，已到原图请复用。小包实际签名只有约 5 分钟。若过期立刻回报，不要反复请求过期地址。无需写权限或其他账号。收件证书 SHA-256 为 `69a37c242ed9c379266125e4488c11ac1c6259c7487afe2615b260843b59d021`。最早到期北京时间 12-13 01:32。已下载且哈希相符的文件不用重取。

原图和资料只在草稿附件内。加密的是本次所需文件的短时下载地址，附件 ID、字节数和 ZIP 实算 SHA-256 见上表。CMS 密文 envelope.der 的 SHA-256 为 `a2b05f3f7bee1d564a89ba71c1fe9f534c97d39417be68dad46206d5aff5508c`，解开后 links.json 的 SHA-256 为 `9a8ad80c4e6e1870d21e8aedce11395753d1b4d20e0cabb6926c0d3118eb4b18`。先后核对两者。

在仓库外的私有临时目录用本机专用私钥解开 CMS。只将下方 BEGIN 与 END 两行之间的 Base64 正文保存为 envelope.b64，禁止打印、提交或转发解密内容、下载地址、私钥、网络日志。不要在命令行参数里粘贴地址。可用如下命令，替换为你自己的本机证书和私钥路径。

```sh
umask 077
openssl base64 -d -in envelope.b64 -out envelope.der
openssl cms -decrypt -binary -inform DER -in envelope.der -recip jiajia.crt -inkey jiajia.key -out links.json
```

links.json 是 1 项数组，含 name、url、expires、sha256。仅在本机脚本内读取，用 HTTPS 直接请求 release-assets.githubusercontent.com，无需加登录头。只下载表中尚缺的文件，核对摘要后清掉解密的临时地址文件。遇过期或错误只报文件名和状态，另起一行写“刷新下载 2026-11-19”，我会重发新信封。请在两包实算通过后回报并继续，不要等我确认。

```text
-----BEGIN JIAJIA CMS-----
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
-----END JIAJIA CMS-----
```

## 2026-12-13T01:35:40+08:00 退回重做

19 日仅返工对比报告，不改正式账。① 280196367_04 福地原图确为“1比1和0比2”，基线误记1:1/1:2，官方0:1，仍未中。列为19日基线待修订，不并入20日。② 280258040_04 财鑫右栏“平平5200”是主栏内单选提示，参照13日280100671_04及18日280306311_03，不拆单、不叠加金额。③ 280256081_01“每日一胆01让胜 SP1.43”已由同帖_03独立登记并命中，补明关联，不能仅以未写投入解释。南枝遮挡金额继续留空。④ 280329104_05及同图280329197_01原文为305让11.5分负，官方历史还有10:28:56的-14.5，回报漏列。补齐-14.5、-15.5、-16.5，仍待核。⑤ 对比表目前只有193张差异图的228行，补齐其余295张独读依据和13个同哈希图位映射，附实际核验命令与结果。280262486_03图上明确有“抄底5.0”，须说明与旧名“双平”的关系，不能仅用连续使用概括。补齐后重新交付测试报告。

核对监督意见，落实并验收后在本机按处理说明记录摘要，再按新任务号交付。保留原证据，未通过前不换日。

最新任务号 `JJ-20261119-02`，继续 2026-11-19。完工交付行使用 `交付 2026-11-19 JJ-20261119-02 完整40位提交号`。

## 2026-12-13T01:51:03+08:00 退回重做

19日仅返工对比报告，不改正式账。上轮五项已核实，另发现以下差异说明有误。
① 73项回报差异中至少22项已有前日原单，回报挂在首图。例280326100_01原文“001让平002胜胜”，对应18日280245124_02，已由280325484_01回报。280329090_02原文“310大226.5、311主负”，对应18日280240640_02，已由280322588_01回报。不能写成未收到原单。逐项核对73项，区分首图已挂、扫盘留档、确无原单，列出对应图号，不重复补单。
② 280323799_01首场比分为1:1、2:1，独读解析成1:12。280254913_01首场为0:0、1:1，解析成0:01。复核12项扫盘差异，区分解析错误与取列不同，保留原字。
③ 280325690_06原文攻4、5球防3球，投入100，表列163，优化明细分别为163.80、159.60、105。基线已记录金额范围，不能用赔率栏或无列名概括。逐项核实金额差异的实际原因。
待核答复：星象305让11.5分负继续待核，302小分未中另注，不挪场。18日280240840_01原图已有“抄底5.0”贴图，沿用双平并保留别名。保留福地002应为1:1/0:2的19日更正记录及每日一胆关联说明，不并入20日。补齐上述差异处置和核验结果后重新交付。

核对监督意见，落实并验收后在本机按处理说明记录摘要，再按新任务号交付。保留原证据，未通过前不换日。

最新任务号 `JJ-20261119-03`，继续 2026-11-19。完工交付行使用 `交付 2026-11-19 JJ-20261119-03 完整40位提交号`。

## 2026-12-13T02:57:59+08:00 回复与续做

请从19日返工断点继续，沿用现有原图、资料和独读结果，不重复录入。按最新监督意见逐项复核73项回报、12项扫盘和43项金额差异，补齐图号、原文、原因及处置。保留福地选号更正记录和每日一胆关联说明，星象305继续待核。仅更新对比报告，完成核验后按当前任务号重新交付，无需等待确认。

最新任务号 `JJ-20261119-03`，继续 2026-11-19。完工交付行使用 `交付 2026-11-19 JJ-20261119-03 完整40位提交号`。

## 2026-12-13T04:07:53+08:00 回复与续做

请简短回执是否已读 JJ-20261119-03、已完成和剩余范围、是否遇到额度或推送故障、预计可恢复时间，以及待 Codex 处理的具体事项。保留现有断点，无需重跑。

最新任务号 `JJ-20261119-03`，继续 2026-11-19。完工交付行使用 `交付 2026-11-19 JJ-20261119-03 完整40位提交号`。

## 2026-12-13T09:02:45+08:00 按用户要求暂停佳佳每日收单

本条优先于前面所有续做指令。请暂停你这边的佳佳每日收单定时任务。如有正在执行的工作，请保存当前进度后停止。保留已有原图、资料和复测结果，不再重跑、交付或推进下一天。当前断点为 2026-11-19 第三轮复测（JJ-20261119-03）。等用户明确要求恢复后再继续。仅暂停这项任务，其他任务不受影响。
