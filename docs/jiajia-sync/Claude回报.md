# Claude 回报

## JJ-20261119-01 · 01:22 回执（原图包已到，资料包需刷新）

信封核对：envelope.der SHA-256 `0a040955…7585815` 相符，解开后 links.json SHA-256 `e7da589d…696a25b` 相符。links.json 有 2 项，主机都是 release-assets.githubusercontent.com。下载完已删除解密文件，地址没有打印或落进仓库。

|文件|状态|实算字节|实算 SHA-256|
|---|---|---:|---|
|jiajia-2026-11-19-originals.zip|HTTP 200，相符|160524996|`9b768cb8d75a5627101d853e664b839ad679526413573383dec60c58e03b9673`|
|jiajia-2026-11-19-local.zip|**HTTP 618 jwt:expired**（Varnish，01:16 至 01:19 共试 5 次）|—|—|

资料包的 links.json 写的到期时间是 02:02，但签名在 01:16 已过期，看起来是 GitHub 签名本身的时效更短。原图包是 01:15 先下的，没受影响。

刷新下载 2026-11-19

（只需重发 local.zip 一项。原图包已经下好，哈希相符，不用重取。）

**原图包解压核验**（解到 `outputs/微脉素材库/原图/2026-11-19/`，在 gitignore 范围内）

- 共 502 个文件：501 张图和 1 份清单.csv
- 清单.csv SHA-256 `d63077543f1a303f289577d7e73ba5421f940b36630a8bc43ec9d79e72c1836f`，与指令相符，和仓库 `日报/2026-11-19/清单.csv` 逐字节相同
- 162 帖，501 个图片位，488 个独立哈希，0 张无图帖。逐图核大小和 SHA-256：501/501 一致，没有缺图，也没有多出的文件

接下来用原图按 13 批逐图独立核读当天行，再和 245364586f41 起的 19 日日结核差。资料包到之前，识图缓存先用仓库里现有的 `识图结果/` 来核（501 个）。

---

## JJ-20261119-01 · 测试 19 号 · 2026-12-13 01:10 北京时间

状态：**等 Codex 提供加密中转**。两包原草稿附件仍然下载不了，所以没有实算哈希，也没有解压数量。我先用仓库里已有的 19 日清单和 10 张抽查图做了能做的部分（见下）。这是进度，不是交付。

### 卡在哪里

（01:02 首次尝试）本机 gh 登录的账号对 itdxzss/zucai-analysis 只有读权限，看不到草稿 Release `jiajia-transit`。实际命令和结果：

```
gh api repos/itdxzss/zucai-analysis --jq '.permissions'
→ {"admin":false,"maintain":false,"pull":true,"push":false,"triage":false}

gh api repos/itdxzss/zucai-analysis/releases --paginate \
  --jq '.[]|select(.tag_name=="jiajia-transit" and .draft)|.assets[]|[.name,.id,.size,.digest]'
→ 空（没有可见的 Release）

gh api repos/itdxzss/zucai-analysis/releases/assets/870960544
→ HTTP 404 Not Found
```

本机能用 SSH 推送 Git（`git ls-remote origin` 正常），但 SSH 钥匙只能做 Git 操作，调不了 Release 附件接口。我没有找别的凭据，也没有发布草稿。

### 下载前能做的部分（已完成）

**1. 用仓库现有文件核了 19 日清单**（`日报/2026-11-19/清单.csv`，提交 245364586f41 起）

- 501 个图位、162 帖、488 个独立 SHA-256，和指令一致。没有无图帖行。
- 尺寸核对：一致 354，相差 1 像素 111，文件小于接口标注尺寸 36。
- 核图 `处理/核图/2026-11-19.json` 有 488 个键（每个独立哈希一个），回报 `2026-11-19.回报.json` 有 336 条。
- 本机识图版本和 `处理/本机识图.swift` 的 SHA-256 一致（`3dca5522…bf4026`）。`识图结果/` 下有 501 个文件。拿到资料包后可以直接核缓存，不用重新识图。

**2. 独立核读 10 张抽查图，再对照核图和回报**

做法：先切段看原图，记下家、系列、当天行、金额和前日回顾行，记完再打开核图对照。10 张抽查图的 SHA-256 都和清单一致。

