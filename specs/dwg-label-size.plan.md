# Plan：dwg-label-size

Spec：`specs/dwg-label-size.md`（決定 D1–D8）。2026-11-03。

**修訂（2026-11-03）**：使用者提出改走「先把尺寸表轉成 CSV、人審過，再翻模」，對應 spec 的 D5–D8。T2 改為匯出、讀取 CSV，另新增 T2b、T2c；翻模工具的參數由 `sizeTableLayer` 改成 `sizeTableCsv`。T1 的解析器照舊使用。

## 讀過的程式

- `MCP/Core/DwgColumnExecutor.cs`
  - `CreateColumnsFromDwg`：標籤與柱以 2000 mm 內最近距離配對，再呼叫 `MatchSymbolByLabel` 找型別；找不到就 `continue`，T14「一根都不建」就是這裡。
  - `GetOrCreate(bs, w, d, wp, dp)`：依尺寸找型別，找不到就複製一個。
- `MCP/Core/DwgBeamExecutor.cs`
  - `CreateBeamsFromDwg`：分兩波處理，正交樑配對距離 2500 mm，斜樑以點到線段的距離配對；配對過的標籤用 `usedLabelKeys` 記住，不會再用。
  - `MatchSymbolByLabel`：目前樑沒有依尺寸建型別的路徑。
- `bridge/python/skills/ezdxf_worker.py`：輸入 `filepath layer`，輸出 `data[{text,x,y,…}]`。
- `MCP/Core/Commands/CommandExecutor.GM_GreenMaterial.cs:103-418`：共用參數的寫法，暫時切換 `SharedParametersFilename`，再呼叫 `NewInstanceBinding`。
- `MCP-Server/src/tools/dwg-column-tools.ts`、`dwg-beam-tools.ts`：兩支工具的 schema。

## 設計重點

- **可測的邏輯都放在 Python**，包括解析尺寸表、判斷文字是不是編號、依編號查尺寸。原因是本 repo 沒有 C# 測試專案。
- **C# 只負責四件事**：把標籤配對到構件、依尺寸取得型別、寫入參數、彙整清單。
- **S1-03 真圖不進 repo**（客戶資料）。單元測試用合成的 DXF，照 S1-03 尺寸表的版面重做一份；真圖驗收只在本機跑。

## 任務

- [x] T1：`bridge/python/skills/size_table.py` — done when：AC1、AC2 在合成表上通過（depends: —）
  - `parse_table(texts)`：
    - 依 y 把文字分成列；
    - 找到「編號／尺寸」表頭後切成左右兩半；
    - 認得類別欄：柱、大梁、小梁；
    - 跳過基礎、板厚、牆厚三區；
    - 認得單位列。
  - `expand(codes)`：展開逗號、`~` 範圍，以及「其餘 X開頭」。
  - `lookup(code, kind)`：優先序依序是完全相符、清單／範圍、其餘。
  - `is_code(text)`：判斷文字是不是編號。
  - 測試檔 `tests/python/test_size_table.py`，兩種結果都要測：查得到、查不到，以及被濾掉的文字。
- [x] T2：`size_table.py` 新增 CSV 的匯出與讀取 — done when：spec AC2、AC3 的單元測試全部通過，S1-03 本機跑 AC4 也通過（depends: T1）
  - `to_csv_rows(table)`：每個編號一列，`~` 範圍展開；「其餘」各自保留成一列。
  - `write_csv(table, path, overwrite)`：用 UTF-8 BOM 寫出。檔案已存在而 `overwrite` 沒給時拒絕寫入。
  - `load_csv(path)`：讀進來，遇到錯誤要報出行號。
  - `lookup_csv(rows, code, kind)`：先找完全相同的編號，找不到再套「其餘」，前綴最長者優先。
  - CLI：`py -3 size_table.py export <dxf> <layer> <csv> [--overwrite]`。
