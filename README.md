# 榆巷社区配音教室

老师把原句、示范素材和整数拍位录入指定修订。助教定版并向两个试听台发行同一份课件和各自的练习量。学员在台端申领试听，可按原号复领。助教可调剂未用份数，关台后点收实执，老师按结课号读取实际用量和冻结素材出处。

## 运行

需要 Python 3.11，使用标准库。完整回归和整日演示分别运行以下命令。演示使用三份临时 SQLite 库，启动真实环回 HTTP 服务，以原库重开复领结课单，输出实际业务结果。

```sh
python3 -B check_project.py
python3 -B classroom.py demo
```

`classroom.py demo` 先跑普通额度整日演示，再跑三份联票演示（两台各办一次、实办后失答拒退、零实办退票）。

手工运行时，在三个终端分别启动服务。下列数据库路径相对于项目根目录，父目录须已存在。`--sample` 补入缺失的 C1 和 R1 草稿。省去该选项时从老师自行备课开始。重复启动或补样例保留已有草稿、发行单、余额和实执。

```sh
python3 -B classroom.py terminal A station-a.sqlite --port 8801
python3 -B classroom.py terminal B station-b.sqlite --port 8802
python3 -B classroom.py console console.sqlite --port 8800 --station A=http://127.0.0.1:8801 --station B=http://127.0.0.1:8802 --sample
```

## 公开 JSON HTTP

各服务绑定 `127.0.0.1`。所有请求是 `POST`，正文为 JSON 对象，键名如下。作为教学现场服务，三个进程与操作人员处在同一个受信运行环境，台间交接由控台发起。`classroom.py demo` 也可作为完整调用示例。

| 控台路径 | 请求字段 | 成功结果 |
|---|---|---|
| `/session` | `class_id`, `title` | 课次 |
| `/session/get` | `class_id` | 课次 |
| `/revision` | `class_id`, `revision`, `segments` | 已保存的草稿素材 |
| `/revision/get` | `class_id`, `revision` | 指定修订 |
| `/edition` | `class_id`, `revision`, `edition_no` | 冻结版 |
| `/edition/get` | `edition_no` | 原冻结版 |
| `/publish` | `edition_no`, `issue_no`, `total`, `allocation` | 发行件及发行回执 |
| `/issue` | `issue_no` | 原发行件 |
| `/load` | `issue_no`, `station_id` | 本台装载记录 |
| `/move` | `class_id`, `transfer_no`, `source`, `target`, `units` | `moved`、`withdrawn`、`rejected` 或 `pending` |
| `/withdraw` | `class_id`, `transfer_no`, `withdraw_no` | `withdrawn`、`conflict` 或 `pending` |
| `/move/lookup` | `class_id`, `operation_no` | 原转让或撤回结果，可查实已落库的效果 |
| `/intake` | `issue_no`, `receipt` | 点收记录，`receipt` 为台端返回的完整试听实执 |
| `/seal` | `class_id`, `issue_no`, `close_no` | 控台读取两台结束记录，返回结课件或 `pending` 与待核原因 |
| `/close` | `close_no` | 原结课件 |
| `/pass/open` | `issue_no`, `pass_no`, `sponsor`, `segments` | 开妥返回 `status: open` 及 `ticket`，或 `status: pending` |
| `/pass/refund` | `pass_no`, `refund_no` | `status` 为 `refunded`、`rejected` 或 `pending` |
| `/pass/status` | `pass_no` | 已核票状态与已核实执 |

| 台端路径 | 请求字段 | 成功结果 |
|---|---|---|
| `/load` | `station_id`, `issue` | 从指定发行件装载，或复领原装载记录 |
| `/loaded` | `station_id`, `class_id` | 本台所持的发行件 |
| `/balance` | `station_id`, `class_id` | 当时的本台可用份数 `available` |
| `/listen` | `station_id`, `class_id`, `segment_id`, `request_no` | 原实执含 `seq`、`origin` 与发行身份 |
| `/receipt` | `station_id`, `class_id`, `request_no` | 原实执 |
| `/receipts` | `station_id`, `class_id` | 按实际受理序排列的 `receipts` |
| `/end` | `station_id`, `class_id`, `issue_no` | 结束记录含 `used` 和 `index`，从此停止新的试听 |
| `/end/get` | `station_id`, `class_id` | 原结束记录 |
| `/pass/listen` | `station_id`, `ticket`, `request_no` | 该台实办的首执，附 `pass_no` |

草稿片段对象含 `segment_id`、`start`、`end`、`line`、`material`。拍位为整数半开区间，`start < end`，允许相邻区间共用端点。定版按起拍、止拍和片段号升序，保留当时的内容和素材标识。更改课件使用新草稿修订，历史版按原号读取。`allocation` 是台号到份数的映射，必须明确给出两个台，包括零份台。每课一份固定发行单，每份发行单用一个结课号续办。样例 `samples/classroom.json` 中的 R1 按 P2、P1 提交，E1 返回 P1、P2。发行 5 份给 A 后，A 先用 1 份，再调剂 2 份给 B，两台各再受理 1 次。结课时 A 已用 2、B 已用 1、各余 1。

每张首次受理的实执扣一份。拒绝、按原号查询、同参复领均扣零份。调剂待查可按原号续办，来源台仍可使用未涉份数。已正式转出的份数只能由接收台使用。撤回成立后来源台恢复份数，迟到交接也不能再增额。收课时停止发起新调剂，两台关台后仍能复领原执，已发起的调剂仍能续办。缺实执、缺结束记录或调剂待查时，结课返回 `pending`，补齐后沿原号续办。零使用台仍提交 `used: 0`、`index: []`。逐台余量按初始分配加有向净调剂减实际受理计算。

格式或份数非法返回 HTTP 400，未知对象返回 404，身份冲突、余额不足或关台后首次试听返回 409，装载目标暂不可达返回 503。错误正文含 `error`。已登记调剂的业务终局或待查以响应的 `status` 表示。结课查不到固定件时返回 404，包含仍待核的结课号。服务记录音轨标识和拍位，试听流程不传输音频字节。
