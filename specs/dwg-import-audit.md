# Spec: DWG 翻模稽核工具（`audit_dwg_import`）

狀態：草稿（2026-10-30）· 基準分支 `sync/2026-10` @e4d0220 · 先放 fork，不提上游
方法來源：kidge-io/revit-model-compare 的幾何配對＋中心線覆蓋率（MIT，只借方法）

## 1. 問題

`create_columns_from_dwg`、`create_beams_from_dwg`、`create_grids_from_dwg` 只會回報自己算出的 `created`／`failed`／`unmatchedLabels`，沒有工具從 DWG 端獨立數一次，檢查「圖上有的東西，Revit 裡是不是都有、而且都對」。結果有兩種錯誤看不出來。一種是被靜默略過的構件：圓柱、L 形柱、單線梁、找不到標籤的梁，都會被當雜訊或略過。另一種是翻模後的錯誤：軸線名稱是照排序自動編號（`GridFromDwg.cs:73-77`），只要 DWG 的軸號跳號、有 2a，名稱就會全部錯位。

## 2. 目標／非目標

**目標**
- G1：新增唯讀 MCP 工具 `audit_dwg_import`（`readOnlyHint: true`），針對目前平面視圖中一份**連結**的 CAD，比對 DWG 原始圖元和 Revit 裡的結構柱、結構梁、網格線。
- G2：**獨立萃取器**：新寫 `bridge/python/skills/dwg_audit_worker.py`，用 ezdxf 讀原始 DXF/DWG（DWG 透過 ODA 轉），INSERT 圖塊要炸開。不得呼叫或複製 `DwgColumnExecutor`／`DwgBeamExecutor`／`GridFromDwg` 的萃取函式，否則兩邊會錯在同一處。
- G3：**比對核心放在 Python worker**（CPython，免開 Revit 就能在本機跑測試；repo 的 CI 目前不跑 Python）。C# 端只負責：取 ImportInstance 的 transform 與檔案路徑、收集 Revit 元件、轉成 JSON 交給 worker、把結果回傳。
- G4：輸出摘要 JSON 給 MCP 呼叫端，並在輸出資料夾寫 `issues.csv`。每一列帶 DXF handle、Revit ElementId，以及一個空白的 `verdict` 欄，讓人工判定是工具錯、萃取器錯，還是圖面本身的問題。

**非目標**
- 不修改模型，也不做自動修正。
- 不比對人工 Revit 模型（目前沒有基準）。
- 不驗梁深與 Z 高程，平面圖上沒有這些資訊；梁深只能透過「標籤→型別名」間接驗。
- 不支援非矩形柱的尺寸比對：會照樣列出，但只判斷有無。
- 不支援 Import（非 Link）的 CAD，因為讀不到原始檔路徑，處理方式同 `dwg-column-import.md` §4.2。

## 3. 使用者可見行為

輸入：`audit_dwg_import({ columnLayer?, beamLayer?, gridLayer?, columnTextLayer?, beamTextLayer?, gridTextLayer?, outputDir? })`。三個構件圖層至少要給一個，沒給的那一類就跳過，並在摘要中註明「未稽核」。

| 類別 | 配對法 | 判定 |
|---|---|---|
| 柱 | 中心點 ≤50mm，一對一 | 一致／位置偏差（≤50）／尺寸不符（b×h，寬深對調**另列一類**）／型別不符（柱號≠型別前綴）／缺漏（附萃取器理由：圓形、非矩形、超出 100–3000mm）／多出 |
| 梁 | 兩端點 ≤50mm（不分方向）；不過的話走平行＋重疊 ≥50% | 一致／斷點差異／型別不符（梁號≠型別前綴）／缺漏／多出；另列「DWG 單線未建」；**中心線覆蓋率**用 DWG 雙線總長當分母 |
| 軸線 | 共線（角度 <0.1°、垂距 ≤50mm） | 一致／名稱不符（DWG 軸號泡泡文字≠Grid.Name）／缺漏／多出 |

摘要每一類都一定附上分母：「DWG 萃取 N、Revit 收集 M、配對 K」。

邊界情況：
- 視圖裡沒有 CAD 連結 → 報錯。
- 沒有 ezdxf 或 ODA → 報錯並給安裝指引，**不可回傳空結果當通過**。
- 某圖層萃取到 0 個圖元 → 該類標記 `FAIL: 0 items compared`。
- 配對成功的柱，中位偏移超過 500mm → 判定為座標或單位錯位，先警示，不輸出逐筆差異。

## 4. 驗收標準

1. 用 ezdxf 產生合成 DXF，預先埋好差異：1 根圓柱、1 根 L 形柱、1 根寬深對調的柱、1 段單線梁、1 段標籤缺型別的梁、軸號跳號（1,2,4）、1 根缺漏柱。worker 的輸出要逐項等於 fixture 的 `EXPECTED`。
2. 同一份 DXF，把柱改成 INSERT 圖塊後，萃取數量不變。
3. 圖層名稱給錯（萃取 0 個）時，exit code 非 0，且摘要含 `0 items compared`。
4. 平移 +1000mm 的 fixture 會觸發錯位警示，`issues.csv` 為 0 列。
5. 單元測試要涵蓋判定表裡每一個狀態，每個狀態都有正反兩例；每個守衛至少要有一個 mutation 探針能讓測試轉紅。
6. C# 端透過 `send_code_to_revit` 以外的正式路徑註冊；`gen-tools-index.py --check` 與 `verify-qaqc.ps1` 都通過。
7. 實機：用一份真實 DWG 先跑三支翻模工具，再跑 `audit_dwg_import`。`issues.csv` 每一列都要人工填 `verdict`，並記錄「工具錯」的筆數。

## 5. 決策（2026-10-30 使用者定案）

- D1（原 Q1）：受稽核的 Revit 元件 = 該視圖所屬樓層、落在 CAD 範圍內的全部結構柱、結構梁、網格線；可選擇傳入 ElementId 清單來縮小範圍。
- D2（原 Q2）：標籤比對規則自己定義：型別名以標籤開頭，且下一個字元是非英數字或已到字串結尾，大小寫須相符。不沿用翻模工具的前綴規則。
- D3（原 Q3）：軸號泡泡 = 軸線端點 1.5m 內的 CIRCLE，取圓內的 TEXT／MTEXT；也接受圖塊屬性（ATTRIB）。
- 待補（原 Q4）：實機 DWG 路徑之後由使用者提供；在那之前，用合成 DXF 完成驗收 1–6，驗收 7 留到最後。