- [x] T2b：`ezdxf_worker.py` 加第 3 個參數 `size_table_csv`（選填）— done when：worker 測試通過，只給兩個參數時輸出和改之前逐 byte 相同（depends: T2）
  - 給了這個參數時：每筆標籤多 `code`、`size{w,d,source}` 兩個欄位，另外輸出 `ignored` 筆數。
  - CSV 有錯時，回 `error`，訊息裡要有行號。
- [x] T2c：新 MCP 工具 `export_dwg_size_table`（唯讀）— done when：build 0 errors、`npm run build` 通過、`gen-tools-index --check` 通過，verify-qaqc 的工具數為 241（depends: T2）
  - C# handler：沿用 `PickCad`、`GetCadFilePath` 這兩段寫法；呼叫 `PythonWorker` 跑 `size_table_worker.py export`。
  - 預設輸出到 `文件\RevitMCP\size-tables\<CAD 名>.csv`。
  - TS：放在 `dwg-audit-tools.ts` 或新模組；在 annotations 標為唯讀；分類 B；工具數從 240 改為 241。
- [x] T3：`MCP/Core/SharedParamHelper.cs` 加 `EnsureInstanceTextParam(doc, name, BuiltInCategory, group)` — done when：`dotnet build -c Release.R23` 0 errors（depends: —）
  - 共用參數檔：`文件\RevitMCP\RevitMCP_SharedParams.txt`，可重複使用。
  - 用 try/finally，結束時一定還原使用者原本的 `SharedParametersFilename`。
  - 參數已經存在時直接回傳；但如果它不是文字型別或不是實例參數，要報錯。
  - ⚠ 參數會永久留在專案裡。要回退得在 Revit 手動刪參數，而且不會影響已經寫入的其他參數。
- [x] T4：柱：`sizeTableCsv` — done when：build 0 errors，回傳多出 `sizeTable`、`tableMiss`、`labelAmbiguous`、`tableDrawingMismatch`、`柱號Written` 等欄位（depends: T2b、T3）
  - 標籤配對到柱。
  - 尺寸從表上取，並且依 DWG 柱輪廓的方向擺放兩個邊長。
  - 表上的尺寸和 DWG 輪廓差超過 6 mm，列進清單。
  - 再呼叫 `GetOrCreate` 取得型別，最後寫入「柱號」。
  - 處理順序依 D1、D2。
- [x] T5：樑：`sizeTableCsv` — done when：build 0 errors，回傳欄位比照 T4，另加 `noLabel`（depends: T2b、T3）
  - 新增樑專用的 `GetOrCreate`，參數名稱用 `DetectParams` 找出的 b、h。
  - 有給 `sizeTableCsv` 時，就不走 `MatchSymbolByLabel`。
  - 寫入「梁號」。
  - 處理順序依 D1、D2、D3。
  - 斜樑的第二波一併處理。
- [x] T6：兩支工具的 TS schema 加 `sizeTableCsv` 和說明 — done when：`npm run build` 與 `gen-tools-index.py --check` 都通過（depends: —）
- [ ] T7：部署並在 S1-03 實機驗收 — done when：AC6、AC7、AC8 都通過（depends: T2c、T4、T5、T6）
  - 步驟依序是：匯出 CSV → 使用者補上 WG3 → 翻模 → 稽核。
  - 用空白結構樣板。
  - 部署前要先關掉 Revit。
- [ ] T8：迴歸、文件、qaqc — done when：AC9 通過，verify-qaqc 0 FAIL（depends: T7）
  - 跑 worker 測試，以及合成 DXF 的冒煙測試。
  - 文件：`dwg-column-import.md`、`dwg-beam-import.md` 加「尺寸表模式」一節；`dwg-import-audit.md` §7 補註。
  - `CLAUDE.md` 的觸發詞表加上：尺寸表、柱號、梁號。

## 並行

- T1→T2→T2b 是 Python 線，T3 是 C# 線，T6 是 TS 線，三條可以並行。T2c 要等 T2。
- T4、T5 都要等 T2b 和 T3 完成。T4、T5 改的是不同檔案，可以並行；但兩者都會用到 T3 的 helper，介面要先定案。
- T7、T8 依序做。

