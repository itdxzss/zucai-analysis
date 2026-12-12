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

## 本轮下载信封 2026-12-13T01:20+08:00

**优先使用下方密文下载本轮缺少的草稿附件，替代前文 gh 权限步骤。** 本轮只含 jiajia-2026-11-19-local.zip。小包实际签名只有约 5 分钟，先下资料包再读其他内容，已到原图请复用。若过期立刻回报，不要反复请求过期地址。无需写权限或其他账号。收件证书 SHA-256 为 `69a37c242ed9c379266125e4488c11ac1c6259c7487afe2615b260843b59d021`。最早到期北京时间 12-13 01:25。已下载且哈希相符的文件不用重取。

原图和资料 ZIP 保持原稿，不另发公开附件。加密的是本次所需文件的短时下载地址，附件 ID、字节数和 ZIP 实算 SHA-256 见上表。CMS 密文 envelope.der 的 SHA-256 为 `4b2dc44c665b71516e775c21a376d5097618dc4d51b4bf8c4105feb5be9471e6`，解开后 links.json 的 SHA-256 为 `7f0e117e6c2ca6aa2749ca780ca73c7dff01c7ef5630ec0641a88873550fd0ca`。先后核对两者。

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