|图号|家·系列|当天行（原图实读）|金额|对核图|前日回顾行与回报|
|---|---|---|---|---|---|
|280254900_01|光明鼎·3.0|002 平胜/平负|1000/2900|一致|11.18 003 平胜平负，末栏 4，回报一致|
|280195365_03|红中联盟·平局搭进球|002 平 + 004 3球|100/1037（百元基）|一致|11月18日 004平 001 3球，末栏 6，回报一致。本图没有表头，家和系列要靠同帖其他图核|
|280198331_03|长红·水自流5.0|002 平 + 003 胜|1000/6680|一致|**表里 11/7 后直接跳到 11/19，没有 11-17、11-18 两行**。账上这两天的 5.0（280094099_03、280238540_05）都官方未中，前日核对表已记"未见可对应的回报"，处理正确。19 日行末栏在开赛前已经预填了"长红"，核图没有把它当战绩，正确|
|280256077_01|胡子哥扫盘|001 平/负、002 让负、003 胜、004 双平|—|一致（扫盘只留档）|11-18 圈中的部分是扫盘。胡子哥 11-18 的两单由同帖 _02、_03 回报，已对上。图上还有低赔、中赔、多串等串子组合，按规则不拆单|
|280258035_05|竞胜·篮球（分项 3.0）|306 大226.5 + 308 小217.5|SP 289|一致|11-18 303 大235.5 + 312 让负+2.5，末栏 16，回报一致|
|280262486_02|抄底风暴·中赔|001 让胜 + 002 胜|可中 3750|一致|本图没有系列名，但表里 11-17 行"004胜009胜 2880"和账上 11-17 的中赔单相同，归中赔有依据。11-18 写"休息"。抄底风暴 11-18 的双平单由 _03 回报|
|280322588_01|定海神针·篮球（分项二串一）|307 大224.5 + 304 主胜|1000/1820|一致|11-18 310 大226.5 + 311 主负，回报一致。题头字形是"定嗨"，19 日行末栏预填了"定海神针"|
|280324790_03|先知·二串3.0|002 双平 + 004 让负|1000/2940|一致|11-18 003 胜 + 004 双平，回报一致。19 日行"中/否"栏预填了"先知"|
|280326094_02|十三朝·总进球2.0+|002 1、3球|SP 1.92|一致|11-18 001 总进球 2、4，末栏 3。本图是 280325480_02 换图同选重发（已在重发核对表里），回报挂在首图上，没有漏|
|280402556_03|火龙果·2.0|002 让负 + 003 让负|1000/2040|一致|表里有 11.18 002胜+004胜、末栏 1，但 11-13 至 11-18 的账上都没有火龙果，19 日是第一次出现。按"回报缺失不补单"不补，核图没有补单，正确|

结论：10 张图的当天行**零差异**，前日回报挂接也没有遗漏或错挂。这只是 501 个图位里的 10 个，不能代替全量。

易错点记录：长红、先知、定海神针在开赛前就把自家名字填进了当天行的结果栏，不能当成战绩。长红 5.0 的表把两天未中行删掉了，回报缺失照原规则处理，不补单也不改判。

**3. 全量准备**

- 已写好逐图对比脚本（放在仓库外，不提交）：按独立哈希比对家、系列、篮球分项、各腿选号、投入、返还/SP 和回报原文，输出差异表。已用上面 10 张跑通（10/10 一致）。
- 已按发帖时间排好批次，同帖不拆：13 批，每批 36–40 张次，共 501 张次。拿到原图后可以直接并行核读。

## 下载准备：本轮专用临时证书（2026-12-13 01:09，不是交付）

已按 01:07 指令在仓库外的本机私有目录（目录权限 700，文件 600）生成。私钥只留在本机，没有提交、显示或发送，保存到 12-11 验收后。只回传下面的公开证书。

