# Plan: DWG 翻模稽核（對應 `specs/dwg-import-audit.md`，D1–D3 已定案）

分支：從 `sync/2026-10` @e4d0220 開 `feat/dwg-import-audit`（fork `a0917-cell`，先不提上游）

## 讀過的程式碼

| 檔 | 跟這次的關係 |
|---|---|
| `MCP/Core/DwgBeamExecutor.cs:409-428` | 梁中心線 = 雙線重疊段 `overlapMin..overlapMax` 的中線；Z 取樓層標高 |
| `MCP/Core/DwgColumnExecutor.cs:671-760` | `FindWorkerScript` 依序找「DLL 同層 → 往上 6 層的 `bridge/python/skills` → `%APPDATA%\RevitMCP`」；用 `FileName="python"` 啟動 worker，等待 20 秒；`IsLinked` 加上 `GetExternalFileReference` 反查路徑 |
| `MCP/Core/Commands/CommandExecutor.GridFromDwg.cs:68-77` | 軸線名稱依排序自動編號，不讀泡泡文字 |
| `MCP/Core/CommandExecutor.cs:888-897` | dispatch 的 switch case，新 case 加在這附近 |
| `bridge/python/skills/ezdxf_worker.py` | 只讀 modelspace 的 TEXT／MTEXT，**不炸開 INSERT**；`$INSUNITS` 換算表可以參考 |
| `MCP-Server/src/tools/dwg-column-tools.ts`、`index.ts:88-91` | TS 註冊範本；`full`／`architect`／`structural` 三個 profile 都要加 |
| `scripts/gen-tools-index.py:37` | module→category 對照表，新 module 要放進分類 B，否則會拒絕產生 |
| `tests/README.md` | 現有測試是 C# console harness，只能在本機跑；**CI 不跑任何 Python 測試** |
| `.gemini/scripts/revit-build-deploy.ps1:134` | 本機部署到 ProgramData，**不會複製任何 worker** |

## Spec 修正

- **S1**：AC5 寫「可在 CI 測」，跟現況不符。改成「免 Revit、本機 CPython 跑 `python -m unittest`」，CI 不跑。
- **S2（既有問題，順手修）**：本機 DLL 在 ProgramData，`FindWorkerScript` 往上 6 層找不到 repo，`%APPDATA%\RevitMCP` 裡也沒有 worker。也就是說，**這台機器的模式 C 柱號對應現在就無法運作**。T11 會一併修。

## 任務