## 紀錄

### T1（2026-11-03）

- **版面**：先把真表的文字座標印出來，確認以下幾點，解析器照這個寫。
  - 「編號／尺寸」表頭有兩組，表格分成左右兩半。
  - 類別標籤和該列的 y 差約 3。
  - 逗號結尾的編號格接續到下一列，下一列沒有尺寸。
  - 表格右側是註解欄，`單位：cm` 寫在表頭上方。
- **解析法**：
  - 把表頭以下文字的起始 x 分群（間距門檻是字高的 1.5 倍），離表頭最近的那一群就是該欄。
  - 每半邊編號欄左邊那一群是類別欄。
  - 列分群用 0.75 倍字高。
- **測試**：`tests/python/test_size_table.py`，共 27 項，全部用合成表。合成表照真表的結構做，但編號、尺寸都另外編，不放客戶資料。
  - 先寫測試：模組還不存在，測試紅燈。實作後 24/24 一次就綠了，所以馬上跑 mutation 探針確認測試有在檢查東西。
  - 第一輪 18 個探針抓到 15 個。漏掉的 3 個都是 fixture 沒覆蓋到：範圍的下界、兩組「其餘」前綴重疊時取最長、範圍兩端前綴不同。補了 3 項測試，18/18。
  - `tests/python` 全部 101 項 OK。
- **真表本機驗收**（F 槽 `check_size_table.py`，不進 repo）：
  - AC1：13/13 對。共 20 條規則。
  - 略過的區段：基礎 5、板厚 3、牆厚 1；材料強度那一區被拆成以「鋼筋…」為名的區段，略過 1。unparsed 為 0。
  - AC2：`K-大梁T` 共 94 筆，70 筆是編號，24 筆略過。
  - 柱號 35 筆全部查到：explicit 18、default 17。
  - 小梁 34 筆全部查到。
  - 大梁 68 筆查到，2 筆 `WG3` 查不到：表上沒有 WG3，而 WG 不以 G 開頭，套不到「其餘 G開頭」。這是圖面本身漏了，依 D1 處理。

### T2（2026-11-03）

- **新增**：`to_csv_rows`、`write_csv`、`load_csv`、`lookup_csv`、`read_layer_texts`，以及 CLI `export`。
  - 所有錯誤一次回報，每筆附行號。
  - 同一筆資料重複出現可以接受；同一個編號給了不同尺寸，報衝突。
  - CLI 執行成功時，輸出 JSON 給 T2c 使用。
- **測試**：`test_size_table.py` 由 27 項增為 48 項。
  - 新增 CsvExport 5 項、CsvLoad 13 項、Cli 3 項。Cli 會用 ezdxf 產生合成 DXF，再以子程序執行 CLI。
  - 先寫測試：21 項錯，原因是函式還不存在。實作完成後 48/48 通過。
- **mutation 探針**：
  - CSV 部分 17 個探針，第一輪抓到 16 個。漏掉的是 C11（拿掉表頭檢查）：原本那條測試的資料列本身類別就錯，不靠表頭檢查也會報錯，所以那條測試只是擺著好看。改成「表頭錯、資料列正確」之後，17/17 都抓得到。
  - T1 的解析器探針重跑，仍是 18/18。
- **S1-03 本機驗收 AC4**：
  - CLI 匯出 `S1-03-size.csv`，63 列、20 條規則，unparsed 0。
  - 以 CSV 查和直接查表比對 97 個不同編號（AC1 的 13 個，加上三個標籤層上的所有編號），0 個不同。

### T2b（2026-11-03）

- **介面**：`ezdxf_worker.py <cad> <layer> [<csv> <column|beam>]`。只要有給 CSV，第 4 個參數就必填。
  - 給了 CSV 時，標籤只留下編號，每筆多帶 `code`，以及 `size{w,d,source,line}` 或 null；另輸出 `ignored`。
  - 以下情況回傳 error JSON，exit 1：CSV 有錯（訊息附行號）、檔案不存在、類別參數錯誤、找不到 `size_table` 模組。
