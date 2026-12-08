# TV2 · Dataflow: hiện trạng và future work (08/12/2026)

Ghi lại để làm future work. Chưa có code mới, chưa đo gì thêm.

## 1. Vì sao chưa làm bây giờ

| Bằng chứng | Nguồn |
|---|---|
| Joern làm build xarray-4629 chậm 9,1 s → 52,1 s, JSON 84 → 218 MB, mất incremental | `tv2_l3_1_g_code_run_2026-11-09.md` |
| Cờ `narrow_with_dataflow` (B, cần Joern) chỉ thu hẹp vùng impact ở 1/23 task, F2P không đổi | `tv2_i1_dataflow_2026-12-03.md` |
| 29/37 F2P bị bỏ sót không có đường tĩnh nào (CLI, visitor, HTTP), dataflow tĩnh không cứu được | `spikes/impact_reach/diagnose.py` (03/12) |
| Recall F2P của impact 2,3% → 43,2% nhờ MAY_CALL + constructor seed + naming, không cần dataflow | I1 rerun 03/12 |

Kết luận: dataflow ưu tiên thấp. Layer 3 (Joern) vẫn tắt mặc định.

## 2. Code hiện tại có dataflow gì khi không bật Joern

Không có dataflow mức câu lệnh: không có node `Statement`, không có `CFG_NEXT`, `DATA_DEPENDS_ON`,
`CONTROL_DEPENDS_ON` (chỉ `_add_code_graph` tạo ra, khi Joern `ready`). Bật cờ B mà không có Joern thì
`_narrowed` (`graph/impact.py`) không tìm thấy câu lệnh nào, mỗi hàm bị sửa chỉ được đếm vào `dataflow_fallbacks`
và không có gì bị thu hẹp.

Những thứ gần với dataflow đang có, đều ở mức hàm và không theo thứ tự thực thi (flow-insensitive):

| Cơ chế | Code | Cần gì | Dùng ở đâu |
|---|---|---|---|
| Hàm đọc/ghi biến toàn cục và field `self.x`: `REFERENCES` rule `python.layer1.reads.v1`, `access` = read/write/read_write | `graph/variable_refs.py` (ast + symtable), `builder._add_variable_references` | TSG bật (node đích do TSG tạo) | Retrieval; impact khi bật cờ A `VGAR_IMPACT_FOLLOW_VARIABLE_READERS=1` (`READS_CHANGED_VARIABLE`, `SHARES_STATE`) |
| Đọc biến môi trường: `REFERENCES` tới `ConfigEntry` | `tsg/python.tsg` (ConfigRead), `builder._merge_tsg_facts` | TSG bật | Retrieval, G_arch |
| Giá trị trả về đi tới lời gọi chuỗi `a().b()`: `REFERENCES` `binding_kind=return_contract_hint`, confidence 0,65 | `builder._link_chain_references`, `graph/return_contracts.py` | SCIP ready | Retrieval |
| Kiểu đi từ annotation tham số tới lời gọi `param.method()`, chỉ khi tham số không bị gán lại | `builder._resolve_typed_receiver`, `unmodified_parameters` | Không | `CALLS` `binding_kind=typed_parameter` |

Giới hạn đã ghi trong `variable_refs.py`: aliasing (`x = self; x.a`) và field kế thừa không được theo.
Chưa có: def-use của biến cục bộ, đối số → tham số, dataflow giữa các hàm tổng quát.

## 3. Ứng viên thay Joern (chưa cài, chưa thử)

| Thư viện | Cung cấp | Phạm vi | Tình trạng (theo tìm kiếm web 08/12) | Phù hợp |
|---|---|---|---|---|
| beniget | def-use chains trên `ast` chuẩn | trong 1 module | 0.5.0 (11/2025), BSD, Pythran/TensorFlow dùng | Phù hợp nhất |
| GraphCodeBERT `DFG_python` | cạnh `comesFrom`/`computedFrom` trên cây tree-sitter | trong hàm, xấp xỉ | MIT, code nghiên cứu, viết cho API py-tree-sitter cũ | Không thêm runtime |
| Luật TSG mới trong `python.tsg` | def-use "có thể" trong cùng `def` | trong hàm, không theo thứ tự | dùng hạ tầng sẵn có, giữ incremental | Không thêm dependency |
| Scalpel (SMAT-Lab) | CFG, SSA, def-use, call graph, alias | cả dự án | beta, push gần nhất ~2 năm trước | Rủi ro bảo trì |
| python-graphs (Google) | CFG + dataflow theo hàm | trong hàm | archived 14/10/2024 | Chỉ làm baseline |
| Semgrep CE / Pysa / Fraunhofer cpg | taint / CPG | — | CE chỉ intraprocedural; Pysa, cpg nặng cùng hạng Joern | Không phù hợp |
| PyFlow (arXiv 2608.07026) | framework interprocedural | — | rất mới, chưa kiểm tra code và license | Đọc paper |

## 4. Hướng đề xuất khi làm

1. beniget chạy theo yêu cầu: chỉ các file/hàm trong vùng impact, lúc gọi `analyze_patch_impact`, không chạy lúc build.
2. Ghép với `CALLS` sẵn có (đối số → tham số, return → nơi gọi) để có dataflow giữa các hàm ở mức gần đúng.
3. Spike quyết định: thời gian beniget trên xarray so với Joern 52,1 s; chạy lại I1 23 task, so F2P recall
   (hiện 43,2%) và trung vị số node vùng impact (hiện 87).

Nguồn: Scalpel https://github.com/SMAT-Lab/Scalpel · python-graphs https://github.com/google-research/python-graphs ·
beniget https://pypi.org/project/beniget · GraphCodeBERT https://arxiv.org/abs/2009.08366 ·
Semgrep taint https://docs.semgrep.dev/writing-rules/data-flow/taint-mode · Pysa https://pyre-check.org/docs/pysa-basics/ ·
Fraunhofer cpg https://github.com/Fraunhofer-AISEC/cpg · PyFlow https://arxiv.org/pdf/2608.07026