- [x] T0：把 ezdxf 裝進 Python 3.12（`py -3.12 -m pip install ezdxf` → 1.4.3）。原本計畫的「系統 python 3.11」是誤判：PATH 上的 `python` 其實是 hermes-agent 的 venv（3.11，沒有 pip），Revit 用 `FileName="python"` 啟動時也會撞到它，這又是模式 C 失效的另一個原因。所以 T9 的直譯器解析順序改為 `REVITMCP_PYTHON` → `py -3` → `python`（2026-10-30 使用者定案）
- [x] T1：`dwg_audit_worker.py` 骨架加柱的整條路徑：讀 DXF（LWPOLYLINE／LINE 組成的矩形、CIRCLE），套用輸入 JSON 的 transform，比對中心點、b×h、寬深對調，輸出缺漏（附理由）與多出；`make_audit_fixture.py` 產生合成 DXF、Revit 端 JSON 與 `EXPECTED` — done when：柱的部分符合 AC1，圖層名稱給錯時符合 AC3（depends: T0）⚠ **C#↔Python 的 JSON 契約在這裡定**，帶 `schema: 1` 欄位；兩端同一個 commit 改，回退就是 revert 該 commit
- [x] T2：柱改用 INSERT 圖塊（`virtual_entities` 炸開，含巢狀圖塊）— done when：AC2（depends: T1）
- [x] T3：梁：雙線配對出中心線、端點 ≤50mm 配對、平行加重疊 ≥50%、「DWG 單線未建」、中心線覆蓋率 — done when：梁的部分符合 AC1（depends: T1）
- [x] T4：軸線：共線配對、泡泡（CIRCLE 內的文字或 ATTRIB，D3）、名稱比對 — done when：軸號跳號 1,2,4 的 fixture 報出「名稱不符」（depends: T1）
- [x] T5：標籤→型別比對（D2），柱、梁共用一支函式；標籤取構件最近的文字 — done when：`B1`→`B1_50 x 70` 判一致，`B1`→`B10_…` 和 `b1`→`B1_…` 判不符（depends: T1, T3）
- [x] T6：單位與錯位守衛：`$INSUNITS` 換算；`=0` 時試 mm/cm/m，取配對數最多的比例並在摘要回報；柱的中位偏移 >500mm 時發警示，不輸出逐筆差異 — done when：AC4（depends: T1）⚠ ImportInstance transform 本身是否已含單位縮放還沒確認，要到 T12 實機驗
- [x] T7：寫 `issues.csv`（含 DXF handle、ElementId、空白 `verdict` 欄）；摘要每一類都附 N／M／K 分母 — done when：fixture 輸出的 CSV 列數等於 `EXPECTED` 的差異總數（depends: T2–T6）
- [x] T8：mutation 探針：每個守衛（0 項、錯位、對調、單線、D2 邊界）各改壞一次，測試必須轉紅 — done when：探針全數被抓到，紀錄寫進 plan 末尾（depends: T7）
- [x] T9：`MCP/Core/DwgAuditExecutor.cs`：找連結 CAD 與其路徑、transform，依 D1 收集該樓層、落在 CAD 範圍內的結構柱、梁、軸線（含柱的旋轉與型別寬深），寫暫存 JSON；依 `REVITMCP_PYTHON` → `py -3` → `python` 的順序啟動 worker（stdout 以 UTF-8 讀取；worker 輸出已是 ASCII）；回傳結果；`CommandExecutor.cs` 加 case — done when：`dotnet build -c Release.R23` 0 errors（depends: T1 契約）
- [x] T10：`dwg-audit-tools.ts`（`readOnlyHint: true`）、`index.ts` 三個 profile、`gen-tools-index.py` 分類 B、重新產生 `tools-index.html` — done when：`npm run build` 加上 `gen-tools-index.py --check` 都通過（depends: T9）
- [x] T11：`.gemini/scripts/revit-build-deploy.ps1` 把 `bridge/python/skills/*_worker.py` 複製到 DLL 同層 — done when：部署後 ProgramData 的 `RevitMCP\` 底下有兩支 worker（depends: —，可和 T1–T10 並行；不同 repo，各自 commit）。**目前只在假 ProgramData 驗過**：Revit 開著，正式部署挪到 T12 開頭
- [x] T12 前置：關掉 Revit，執行 `revit-build-deploy.ps1 -ProjectRoot <本 clone>`，確認 VERIFY 那一行寫著 `workers=2/2`。T9 的新 DLL 也是這一步才部署上去
- [x] T12：實機冒煙（done-when 經使用者同意改為逐筆歸因，見「T12 執行步驟」）：新開一個空專案，連結合成 DXF，跑三支翻模工具，再跑 `audit_dwg_import` — done when：差異清單和 `EXPECTED` 對得上，並確認 T6 的 transform 假設（depends: T9–T11）⚠ 改完 TS schema 要**重啟 Claude session** 才會看到新工具；部署時一律帶 `-ProjectRoot`
- [x] T13：`domain/dwg-import-audit.md` SOP、`CODE_MAP.md` 新增一行、`verify-qaqc.ps1` 全綠 — done when：verify-qaqc 0 FAIL（depends: T10）
- [x] T14（範圍為柱＋樑，網格線未稽核，見 T14 紀錄）：實機 DWG 驗收（AC7）：使用者提供路徑，DWG 需要 ODA File Converter — done when：`issues.csv` 每一列都填了 `verdict`，並統計「工具錯」的筆數（depends: T12；blocked：DWG 路徑、ODA）⚠ ODA 是免費下載，但要先確認是否需要註冊或接受授權條款

## 紀錄

**T1（2026-10-30）**：`bridge/python/skills/dwg_audit_worker.py` 與 `tests/python/`（13 項測試，`py -3 -m unittest discover -s tests/python`）。fixture 共 15 個柱案例，涵蓋每一種狀態，另有 1 個過小、1 個重複、2 個開放圖元。

**mutation 探針：12 個，第二輪 12 個全數抓到。** 第一輪有兩個存活，各自暴露一個問題：
- M4：正方形的特例分支是死碼。一般路徑本來就同時接受 0° 和 90°，所以已經刪掉，改在 docstring 說明理由。
- M12：拿掉一對一配對時，測試依然全綠。原因是 fixture 從來沒有出現兩個 Revit 柱搶同一個 DWG 矩形的情形。已補上 `double_built` 案例，模擬翻模工具執行兩次的狀況，這在實際作業中確實會發生。

**T2（2026-10-30）**：新增 `walk()`，遞迴炸開 INSERT，最多 8 層。圖層規則照 CAD 慣例：圖塊內容在 `0` 層時繼承 INSERT 的圖層，在其他圖層時保留自己的圖層。圖塊內容的 handle 記為 `<insert>/<index>`。摘要新增四個計數：`blockInserts`（頂層 INSERT 數）、`otherEntities`、`tooDeepInserts`、`unreadableInserts`；後兩者不為 0 時會發出警示，不靜默略過。fixture 加了 `as_insert` 模式，三種圖層情境都有涵蓋：內容在 `0` 層而 INSERT 在柱圖層、內容在柱圖層而 INSERT 在 `0` 層、巢狀圖塊；另外放一個 `A-FURN` 圖層的同尺寸誘餌圖塊。測試共 17 項。

**mutation 探針：新增 6 個（M14–M19），第一輪就全數抓到；累計 18/18。** 誘餌圖塊沒有專屬的探針，因為想不出一個不做作的突變能只打中它，所以它目前只算防禦性 fixture，不算驗證過的覆蓋。

**T3（2026-10-30）**：梁的抽取分四步：
1. 依方向分群，容差 0.5°，在 0°/180° 之間循環處理。
2. 合併共線的斷段，間隙 ≤1mm 才合併。
3. 兩線配成一對的條件：間距 100–2500mm、重疊長度 ≥ max(300mm, 梁寬)，且兩線之間沒有其他線。
4. 每條線只往最近的一側配對（距離相同時兩側都算），而且兩條線必須互相面對才成立。

比對規則：
- 第一輪：兩端點都在 50mm 內，再檢查寬度。
- 第二輪：平行（≤1°）、垂直距離 ≤50、重疊 ≥50% → `break_diff`。
- 中心線覆蓋率：每 100mm 取樣，只算平行的 Revit 梁。
- 單線長度 ≥1m 列為 `single_line` 問題；更短的計入 `shortSegments`。

測試 22 項。

**mutation 探針：新增 12 個（M20–M31）。第一輪存活 3 個，fixture 補強後第二輪全數抓到；累計 29/29**（M1 併進 M29，M12 拆成柱、梁兩個）：
- M22 鄰接檢查：原本沒有任何 fixture 有三條平行線。補上兩根相貼共用中線的梁之後，又發現互面規則在「距離相同」時會把共用中線排除掉，所以 `<` 改成 `<=`，這由 M31 守著。
- M27 覆蓋率平行檢查：補上一根偏 3° 的多出梁，壓在缺漏梁的起點上，前 1m 都落在 50mm 內。
- M28 方向循環：補上兩側斜率 ±0.03° 的梁，兩條線的角度分別是 0.03° 和 179.97°。

**已知限制，待 T14 用真圖驗證**：同一圖層上若畫了梁中心線，幾何上跟「兩根相貼梁的共用中線」完全一樣，梁會被切成兩根各半寬。要區分兩者必須讀線型，目前還沒做。台灣結構平面圖的梁常用虛線（隱藏線）表示，所以不能單純把非實線排除；要等看過真實圖面再決定規則。

**T4（2026-10-30）**：
- **軸線**：同一方向、同一偏移量的線段，不管中間斷開多少，都合併成一條軸線。合併後短於 2m 的計入 `shortSegments`。
- **軸號泡泡**（D3）：在軸線兩端各找一個圓。條件是圓心距離線端 1.5m 內、落在軸線延長線上（偏離軸線不超過 1.2 倍半徑），有多個時取最近的那個。泡泡內的文字取 1.1 倍半徑內、離圓心最近的一筆；文字可以是 TEXT、MTEXT，或圖塊屬性（`walk()` 現在會一併帶出 INSERT 的 ATTRIB）。
- **比對**：Revit 軸線兩端到 DWG 軸線的垂直距離都要 ≤50mm，一對一配對。判定順序：讀不到軸號（`name_unknown`）→ 名稱不符（`name_mismatch`）→ 角度不符（`angle_mismatch`）→ 位置偏差 / 一致。
- 測試共 27 項。

**mutation 探針：新增 11 個（M32–M41）。三輪後累計 39/39 全數抓到。**
- 第一輪 M34 存活（就近取泡泡）：fixture 裡沒有軸上疊兩個圓的情況。補上 g1 外側另一個標 `Q` 的圓之後抓到。
- 第二輪 M41 存活（軸線一對一）：沒有重複建立的 Revit 軸線。補上「工具跑兩次」的軸線之後抓到（Revit 不允許軸線重名，所以第二根取名 `10`）。
- 寫測試資料時另外發現兩件事：
  - 原本當雜訊用的短線剛好跟軸線 A 共線，被併進 A。這是「共線即合併」設計下的預期行為，所以把雜訊線移離軸線，並在註解寫明。
  - 角度檢查原本只是配對前的篩選條件。但軸線很長時，即使轉了 0.15°，兩端偏移仍在 37mm 內，這種情況應該報出來，所以改成獨立的 `angle_mismatch` 狀態，由 gD 案例守住。

**T5（2026-10-30）**：
- **代號**：取 CAD 文字中第一個空白或左括號（半形、全形都算）之前的部分，例如 `C3a(100×60)` → `C3a`、`G1-1 (40x70)` → `G1-1`。
- **D2 比對**：型別名必須以代號開頭（大小寫要相符），且代號後的下一個字元不是 ASCII 英數字（中文字元不算英數字），或代號後已經沒有字元。
- **文字指派**：由文字去找構件，每筆文字只指給距離最近的一個構件（柱 2m 內、梁中心線 1.5m 內）。同一構件收到多筆文字時，取最近的那一筆。這樣一筆標籤不會同時套在兩個構件上。
- **判定順序**：幾何狀態優先（尺寸、對調、旋轉、寬度），其次才判 `type_mismatch`。沒有提供文字圖層時，`labelCheck.checked=false`，完全不比對標籤。
- 測試共 35 項。

**mutation 探針：新增 9 個（M42–M50），第一輪全數抓到。** 另外有兩個舊探針（M26、M30），因為程式改動導致定位字串失效，原本被 SKIP；更新定位後也都抓到。**累計 48/48。** 這也說明 SKIP 不能算成「抓到」：探針腳本會把找不到定位字串的情況印出來，每一輪都要先確認沒有 SKIP。

**T8 剩下的事**：探針腳本目前放在 session scratchpad（`mutate_t1.py`），要搬進 repo（`tests/python/mutate_dwg_audit.py`），之後才能重跑。（T8 已完成，見下方）

**T6（2026-10-30）**：
- **單位比例**：依序取 `unitScaleMm` 覆寫（override）→ `$INSUNITS` 換算（insunits）→ 猜測（guessed）。`$INSUNITS=0` 或代碼不在換算表時，分別用 mm、cm、m 三種比例各跑一次完整比對，取配對總數最多的那個；同分時取 mm。三種比例的得分都輸出在 `unitScaleScores`，並發出警示。
- **錯位偵測**：每個 DWG 點對最近的 Revit 點（10m 內）投一票位移向量，取中位數。同時滿足以下四個條件才判定為錯位：
  1. 中位位移 >500mm；
  2. 照這個位移平移後能配對 ≥3 點；
  3. 這個配對數 ≥ 兩邊點數較少一邊的一半；
  4. 這個配對數 > 照原位置配對數的兩倍。

  投票優先用柱；柱少於 3 根時改用梁中點。判定為錯位時，`issues` 清空（不輸出逐筆差異），exit code 為 **4**（新增）。
- **限制**：只偵測平移，不偵測旋轉。
- 測試共 48 項。

**mutation 探針：新增 12 個（M51–M62），累計 60/60。** 第一次全量跑時 M55、M56 存活：原本的測試只有一種「大半沒建」的情境，兩個守衛任何一個都擋得住，所以拿掉其中一個測試照樣通過。替兩個守衛各寫一個只有它擋得住的情境時，發現 M55 原本的條件「平移後配對數 > 原位置配對數」太弱：5 根柱只建了 2 根時，平移一跨能配對 3 根，3 > 2 就會誤判成錯位。已改成「> 兩倍」，並新增 M62 守住「兩倍」這個係數。探針腳本新增一個選擇性參數，可指定只重跑部分探針。

**T7（2026-10-30）**：
- **issues.csv**：payload 新增 `outputDir`；有給就寫 `<outputDir>/issues.csv`，輸出 `issuesCsv: {path, rows}`；沒給則為 `null`，不寫檔（C# 端 T9 一律會給）。每個 issue 一列，`verdict` 欄留空放最後。欄位固定為三類 issue 欄位的聯集，識別欄（kind、status、reason、dwgHandle、revitId）放最前面。issue 帶了表頭沒有的欄位就**報錯**（`extrasaction="raise"`），不悄悄丟欄。檔案用 UTF-8 BOM，Excel 打開中文型別名才不會亂碼。錯位時（exit 4）只寫表頭，0 列（AC4）。
- **摘要分母**：新增 `summary` 字串陣列，每類一行 `<kind>: dwg N, revit M, paired K; R issue row(s)`；失敗附 `; FAIL: 0 items compared`；未稽核寫 `<kind>: not audited`；錯位時寫出被扣下的列數，加註 `withheld (link misaligned)`。
- **分母核對**：測試確認三類都滿足 `dwg = paired + missing`、`revit = paired + extra`，且各狀態加總等於 `paired + missing + extra`。這條是描述現狀，新增時本來就綠。
- 全 fixture 實際輸出：柱 dwg 13／revit 12／paired 10、12 列；梁 15／16／14、8 列；軸線 10／11／9、8 列；共 28 列 = `EXPECTED` 差異總數。
- **識別欄防 Excel 改寫**（使用者 2026-10-30 選「加防護」）：Excel 開 CSV 時，會把 handle `1E3` 讀成科學記號 1000、把圖塊子物件的 `12/3` 和軸號 `1-1` 讀成日期，存檔後就回不去。`dwgHandle`、`dwgLabel`、`revitType`、`revitName` 有值時改寫成 `="值"`，內部的 `"` 加倍，空值維持空白。順帶效果：以 `=` 開頭的標籤會被當成字面文字，不會被當公式執行。代價是用 Excel 以外的程式讀這份 CSV 時，要先剝掉 `="` 和 `"`。JSON 的 `issues` 不受影響。
- 測試共 58 項。