- **測試**：新增 `tests/python/test_ezdxf_worker.py`，共 9 項，以子程序方式執行。這是 ezdxf_worker 第一份測試。
  - 先寫測試：7 項紅，只有兩參數的契約測試是綠的。實作後 8/8 綠；之後再加一項「worker 單獨部署、旁邊沒有 size_table」，9/9。
- **兩參數相容性**：改動前先存下 6 個情境的 stdout bytes 和 exit code（合成圖層、空圖層、檔案不存在、S1-03 三個標籤層），改完逐 byte 比對，6/6 完全相同。
- **mutation 探針**：9/9 抓到。第一輪有 3 個顯示 SKIP，原因是 worker 檔是 CRLF，跨行的錨點字串比對不到。探針改成支援 CRLF 後重跑，都抓到了。SKIP 不算抓到。
- **`tests/python`**：131 項全過。
- **部署缺口（已解，同日）**：`revit-build-deploy.ps1` 只複製 `*_worker.py`，`size_table.py` 不會被部署到 DLL 同層，Revit 端一給 CSV 就會失敗。使用者決定改名為 `size_table_worker.py`（`git mv`），部署腳本不必改。它本來就會被 T2c 當 CLI 執行，本身就是 worker。下次部署時 VERIFY 那行應該顯示 `workers=3/3`。本段以上的紀錄保留當時的檔名 `size_table.py`。

### T2c（2026-11-03）

- **C#**：
  - 新增 `MCP/Core/DwgSizeTableExecutor.cs`。沒有 Transaction，CSV 預設輸出到 `文件\RevitMCP\size-tables\<CAD 名>.csv`。
  - 用 `PythonWorker` 執行 `size_table_worker.py export`，worker 回 `success:false` 時直接拋出它的錯誤訊息。回傳內容多附 `cadId`、`cadPath`、`python`、`next`。
  - `DwgAuditExecutor` 的 `PickCad`、`GetCadFilePath` 改成 `internal`；`FindWorker` 多一個檔名參數，預設值不變，所以稽核工具的行為不受影響。
  - 在 `CommandExecutor.cs` 新增 case。Release.R23 編譯 0 errors，只多了 nullable 警告。
- **TS**：
  - 工具加在 `dwg-audit-tools.ts`，分類 B 已經存在，三個 profile 自動帶到這支工具。
  - `annotations.ts` 的 OVERRIDE 標為唯讀。原因是 `export_` 不是唯讀前綴，其他 `export_*` 也都是逐一覆寫。
  - `gen-tools-index.py` 分類 B 的說明補上尺寸表匯出。
  - 先跑 `--check` 是紅的（頁面過期），重新產生後轉綠。`npm run build` exit 0。
  - tools-index 上的卡片顯示為唯讀、分類 B。
- **工具數 240→241**：
  - verify-qaqc 7-1 列出 21 處，用 `bump_domain_count.py`（照 qaqc 報的行號替換，對工具數一樣適用）改了 19 行；`gen-skills-index.py` 寫死的 1 處也改了，再重新產生頁面。
  - **qaqc 的盲點**：README.md:17 的 `**240 MCP tools**`、README.zh-TW.md:17 的 `**240 個 MCP 工具**` 與 `**94 份專業 BIM SOP**` 三處，不在 qaqc 的比對樣式裡，qaqc 回報 0 FAIL 時這三處其實是錯的。最後一處表示 T13 改 domain 數時 zh-TW 那行漏改。三處已手動修正，並另外用 grep 掃過全站，沒有其他殘留。
  - 尚未補上 qaqc 的比對樣式，留待之後處理。
- **驗證**：verify-qaqc 80 PASS／0 FAIL；`gen-tools-index --check`、`gen-skills-index --check` 都是 OK。
- **還沒實機驗證**：要到 T7 部署後，在 Revit 實際跑一次匯出。

