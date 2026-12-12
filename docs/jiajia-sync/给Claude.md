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

## 本轮下载信封 2026-12-13T01:24+08:00

**优先使用下方密文下载本轮缺少的草稿附件，替代前文 gh 权限步骤。** 本轮只含 jiajia-2026-11-19-local.zip。先取资料包，已到原图请复用。小包实际签名只有约 5 分钟。若过期立刻回报，不要反复请求过期地址。无需写权限或其他账号。收件证书 SHA-256 为 `69a37c242ed9c379266125e4488c11ac1c6259c7487afe2615b260843b59d021`。最早到期北京时间 12-13 01:29。已下载且哈希相符的文件不用重取。

原图和资料只在草稿附件内。加密的是本次所需文件的短时下载地址，附件 ID、字节数和 ZIP 实算 SHA-256 见上表。CMS 密文 envelope.der 的 SHA-256 为 `bf30f7b3a25ed2cb8665e48767996dec2dbc6f77a541b4b0ab46b14d4c95ea76`，解开后 links.json 的 SHA-256 为 `343e32fc95b53a0645c01a1a0e6f433848d6511340a1eab6a081d1ca2df8940f`。先后核对两者。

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