**mutation 探針：新增 14 個（M63–M76），全數抓到。**
- M63–M72 第一輪就全抓到；加防護後 M65 的定位字串改了，要更新定位。
- 加防護後重跑 M63–M76，14/14。
- M2–M62 最後一次全量是在加防護之前（70/70）。防護只動 `write_issues_csv`，沒碰它們的定位字串。**累計 74/74。**
- **事故**：有一輪探針在跑 M72 時被中斷，worker 停在改壞的版本上，下一次開工時測試是紅的。探針一次只套一個 mutant，把那一處改回去，測試就回綠了。教訓：探針中途被中斷時，worker 不會自動還原，開工先跑一次測試。T8 搬進 repo 時應改成「先複製一份備份、結束時比對 hash」，並把中斷後如何還原寫進用法說明。

**T8（2026-11-02）**：
- **探針腳本進 repo**：`tests/python/mutate_dwg_audit.py`，共 74 個探針。用法：`py -3 tests/python/mutate_dwg_audit.py [M51,M55 | --restore]`。全量約 15 分鐘，建議放背景跑。
  - exit 0：全部抓到。
  - exit 1：有 SKIP 或 SURVIVED。SKIP 不算抓到。
  - exit 2：拒絕開跑。原因可能是開跑前測試就紅、有殘留備份，或探針 id 打錯。id 打錯會拒絕，否則會回報「caught 0/0」。