### T3（2026-11-03）

- **`SharedParamHelper.EnsureInstanceTextParam(doc, name, bic, out action)`**
  - 回傳的 action 為 `existing`、`expanded` 或 `created`，必須在呼叫端的 Transaction 內呼叫。
  - **參數已存在**：
    - 是實例參數且為文字：直接沿用。品類不在綁定範圍內時，用 `ReInsert` 擴充。
    - 是類型參數，或不是文字：報錯，不移除、也不重綁別人的參數。
  - **參數不存在**：
    - 從 `文件\RevitMCP\RevitMCP_SharedParams.txt` 的群組 `RevitMCP` 取得或建立定義，類型 `SpecTypeId.String.Text`。
    - 用 `InstanceBinding` 綁到該品類，參數群組為識別資料：2024 以上用 `GroupTypeId.IdentityData`，以下用 `PG_IDENTITY_DATA`，條件寫法和 `GM_GreenMaterial` 相同。
    - 切換 `SharedParametersFilename` 寫在 try/finally 裡，一定還原。
    - 共用參數檔裡已有同名但不是文字類型的定義時，報錯。
- **`SetText(e, def, value)`**：用 `get_Parameter(Definition)` 寫入這個專案參數，不用 `LookupParameter`，避免族群裡同名的參數先被找到。
- **驗證**：Release.R22、R23、R24、R25、R26 五個 config 都 build 成功，0 errors，兩個 `#if` 分支都有編譯到。實際行為（建立、沿用、擴充、報錯）要到 T7 才能在 Revit 驗證，這個 repo 沒有 C# 測試專案。

### T4（2026-11-03）

- **`DwgColumnExecutor` 新增尺寸表模式**，有給 `sizeTableCsv` 時啟用：
  - `textLayerName` 改為必填；CSV 檔不存在就直接報錯。
  - 呼叫 `ReadLabelsFromCad` 時多帶 `sizeTableCsv`，worker 改用 4 個參數。標籤多帶查表結果（`Size`、`SizeW`、`SizeD`、`SizeSource`、`SizeLine`）。
  - 讀取失敗、讀到 null、或讀到 0 筆編號，都直接報錯。避免整批悄悄退回幾何尺寸，結果看起來還是成功。
- **在 Transaction 開頭先確保「柱號」參數存在**：`SharedParamHelper.EnsureInstanceTextParam`，品類用 `bic`，結構柱、建築柱都適用。
- **`SymFromSizeTable` 對每根柱的處理**：
  - 取 2000 mm 內最近的編號。
  - 第二近的距離小於最近的 2 倍時，列入 `labelAmbiguous`（D2）。
  - 查不到表的列入 `tableMiss`，改用幾何尺寸（D1）。
  - 沒有標籤的列入 `noLabel`，「柱號」留空。
  - 表上的兩個尺寸，取與輪廓 (W, D) 總差最小的方向擺放；任一邊差超過 6 mm 就列入 `tableDrawingMismatch`，但型別仍照表。6 mm 和稽核的 `SIZE_TOL` 相同。
  - 最後呼叫 `GetOrCreate` 取得型別，再用 `SetText` 寫入「柱號」。
- **回傳**：`mode`、`numberParam{name,action}`、`numbersWritten`、`sizeTable`（編號→尺寸→根數），以及上面四份清單。
- **沒給 `sizeTableCsv` 時**：舊路徑只多了一個傳 null 的參數和加寬的 tuple，worker 仍用兩個參數呼叫；這個介面 T2b 已經驗證過輸出逐 byte 相同。
- **驗證**：R22–R26 五個 config 都 build 成功，0 errors。這段 C# 沒有自動測試，方向判定和清單內容要到 T7 用 S1-03 實機驗。
- **順手發現（本計畫不處理）**：`MakeRect` 裡有 `if (Math.Abs(wMm - dMm) < Tol) rot = 0;`，正方形柱的旋轉角會被直接丟掉。這就是 T12 發現 8 的根因。

