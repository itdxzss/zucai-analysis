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