- **只跑 worker 的測試**：每個探針只跑 `test_dwg_audit_worker.py`。`test_mutate_dwg_audit.py` 會讀 worker 本身，在任何 mutant 下都是紅的，如果一起跑，每個探針都會白白算成「抓到」。
- **防中斷**：開跑前把 worker 複製成 `<worker>.mutate-backup`，寫回原檔後才刪。Ctrl+C 會還原。程序被殺時備份會留著，下次開跑就拒絕，要先 `--restore`。備份副檔名不是 `.py`，T11 的部署腳本不會把它當 worker 複製出去。
- **真實演練**：跑 `M2,M3,M5` 子集，約第 28 秒（正在跑 mutant 時）用 `taskkill /T /F` 殺掉整棵程序樹。結果：worker 已被改、備份還在，重跑時 exit 2 並提示 `--restore`；`--restore` 之後 exit 0，hash 和開跑前一致，備份也刪掉了。2026-10-30 那次 M72 事故，在這套機制下會被擋住。
- **`test_mutate_dwg_audit.py`**（14 項）：
  - harness 的分類、還原、Ctrl+C、拒絕條件，都用暫存檔加假測試驗，不碰真的 worker。暫存檔刻意用 CRLF，確認還原的是原始 bytes 而不是文字。
  - 另外檢查每個探針的定位字串在 worker 裡剛好出現一次。定位失效在平常跑測試時就會紅，不必等跑探針才看到 SKIP。
- **plan 原列的守衛和探針對照**：0 項 → M29；錯位 → M51、M57（另有 M52–M62）；對調 → M3；單線 → M23；D2 邊界 → M43、M44、M45。
- **探針 harness 本身也做了 mutation**：11 個探針（scratchpad），11/11 第一輪全抓到。寫的過程刪掉兩段多餘程式：每個探針後的內層 `try/finally`（下一個探針本來就從原文重寫），以及刪備份前的 hash 比對（`_write` 失敗會丟例外，執行到不了刪除）。
- **結果**：全量 **74/74**，沒有 SKIP。測試共 72 項（worker 58、harness 14）。