### T5（2026-11-03）

- **`DwgBeamExecutor` 新增尺寸表模式**，有給 `sizeTableCsv` 時啟用：
  - 不能和 `typeName` 一起給；必須至少給一個樑號文字圖層；CSV 檔必須存在。
  - 族群要能偵測到寬、深參數。深度預設值取 `baseSym` 的 h，供 D1／D3 使用。
  - 讀標籤失敗、讀到 null、X／Y 兩邊加起來 0 個編號，都直接報錯，不建任何樑。
- **「梁號」參數**：Transaction 一開始就呼叫 `EnsureInstanceTextParam(..., OST_StructuralFraming)`。
- **兩波配對**：
  - 第一波正交樑：在同方向的標籤清單裡，取 2500 mm 內最近的。
  - 第二波斜樑：取點到線段距離小於「樑寬一半 + 500 mm」的標籤，和名稱對應模式相同。
  - 先把 X、Y 兩份清單**依座標去重**。X、Y 指定同一個文字圖層時（S1-03 就是這樣），同一筆標籤會出現兩次；不去重的話，每根斜樑都會被誤列「編號不確定」。
  - 被選到的標籤記入 `usedLabelKeys`，不重複使用。
- **`SymFromSizeTable`**：
  - 沒有標籤：列入 `noLabel`，寬度用雙線量到的值，深度用預設值（D3）。
  - 查表沒命中：列入 `tableMiss`，同樣用幾何寬度加預設深度（D1）。
  - 有標籤時，第二近的距離不到最近的 2 倍，列入 `labelAmbiguous`（D2）。
  - 表上的寬度與雙線寬度差超過 6 mm，列入 `tableDrawingMismatch`。
  - 型別一律照表上的寬×深，透過 `DwgColumnExecutor.GetOrCreate` 取得（該方法改為 `internal`），再用 `SetText` 寫入「梁號」。
- **連帶修改**：`PlaceBeamInstance` 改為回傳 `FamilyInstance`，原本的呼叫端不受影響。
- **回傳欄位**：`mode`、`numberParam`、`defaultDepthMm`、`numbersWritten`、`sizeTable`，以及四份清單。
- **驗證**：
  - R22–R26 都 build 成功，0 errors。
  - 逐行看過刪掉的程式碼，每一行都有等價的替代，沒給 CSV 時行為和原本相同。
  - 這段 C# 沒有自動測試，留到 T7 實機驗證。

### T6（2026-11-03）

- **schema**：`dwg-column-tools.ts`、`dwg-beam-tools.ts` 都加上 `sizeTableCsv`。
  - 工具說明在第一句之後補一段「尺寸表模式」。第一句沒動，所以自動產生的工具標題不變。
  - 參數說明寫進四件事：要搭配哪些參數、配對半徑、6 mm 容差、四份清單。
- **驗證**：
  - `npm run build` exit 0，build 產物 `dwg-column-tools.js:72`、`dwg-beam-tools.js:74` 都有 `sizeTableCsv`。
  - 改完後 `gen-tools-index --check` 先紅，頁面描述過期；重新產生後轉綠。
  - verify-qaqc：80 PASS／0 FAIL。
- **下一步 T7**：重新部署，部署前要先關 Revit；重開 Claude session，讓新的 schema 生效。

## 風險

- **尺寸表版面每家事務所不同**：解析器回報 `unparsedRows`，不會默默略過；沒有解析出任何規則時直接報錯，不能退回全部用幾何尺寸。
- **柱號標籤和柱的距離**：S1-03 有些超過 1200 mm（T14 matchDebug 看到 dist=1504）。延用 2000 mm 的門檻，由 D2 列出不確定的配對。
- **「其餘 G開頭」可能套錯**：例如某支樑漏了專屬列，就會被套成 60×90，這只能靠稽核的 size_mismatch 抓出來。所以 AC4 要求兩份清單的數量必須相等。
