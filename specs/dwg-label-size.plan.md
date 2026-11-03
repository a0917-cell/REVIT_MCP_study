# Plan：dwg-label-size

Spec：`specs/dwg-label-size.md`（決定 D1–D4）。2026-11-03。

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

- [ ] T1：`bridge/python/skills/size_table.py` — done when：AC1、AC2 在合成表上通過（depends: —）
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
- [ ] T2：`ezdxf_worker.py` 加第 3 個參數 `size_table_layer`（選填）— done when：worker 測試通過，而且兩個參數的呼叫輸出和改之前逐 byte 相同（depends: T1）
  - 給了這個參數時：
    - 每筆標籤多 `code`、`size{w,d,source}` 兩個欄位；
    - 輸出多 `ignored` 筆數，以及 `table`（解析出來的規則和沒解析成功的列）。
- [ ] T3：`MCP/Core/SharedParamHelper.cs` 加 `EnsureInstanceTextParam(doc, name, BuiltInCategory, group)` — done when：`dotnet build -c Release.R23` 0 errors（depends: —）
  - 共用參數檔：`文件\RevitMCP\RevitMCP_SharedParams.txt`，可重複使用。
  - 用 try/finally，結束時一定還原使用者原本的 `SharedParametersFilename`。
  - 參數已經存在時直接回傳；但如果它不是文字型別或不是實例參數，要報錯。
  - ⚠ 參數會永久留在專案裡。要回退得在 Revit 手動刪參數，而且不會影響已經寫入的其他參數。
- [ ] T4：柱：`sizeTableLayer` — done when：build 0 errors，回傳多出 `sizeTable`、`tableMiss`、`labelAmbiguous`、`tableDrawingMismatch`、`柱號Written` 等欄位（depends: T2、T3）
  - 標籤配對到柱。
  - 尺寸從表上取，並且依 DWG 柱輪廓的方向擺放兩個邊長。
  - 表上的尺寸和 DWG 輪廓差超過 6 mm，列進清單。
  - 再呼叫 `GetOrCreate` 取得型別，最後寫入「柱號」。
  - 處理順序依 D1、D2。
- [ ] T5：樑：`sizeTableLayer` — done when：build 0 errors，回傳欄位比照 T4，另加 `noLabel`（depends: T2、T3）
  - 新增樑專用的 `GetOrCreate`，參數名稱用 `DetectParams` 找出的 b、h。
  - 有給 `sizeTableLayer` 時，就不走 `MatchSymbolByLabel`。
  - 寫入「梁號」。
  - 處理順序依 D1、D2、D3。
  - 斜樑的第二波一併處理。
- [ ] T6：兩支工具的 TS schema 加 `sizeTableLayer` 和說明 — done when：`npm run build` 與 `gen-tools-index.py --check` 都通過（depends: —）
- [ ] T7：部署並在 S1-03 實機驗收 — done when：AC3、AC4、AC5 通過，`audit_dwg_import` 的 `size_mismatch` 數量等於 `tableDrawingMismatch` 筆數（depends: T4、T5、T6）
  - 用空白結構樣板。
  - 部署前要先關掉 Revit。
- [ ] T8：迴歸、文件、qaqc — done when：AC6 通過，verify-qaqc 0 FAIL（depends: T7）
  - 跑 worker 測試，以及合成 DXF 的冒煙測試。
  - 文件：`dwg-column-import.md`、`dwg-beam-import.md` 加「尺寸表模式」一節；`dwg-import-audit.md` §7 補註。
  - `CLAUDE.md` 的觸發詞表加上：尺寸表、柱號、梁號。

## 並行

- T1→T2 是 Python 線，T3 是 C# 線，T6 是 TS 線，三條可以並行。
- T4、T5 都要等 T2 和 T3 完成。T4、T5 改的是不同檔案，可以並行；但兩者都會用到 T3 的 helper，介面要先定案。
- T7、T8 依序做。

## 風險

- **尺寸表版面每家事務所不同**：解析器回報 `unparsedRows`，不會默默略過；沒有解析出任何規則時直接報錯，不能退回全部用幾何尺寸。
- **柱號標籤和柱的距離**：S1-03 有些超過 1200 mm（T14 matchDebug 看到 dist=1504）。延用 2000 mm 的門檻，由 D2 列出不確定的配對。
- **「其餘 G開頭」可能套錯**：例如某支樑漏了專屬列，就會被套成 60×90，這只能靠稽核的 size_mismatch 抓出來。所以 AC4 要求兩份清單的數量必須相等。