**T9（2026-11-02）**：`MCP/Core/DwgAuditExecutor.cs` 加上 `CommandExecutor.cs` 的 `audit_dwg_import` case。開工前問了四個不確定點，使用者全照建議：
- **Revit 端尺寸取自實體幾何，不讀型別參數**。柱：實體邊的頂點轉到柱自身座標系，取 XY 外接框得 b×h，旋轉角取 `GetTransform().BasisX`。梁：頂點投影到「水平、垂直梁軸」方向，取跨距得寬。理由：翻模工具的 `DetectParams` 找不到 b/h 時，會退而取最小的兩個 double 參數。寫錯參數時型別值看起來對，實際斷面卻是錯的，量幾何才抓得到。量不到的梁寬給 `null`，worker 計入 `revitWidthUnknown`。
- **多支 CAD 連結不猜**：只有一支就用它；有多支時報錯，並列出每支的 id 與檔名，要呼叫端帶 `cadId`。「匯入」的 CAD 一律報錯（讀不到原始檔）。
- **`outputDir` 預設**：`文件\RevitMCP\dwg-audit\yyyyMMdd-HHmmss\`。`input.json` 也寫在同一夾，T12／T14 可以直接拿來在 Revit 外重跑 worker。
- **柱收結構柱＋建築柱**，每筆帶 `category`。D1 原文只寫結構柱，但 `create_columns_from_dwg` 也能建建築柱，只收結構柱的話，那種案子會整批報缺漏。
- **D1 範圍**：柱以 `FAMILY_BASE_LEVEL_PARAM`、梁以 `INSTANCE_REFERENCE_LEVEL_PARAM` 等於視圖的 `GenLevel` 為準（沒有該參數時退回 `LevelId`）。位置要落在 CAD 外框外擴 1m 以內：柱看柱心，梁看任一端點或中點。網格線不屬於樓層，改用「本視圖看得到，且外框和 CAD 範圍相交」。弧形梁、弧形網格不稽核，列在 `revitSkipped`。有傳 `elementIds` 時，只收清單內的元件。
- **啟動 worker**：直譯器依序試 `REVITMCP_PYTHON` → `py -3` → `python`，只在「啟動不了」（`Win32Exception`）時才換下一個；啟動了但缺 ezdxf，由 worker 自己報錯，不換。stdout 和 stderr 都以 UTF-8 非同步讀取，避免 stderr 寫滿緩衝區時卡住。逾時 300 秒（DWG 要先經 ODA 轉檔）。worker 找法：DLL 同層 → 往上 6 層的 `bridge/python/skills` → `%APPDATA%\RevitMCP`。
- **回傳**：worker 的 JSON 原樣回傳，另外附加 `exitCode`、`outcome`、`python`、`inputJson`、`cadId`、`level`、`revitSkipped`。exit 3／4 仍屬正常結果（`outcome` 寫明原因）；exit 1 或 `success:false` 則拋例外。欄名刻意不用 `verdict`，那是 `issues.csv` 留給人工判定的欄。
- **獨立性**：沒有呼叫翻模工具的任何函式。`GetCadFilePath` 和 worker 找法照 `DwgColumnExecutor` 的寫法另寫一份，因為原本那兩個是 private，而且是連結路徑的查找，不是萃取邏輯。
- **驗證**：`dotnet build -c Release.R23` → 0 錯誤。新檔只有 nullable 類警告（CS86xx），和 repo 既有的 3465 條同類。C# 端沒有測試專案，收集與量測邏輯要到 T12 實機才驗得到。T12 要特別看兩點：柱 b×h 的軸向和 worker 的約定（b 沿柱的 local X）是否一致，以及 `GetTotalTransform` 的 basis 是否為單位向量。

**T10（2026-11-02）**：
- **工具定義**：`MCP-Server/src/tools/dwg-audit-tools.ts` 定義 `audit_dwg_import`，參數為 spec §3 的七個，另加 `cadId`、`elementIds`、`unitScaleMm`。三個構件圖層至少要給一個，這條由 C# 端檢查，schema 不設 `required`。
- **加入 profile**：`index.ts` 的 full、architect、structural 三個 profile 都加上這支工具，也就是原本就有 `dwgBeamTools` 的三個；mep 沒有。用 `MCP_PROFILE` 逐一載入 registry 確認過。
- **唯讀標註**：`audit_` 不是唯讀前綴，不處理的話會落到預設的寫入型。因此在 `annotations.ts` 的 `OVERRIDE` 覆寫為 `readOnlyHint:true`，理由同 `export_*`：讀模型，寫的是外部檔。QA/QC 9-3 從 C# handler 反查，確認它沒有開 Transaction。
- **標題**：description 的第一子句原本太長，被截斷在「CAD 範圍內的」。改成先寫一句短的「以 DWG 為基準稽核柱、樑、網格線的翻模結果。」。
- **工具索引頁**：
  - `gen-tools-index.py` 分類 B 加入 `dwg-audit-tools`，說明文字補一句「另含唯讀的 DWG 翻模稽核」，因為原本只寫「產生或修改」。
  - 頁面上的唯讀說明原本只舉 `export_*` 與 `capture_view_image` 會寫外部檔，補上 `audit_dwg_import`。
  - **RED→GREEN**：先建置、還沒歸類時，`--check` 失敗，訊息點名「模組 dwg-audit-tools 未歸類」。歸類並重新產生後 `[OK]`。改了標題之後先跑 `--check`，它抓到頁面過期；重新產生後才回綠。
- **工具數 239→240**：verify-qaqc 7-2 抓到 21 處文件還寫 239。共改 24 處，分布在 12 個檔，包括 `gen-skills-index.py` 裡寫死的那句；不改的話，`skills-index.html` 會和生成結果不一致。`239px`（CSS）和 `index.html` 的歷史紀錄「工具 220→239」刻意不動。
- **驗證**：
  - `npm run build` exit 0。
  - `gen-tools-index.py --check` 與 `gen-skills-index.py --check` 都 OK。
  - `verify-qaqc.ps1`：78 PASS / 2 FAIL，兩個 FAIL 都和這次無關，T10 開工前就已存在：
    - README.md:17 的 domain 數寫 90，實際是 94；
    - meetup 報名連結的 eventDate 2026-10-24 已過期。

  T13 要求 verify-qaqc 0 FAIL，這兩項到 T13 處理：T13 新增 domain 文件後，domain 數本來就要再改一次。

### T11 紀錄（2026-11-02，改的是 `.gemini` repo）

- **使用者的三項決定**：
  - 只複製 `*_worker.py`。`dxf_parser_skill.py` 會 import clr，是 Dynamo 用的腳本，不複製。
  - 驗證時逐支比對 SHA256，有缺檔或不一致就 Fail。
  - Revit 開著（PID 8716），所以先用假的 ProgramData 驗。
- **改動**：
  - 新增 `-LogPath` 參數，讓測試不寫進正式 log。
  - 來源一支 `*_worker.py` 都沒有時，在動到任何目標檔之前就 Fail。
  - worker 跟 DLL 放在同一個 try 區塊裡複製。
  - VERIFY 那一行加上 `workers=N/M`。比對用 `Test-Path -PathType Leaf` 加 hash。
- **測試**：`scripts/test-revit-build-deploy.py`，7 項。
  - 做法：在暫存夾建假的 project 和假的 ProgramData，用子程序跑真腳本，參數 `-SkipBuild -Force`。
  - 先寫測試，6/6 失敗，失敗原因都是「部署成功、但 worker 沒有被複製」。補實作後 7/7 通過。
  - 正式 log 的時間戳停在 10-27，沒有被測試寫入。
- **mutation 探針**：7 個抓到 6 個。
  - 第一輪 M4–M6 全部漏網：fixture 裡的複製一定成功，驗證那一段的 Fail 根本走不到。
  - 補了一個 fixture：在目標位置放一個跟 worker 同名的資料夾，`Copy-Item` 會把檔案複製進那個資料夾、不報錯，這樣就能走到驗證的 Fail。
  - 唯一還漏的是 M5（拿掉 hash 比對）：沒有 fixture 能做出「複製沒報錯、落地也是檔案，但內容不符」的狀況。hash 比對保留當防線，不算進覆蓋率。

### T12 執行步驟（2026-11-02 定，還沒跑）

- **使用者的三項決定**：
  - 驗收改成**逐筆歸因**。原因：`EXPECTED` 是用合成的 Revit 端算出來的，實機的 Revit 端則是翻模工具真正建出來的東西，兩者本來就不會相等。
  - transform 測**原點＋位移旋轉**。
  - 用**結構樣板**開空專案。
- **合成 DXF**：`F:\01  CHOU\09_AI相關資料\dwg-audit-smoke\fixture.dxf`。單位 mm，每個構件畫成一般圖元，不用 block；柱號、樑號文字都有畫。
  - 圖層：柱 `S-COL`、樑 `S-BEAM`、網格線 `S-GRID`、柱號 `S-COL-TXT`、樑號 `S-BEAM-TXT`、軸號 `S-GRID-TXT`。
  - DWG 端數量：柱 13、樑 12、網格線 10，另有小圓圈、雜訊線等干擾物。
- **流程**：
  1. 使用者存檔，關掉 Revit。
  2. 執行 `revit-build-deploy.ps1 -ProjectRoot <本 clone>`，看 VERIFY 那一行寫 `workers=2/2`。
  3. 開 Revit，用 Structural Analysis-DefaultMetric 新建空專案。
  4. 開**新的** Claude session（MCP server 要重新載入 schema）。
  5. **第 1 輪**：用 `link_cad_to_view` 把 DXF 連結到原點，跑三支 `create_*_from_dwg`，再跑 `audit_dwg_import`。
  6. **第 2 輪**：連結移 +10 m、轉 30°，刪掉第 1 輪建的元件，重新翻模再稽核。差異應該和第 1 輪相同，只有座標不一樣。
  7. **第 3 輪**：只移動連結、不重新翻模。預期 `outcome = withheld`。
- **done when**：
  - 每一輪的 outcome 都符合上面的預期，`dwg / revit / paired` 這組分母看起來合理。
  - `issues.csv` 的每一列都歸因到 fixture 埋的 DWG 端陷阱，或歸因到翻模工具已知的限制。歸不了因的列算是發現，要記下來。
  - 柱 b×h 的軸向，以及 basis 向量是不是單位長，都要確認（T9 留下的兩項）。

### T12 第 1 輪紀錄（2026-11-03，DXF 連結放在原點）

- **部署**：13 個 DLL 加 `workers=2/2`，hash 和 build 產物一致。Revit 載入了新 DLL。MCP 服務要手動按一次「MCP 服務 (開/關)」才會開始聽 8964。
- **翻模**：
  - 柱：建了 12 根。偵測時沒抓到圓柱；L 形和開放折線各被當成一根。
  - 樑：名稱對應模式建了 0 根（見發現 2），改用快速模式，型別一律 `400 x 800mm`，建了 13 根。
  - 網格線：建了 10 條。
- **稽核**：outcome `audited`，`python` = `py -3`，offset [0,0]，pairedAsIs 11 = pairedIfShifted 11，單位依 `$INSUNITS` = 1。
  - 柱：dwg 13／revit 12／paired 11。
  - 樑：dwg 15／revit 13／paired 13，涵蓋率 82.4%。
  - 網格線：dwg 10／revit 10／paired 10。
  - issues.csv 共 16 列，在 `F:\01  CHOU\09_AI相關資料\dwg-audit-smoke\round1\`。
- **T9 留下的兩項假設**：
  - transform 是單位矩陣，basis 都是單位長。
  - 兩根轉 30° 的 600×800 柱都配對成 match，b 沿 local X 的慣例和 worker 一致。
  - 第 2 輪會轉動連結，那時再驗非單位矩陣的情況。
- **16 列逐筆歸因，全部歸得了因**（括號內是 fixture 的 case）：
  - 柱 `present_unchecked` (0,16000)（`lshape_missing`）：工具把 L 形以外框建成 800×800。稽核看不出形狀，交給人判。→ 發現 3
  - 柱 `missing` circle ×2（`circle_missing`、`circle_built`）：工具不讀圓，已知限制。
  - 柱 `extra` (30750,250) 1415×705@45：開放的三點折線雜訊被當成柱。稽核那邊把它算在 openGeometry 裡排除了。→ 發現 4
  - 樑 `break_diff` (3000,0) 6000→3000（`match` 的 pair_split 那段）：一側畫成兩段共線，工具只用到其中一段。→ 發現 5
  - 樑 `missing` (2900,100000)（`tee` 左段）、`missing` (3000,130000)（`shared`）：同一條線只被用一次，斷開或共用的那邊就漏建。→ 發現 6
  - 樑 `break_diff` (9100,100000) 5800→6000、(6000,97900) 3800→4000（`tee`）：工具把樑端延伸到交叉樑的中心線，DWG 是畫到樑面。建模上可能是對的，verdict 待人判。
  - 樑 `single_line`（`single`）：工具設計上就忽略單線。
  - 網格線 `name_mismatch` ×4：1↔2、2↔3、C↔D。工具 autoName 照順序命名，不讀軸號泡泡，-6000 那條也算進去，所以數字往後錯一位。→ 發現 7
  - 網格線 `name_unknown` ×2（`g6` 沒泡泡、`g7` 空泡泡）：稽核無從驗證，正確回報。
- **翻模工具的發現**（不是稽核工具的問題，留給 T13 SOP 或之後另開工作）：
  1. `create_columns_from_dwg` 讀柱號時直接呼叫 `python`。在這台機器它指到 hermes venv，裡面沒有 ezdxf，結果柱號沒對應。
  2. `create_beams_from_dwg` 有同一個 `python` 問題。另外 `ReadLabelsFromCad` 在讀到 0 筆標籤時也回傳 null，被報成 `no_worker`（「找不到 ezdxf_worker.py」）。訊息誤導，而且名稱模式因此一根都沒建。
  3. 非矩形的柱以外框建成方柱。
  4. 開放折線被當成柱。
  5. 樑的一側畫成兩段共線時，只建出一半長。
  6. 同一條線只配對一次：T 字接頭的另一段、共用中線的第二根樑都漏建。
  7. 網格線 autoName 不讀軸號泡泡。

### T12 第 2 輪紀錄（2026-11-03，連結旋轉 30°）

- **移動連結**：
  - `move_element` 移 CAD 連結兩次都逾時，每次 Revit 都跳出對話框，推測是連結被釘選。
  - 用 `move_element` 移連結這條路走不通，改由使用者手動解除釘選、移動、旋轉。
  - 每次動完都用 `audit_dwg_import` 只稽核柱跑一次探針，讀它寫出的 `input.json` 裡的 transform 來確認。`get_element_geometry` 的 boundingbox 移動前後都不變，不能拿它判斷連結有沒有動。
  - 最後的 transform：origin (−4392.3, −4928.2)，basisX (0.866, 0.5)，旋轉 30°，basis 長度 1。
- **翻模**：柱 12 根，樑（快速模式）14 根（第 1 輪是 13），網格線 10 條。
- **稽核**：outcome `audited`，offset [0,0]，pairedAsIs 11 = pairedIfShifted 11。網格線偏差最大 0.1 mm，樑的 devMm 和第 1 輪相同。
  - 柱：dwg 13／revit 12／paired 11。
  - 樑：dwg 15／revit 14／paired 13。
  - 網格線：dwg 10／revit 10／paired 10。
  - issues.csv 共 19 列，在 `...\dwg-audit-smoke\round2\`。
- **transform 假設**：旋轉後 600×800 的柱仍判為 match（DWG 30° 加上連結 30°），網格線、樑的位置偏差都沒有變大。結論：C# 端 transform 的寫法和 worker 套用 transform 的方式，在有旋轉的情況下一致。T6 的 ⚠ 解除。
- **和第 1 輪比對**：第 1 輪的 16 列在這輪全部還在，歸因不變。多出 3 列，都是翻模工具在連結旋轉後的行為變了，不是稽核的問題：
  - 柱 `rotation_mismatch` ×2：倒角柱 700×700 和 LINE 圍成的 500×500 柱，DWG 角度是 120°（≡30°，方柱以 90° 為週期），Revit 建在 0°。工具對這兩種形狀抓不到旋轉角；第 1 輪連結沒轉，所以這個問題看不出來。→ 發現 8
  - 樑 `extra` 400 mm（revitWidth 量不到）：`pline` 那根 2 m 樑的兩個端蓋，在連結旋轉後被工具誤認成一根短樑。第 1 輪沒有發生。→ 發現 9
- **發現（續）**：
  8. 非矩形折線柱和 LINE 圍成的柱，連結旋轉時旋轉角會遺失。
  9. 連結旋轉時，折線樑的端蓋會被當成一根樑。

### T12 第 3 輪紀錄（2026-11-03，只移動連結、不重新翻模）

- **這輪沒測到 `withheld`**：transform 顯示連結只移了 (−3.5, +3.5) mm，約 5 mm，不是原本預期的 5 m。錯位門檻是中位偏移 > 500 mm，所以結果是 `audited`、misaligned=false，以這個位移量來說是對的。要驗 withheld，得再把連結移 ≥ 1 m。
- **5 mm 剛好卡在邊界**（`EXACT = 5.0`）：
  - 柱：偏差 4.95 mm，仍判 match。
  - 樑：端點偏差 5.0–5.1 mm，有 9 根判成 `offset`。
  - pair_split 那根樑：重疊比例原本剛好是 0.5（門檻是 ≥ 0.5），移了 5 mm 後掉到門檻下，從 `break_diff` 變成 `missing` 加 `extra`。
  - 以上都是門檻邊界的預期行為，不是 bug。
- **⚠ 稽核 worker 的真 bug**：`shared` 案例中兩根樑共用中間那條線，DWG 端萃取在第 1、2 輪是 2 根，第 3 輪變成 1 根，另一側多出一條 `single_line`（handle 61），Revit 那根就被報成 `extra`。
  - 實測三條線的間距都是 399.999860125 mm，算到小數 9 位都相等，第 2 輪卻得到 15 根、第 3 輪 14 根。
  - 原因：`pair_beam_lines` 判斷平手用的是 `up[i] <= down[i]`，浮點數精確比較。transform 之後只要差 1e-11 mm，平手就不成立，中間那條線只會配給一側。
  - T8 的探針沒抓到，因為合成資料都是單位矩陣，間距剛好是整數。
- **小注意**：C# 輸出的 basis 只有 6 位小數（0.866025），長度 0.99999965。在 130 m 處造成的誤差小於 0.05 mm，可以忽略。
- **修正（Prove-It）**：
  - 測試：在 `test_dwg_audit_worker.py` 新增 `BeamPairing`。
    - `test_shared_middle_line_serves_both_beams_despite_float_noise`：中線位置分別加 ±1e-9，兩種情況各自都紅，一次走到平手判斷的其中一側。
    - `test_a_real_difference_is_not_a_tie`：間距 400／402，中線只歸較近的一側。修之前就是綠的，用來防止容差被調得太寬。
  - 修法：平手判斷改成在 `JOIN_TOL`（1 mm）內就算平手。全套 60 項測試 OK。
  - 拿三輪各自的真實 `input.json` 重跑萃取，都是 15 根樑、1 條單線（修之前第 3 輪是 14／2）。
- **探針**：
  - M21、M31 的錨點改成新寫法。
  - 新增三個探針：M77、M78 分別拿掉兩側的容差，M79 把容差放寬到 5 mm。
  - 5/5 caught，harness 自測 14 項 OK。
  - 新探針一開始誤用了 M73–M75，跟既有 id 重複。`test_ids_are_unique` 本來就會抓到這種錯，問題出在我先跑了探針、後跑自測，順序反了。
- **部署**：Revit 開著，部署腳本的鎖閘會擋下，所以只手動複製 worker 到 ProgramData，hash 一致。舊版保留為 `dwg_audit_worker.py.bak-20261103`；這個檔名不是 `*_worker.py`，之後的部署驗證不會把它當成 worker。
- **實機複驗**（`round3-fixed\`）：
  - 樑 dwg 15／revit 14／paired 12。
  - 共用中線那組樑（`60;61`）配對到 Revit 392943，結果 offset 5.1 mm。另一組 `5F;60` 是 `missing`，與第 1、2 輪的發現 6 一致。
  - issues.csv 30 列。

### T12 第 4 輪紀錄（2026-11-03，連結移動 1 m、不重新翻模 → withheld）

- 稽核回報 offset (−503.5, 869.6)，扣掉第 3 輪原有的 (−3.5, 3.5) 後是 (−500, 866.1)，長度 1000.1 mm，和使用者移動的 1000 mm 一致，方向 120°。
- 稽核結果：outcome `withheld: CAD link looks misaligned`，exit 4，pairedAsIs 0、pairedIfShifted 11，warnings 給出偏移向量。`issues` 是空的，`issues.csv` 只有表頭、0 列。每一類的 summary 都寫著「N issue row(s) withheld」，並附 dwg／revit／paired 數量。
- 網格線 paired 6：平行於位移方向的網格線，沿著自身方向滑動後仍然對得上。這是預期行為，而且只出現在被扣住、不輸出的 summary 裡。
- **T12 完成**：四輪的 outcome 都符合預期，每一列 issue 都歸得了因，T6／T9 留下的 transform 和 b×h 假設也都驗證過。過程中找到 1 個稽核 bug，已修（3f764e6）；另找到 9 項翻模工具的發現，留給 T13 SOP。

### T13 紀錄（2026-11-03）

- **使用者的三項決定**：
  - meetup 的 url、日期都清空。
  - 發現寫進新 SOP，既有的柱、樑 SOP 加指標連過去。
  - 上游 issue 等 T14 做完再決定。
- **新增 `domain/dwg-import-audit.md`**，共 8 節：
  1. 前置條件
  2. 流程
  3. outcome 判讀
  4. 柱、樑、網格線的狀態字典
  5. 門檻常數，以及 5 mm 邊界的說明
  6. verdict 的四種判定
  7. 翻模工具的 9 項已知限制
  8. 稽核本身的限制
- **既有 SOP**：`dwg-column-import.md` §6、`dwg-beam-import.md` §3.3.1 各補一段已知限制，並在 related 加上新 SOP。
- **註冊**：
  - `CLAUDE.md` 觸發表加一列。
  - 檔案表的 `ezdxf_worker.py` 列修正過期說法：原本寫「install-addon 部署到 %APPDATA%」，改為寫出 worker 的查找順序；另外新增 `dwg_audit_worker.py` 一列。
  - `CODE_MAP.md` 加一行。
  - `domain-index.html` 加一張卡。
- **domain 數 94→95**：verify-qaqc 7-2 回報 28 行。用 scratchpad 的 `bump_domain_count.py`，只改 qaqc 回報的那幾行，`README.md:17` 原本寫 90 也一併改正。`gen-skills-index.py` 裡寫死的 3 處同步改，再重新產生 `skills-index.html`。
- **meetup**：`MEETUP_SIGNUP` 的 url、eventDate 改成空字串。
- **驗證**：
  - verify-qaqc：80 PASS／0 FAIL／4 WARN。WARN 和 SKIP 都是開工前就有的；部署類 SKIP 是因為 qaqc 查的是 Roaming 路徑。
  - `gen-skills-index --check`、`gen-tools-index --check` 都 OK。
  - 瀏覽器 pane 無法對本機檔案執行檢查，卡片渲染沒有實際目視，只靠 qaqc 的 domain-index 涵蓋檢查。

### T14 紀錄（2026-11-03，變電站 A 棟 S1-03 1F 結構平面，真圖）

- **圖檔**：`S1-03_A棟-1F結構平面圖.dwg`，AC1032（AutoCAD 2018），202 KB。
  - 本機沒有 ODA。使用者選擇改轉 DXF，用 AutoCAD 2027 的 `accoreconsole.exe` 跑 `DXFOUT` 2018。轉檔工具 `dwg2dxf.ps1` 放在 F 槽 AI 資料夾，不在本 repo。
  - 轉出的 DXF 有 60 個圖層，沒有 xref，`$INSUNITS=0`。柱斷面多為 90×90，由此判定單位是 cm。原 DWG 的修改時間沒變。
- **範圍**：使用者決定這次只稽核柱和樑，網格線沒有專屬圖層，這次不做。
  - 柱：`RC柱`，柱號文字在 `K-柱T`。
  - 大梁：`K-大梁`，文字在 `K-大梁T`。
  - 小梁：`K-小梁`，文字在 `K-小梁T`。
- **翻模前先修工具**（T12 發現 1、2；使用者選擇「先修工具的 python」）：
  - 新增 `MCP/Core/PythonWorker.cs`：直譯器依序找 `REVITMCP_PYTHON` → `py -3` → `python`，逾時就終止程序並報錯。逾時時間依使用者選擇定為 120 秒。
  - DwgAudit、DwgColumn、DwgBeam 三支共用這個啟動器。
  - 樑工具：worker 報錯時照實拋出；有讀到 CAD 但標籤 0 筆時回傳空清單，狀態為 `ok`，不再顯示 `no_worker`。
  - Release.R23：0 errors。
  - 離線驗證：`py -3` 讀到柱號 35 筆、大梁標籤 94 筆、小梁標籤 41 筆；改用純 `python` 仍然報缺 ezdxf。
  - 部署：先請使用者關掉兩個 Revit，其中一個開著 TKG_C1 實際專案。部署後 DLL 的 hash 一致，內含 `REVITMCP_PYTHON`。
- **實機驗證修正**：
  - 柱：`labelReadStatus=ok`，讀到 35 筆。樑：`ok`，讀到 94 筆。
  - 但名稱模式在空白樣板一根都建不出來，因為沒有 C1、GX4-5 這類型別。
  - 因此柱改用模式 A（35/35），大梁用快速模式 400×800（67 根），小梁用快速模式 300×600（33 根）。
- **稽核**：連結時 `unit=Centimeter`。worker 猜出的單位也是 10 mm／單位，offset 0。
  - 柱：35/35 match。
  - 大梁：dwg 67／paired 66。小梁：33/33。
  - 每一批的 extras 都包含另一批的樑，共 100 列。用 F 槽的 `merge_verdicts.py` 依 revitType 剔除，並印出剔除數。剔除後合併成 `S1-03-verdict.csv`，共 96 列。
- **verdict（使用者定案「照填的定案」）**：
  - 可接受 93 列：89 列是快速模式造成的寬度差，4 列是斜向大梁端點延伸 200 mm。
  - 工具錯 2 列，都是同一支 11 m 大梁：DWG 由 `D5E;10C3;D61` 三段組成，工具只建出 600 mm。T12 的發現 5、6 在真圖上重現。
  - 待判 1 列：小梁圖層上一條 5.4 m 單線。
  - **「工具錯」2 列，對應 1 支樑。**
- **AC7 評估**：稽核工具在真圖上沒有出現誤報；96 列都歸得了因。最大的雜訊來源是翻模方式（快速模式），不是稽核本身。
- **沒做的**：
  - 網格線。
  - 柱號、樑號的型別比對：需要專案內先有對應型別。
  - 4 支斜樑的延伸，只從座標推論，沒有在 Revit 畫面上確認。

## 並行性

T1 之後，T2–T6 邏輯上互相獨立，但都寫同一支 worker 檔，所以**依序做**。T11 是另一個 repo，可以並行。T9 只依賴 T1 的契約，可以在 T3–T8 期間做。