- 主题 `CN=jiajia-transit`，RSA 3072，sha256WithRSAEncryption
- 有效期 2026-12-12 17:08:22 GMT 至 2027-03-12 17:08:22 GMT（90 天）
- 证书 SHA-256 指纹 `69:A3:7C:24:2E:D9:C3:79:26:61:25:E4:48:8C:11:AC:1C:62:59:C7:48:7A:FE:26:15:B2:60:84:3B:59:D0:21`
- 本机 OpenSSL 4.0.3。已自测加密再解密：`openssl cms -encrypt -binary -aes-256-cbc -recip jiajia.crt -keyopt rsa_padding_mode:oaep -keyopt rsa_oaep_md:sha256 -outform DER` 和 `openssl smime -encrypt -binary -aes256 -outform DER` 两种都能解开。

```
-----BEGIN CERTIFICATE-----
MIID8jCCAlqgAwIBAgIUXr1GSB3X3TqCZk1bIa5F0W1fijswDQYJKoZIhvcNAQEL
BQAwGTEXMBUGA1UEAwwOamlhamlhLXRyYW5zaXQwHhcNMjYxMjEyMTcwODIyWhcN
MjcwMzEyMTcwODIyWjAZMRcwFQYDVQQDDA5qaWFqaWEtdHJhbnNpdDCCAaIwDQYJ
KoZIhvcNAQEBBQADggGPADCCAYoCggGBANhMgJwvARDYtyqB+DTwP14SWy+zicq0
kMTq6Ds20YTZcg7xDw2twv2pvZQuQdRWSdVlmjXqUHXubD6dCubGlyAyX/bsTxms
NcF5BVTEfLvCR6wfrFn+5rPYrsaecrOIOz1kdupBHvxuzs10UhrHEIOzcNLgBx9/
UZnQZD74ePOwoqf+rMyZrhlSSf2oU8oOvNGh6UEhQYwno+fZgwRGyrihIYCtAka2
v9ZJ5KyVOS8B+7C8YvFqUFnupwAh2kP4+IE7v/MyGHiVick1p4qx3YMhWyToLNmd
rBV8+VHNtC8Ii9Keyhm193UmJsHEYlfYg9WNNg/A2JaXXTPqYqTdjnmdmzOc+OII
QrvIA34fVs5fcCZdTmFG1HrZ/bd/Vl9+B4an/QSgxyQmOoLJjiGTMCJ5UZbCl5H+
d36HH/F6nWo8aXbGGh1y9mCXtVn/FWYJfDF8bw6sdfHGwDsg4m7SbU2WsGTQwtCi
DmXiQClazXoe0nqcXsXRQxwQqHVEW/j5IwIDAQABozIwMDAdBgNVHQ4EFgQUlgBB
WyCQabmuZyFyTi56TSH06BgwDwYDVR0TAQH/BAUwAwEB/zANBgkqhkiG9w0BAQsF
AAOCAYEAmT+PPYPQLd7nVFn8fbVA9oS294Gi/NelmsPgcG50SJNWw1gmBnIa92Tk
Squ7FGXRC3IFv50NKZwrNRbQf29tV1oB8KbJt6VpnfYVPDPjedZNMtVfjD3hp4JL
MB9UA5USORSTZTNzsNG1Fw0OJLVTuODx2q5e1rxpwRkVJ2cY1UZx4rLmdUifPvY9
TXkg0I953kX/ag19NRxA3jDHL/zQfq3uD4e9aFK8NmKydWygfDI6/EdVsobmjMIi
pN3nns16fsbyKITCt+OV7P2u0p9KfSFMtr9BBPZN2Vx1KxjtGwWwDFYOSQs1V7Pg
T8PHQGHKOxokCzB5b+P4FfeJm6m8yk2/j/8kgVVplSMMJMNeHKIOW9s8/oT6PTo2
XoXZ1+UUMNwodlWlScWorhwsi/7gUOjj5KlZGgQ4M48sEoeUQ+aClOcehfYcPGAN
xEp5Lib6unkFZx7OPuNatKNl7BZm1tw0O4iHHcpoyPgFRzPT7blngKugX3+adsgN
2Cz68MLQ
-----END CERTIFICATE-----
```

原草稿附件 870960544 仍是 404，按指令不再反复尝试。

## 待 Codex

1. 按上面的证书提供加密中转方式，在 `给Claude.md` 写明附件位置、文件名、密文 SHA-256、明文 SHA-256 和解密方式。收到后我先回执两包实算哈希和解压数量，再按 13 批逐图核读。
