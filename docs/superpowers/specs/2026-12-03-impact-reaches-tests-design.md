# Impact và chọn test chạm tới test liên quan (hướng B), 03/12/2026

## Vì sao

I1 (03/12) cho thấy graph impact chỉ chạm 2,3% test F2P, trong khi cách chỉ dùng diff chạm 29,5%. Spike
`spikes/impact_reach/diagnose.py` (9 task, 37 F2P) tìm ra nguyên nhân:
- 6 test: đường gọi tới hàm bị sửa có, nhưng đi qua `MAY_CALL`, loại cạnh mà walk không đi theo;
- 1 test: hàm bị sửa là `__new__`, còn lời gọi `Permutation(...)` trỏ vào node Class;
- 29 test: không có đường gọi tĩnh nào (test chạy qua CLI, visitor, HTTP). Cách chỉ dùng diff thấy chúng nhờ tên file
  `test_<module>.py`.

Ngưỡng confidence, số hop và trần node **không** phải nguyên nhân. Demo bị ảnh hưởng: `run_relevant_tests` báo NOT_RUN
4/5 lần trên CineHub. Mục tiêu đề tài là bug nhiều file, nên agent cần biết test nào kiểm phần code đã sửa.

## Mục tiêu

Áp dụng ở cả hai chỗ chọn test:
- `compute_impact` (`graph/impact.py`), dùng bởi tool `analyze_patch_impact` và I1;
- `select_related_tests` (`graph/test_selection.py`), dùng bởi `get_related_tests` và `run_relevant_tests` (qua
  `repair/patch_evidence.run_patch_tests`).

Ba thay đổi:
1. **Đi theo `MAY_CALL`**: caller nối qua `MAY_CALL` được tính là caller, với confidence của cạnh đó (≤ 0,5).
2. **Constructor**: khi node bị sửa là `__init__` hoặc `__new__`, caller của class chứa nó cũng là caller của nó.
3. **Test theo tên file**: test nằm trong file `test_<stem>.py` hoặc `<stem>_test.py`, với `<stem>` là tên của một
   file nguồn bị sửa (đúng quy ước của `diff_only_tests` hiện có), được thêm vào kèm quan hệ riêng.

## Không làm

- Không thêm cạnh mới vào graph và không đổi builder hay schema graph, để graph hash, golden file và incremental giữ
  nguyên. Các thay đổi chỉ nằm ở phía đọc graph.
- Không thêm cờ bật/tắt. So sánh trước và sau bằng kết quả I1 baseline đã lưu (`~/rt1/results/i1/baseline`).
- Không đổi `min_confidence`, `max_hops` hay `max_nodes`.
- Không đổi 29 test "không có đường gọi tĩnh" thành có đường gọi. Chúng chỉ vào được vùng nhờ tên file, và kết quả
  ghi rõ điều đó.

## Thiết kế

### Hàm dùng chung
Chuyển `diff_only_tests` từ `evaluation/gold_impact.py` sang `graph/test_selection.py` thành
`tests_named_for(changed_paths, test_nodes) -> list[str]`. Kết quả có thứ tự: trước hết là test có một CallSite nhắc
tới tên của symbol bị sửa (tên CallSite bằng tên đó hoặc kết thúc bằng `.<tên>`), sau đó là các test còn lại; trong
mỗi nhóm sắp theo `(path, qualified_name)`. Hàm `diff_only_tests` của I1 giữ nguyên hành vi (gọi hàm mới, trả về
tập hợp), để cột "Chỉ dùng diff" của I1 không đổi.

### `compute_impact`
- Đặt `MAY_CALL` vào `incoming[...]['CALLS']` **không xét `min_confidence`**. Lý do: MAY_CALL luôn ≤ 0,5 nên ngưỡng
  0,6 sẽ loại hết. Mục ghi `relation: 'MAY_CALL'` khi caller chỉ tới được qua MAY_CALL.
- Seed là `__init__`/`__new__`: `callers(seed)` gộp thêm `callers(class chứa nó)`, quan hệ `CALLS`.
- Sau walk và sau SHARES_STATE: thêm các test từ `tests_named_for` chưa có trong vùng, `relation: 'NAMED_TEST'`,
  `hops: 1`, `via` = node Module của file nguồn bị sửa. Vẫn tôn trọng `max_nodes`: hết chỗ thì `PARTIAL`. Thêm sau
  cùng để test theo tên không chiếm chỗ của node tới được qua lời gọi.
- `ImpactRelation` thêm `'MAY_CALL'` và `'NAMED_TEST'`. `traversed` liệt kê cả hai.
- `unsupported` giữ nguyên (`REFERENCES`, `UNRESOLVED_CALL_SITES`).

### `select_related_tests`
- `reverse_calls` gộp thêm cạnh `MAY_CALL` (caller không phải Test), confidence của cạnh.
- Symbol là `__init__`/`__new__`: thêm class chứa nó vào `targets`.
- Sau walk: thêm test từ `tests_named_for(changed_paths, ...)` chưa có, `reason: 'naming_convention'`,
  `distance: 1`, `confidence` 0,5 nếu test nhắc tên symbol bị sửa, 0,3 nếu không. Thứ tự sắp hiện có
  (distance, −confidence, selector) và `limit` vẫn áp dụng.
- Với một test, mỗi lời gọi tới hàm bị sửa vẫn được ưu tiên hơn lý do theo tên, vì có confidence cao hơn ở cùng
  distance.

## Kiểm thử (viết test trước)

`tests/test_impact.py` và `tests/test_test_selection.py` (hoặc file test hiện có của hai module), trên graph nhỏ dựng
từ fixture:
1. Test → hàm A → (MAY_CALL) → hàm bị sửa B: test có trong vùng impact, chuỗi có `relation 'MAY_CALL'`.
2. Sửa `C.__new__`, test gọi `C(...)`: test có trong vùng (cả hai hàm).
3. Sửa `pkg/foo.py`, test trong `tests/test_foo.py` không gọi gì của foo: có trong vùng với `NAMED_TEST` /
   `naming_convention`. Test trong `tests/test_bar.py` thì không.
4. Test có cả lời gọi và trùng tên: chỉ xuất hiện một lần, với quan hệ lời gọi.
5. `max_nodes` nhỏ: test theo tên bị cắt trước node tới được qua lời gọi, status `PARTIAL`.
6. Test theo tên nhắc tên symbol bị sửa được xếp trước test không nhắc.
7. Cột "Chỉ dùng diff" của I1 không đổi (test hiện có của `diff_only_tests` vẫn pass).
8. Cả suite hiện có pass.

## Đo sau khi làm

Bạn chạy lại I1 baseline (`spikes/i1_dataflow/run_i1.sh baseline`, thư mục OUT mới). So với I1 03/12:
- recall F2P của graph impact (kỳ vọng ≥ 29,5% của cách chỉ dùng diff);
- trung vị số node và số test trong vùng (đo mức vùng phình ra);
- số task `PARTIAL`.
Trên CineHub, chạy lại một lượt OpenCode để xem `run_relevant_tests` còn NOT_RUN không. Việc này không bắt buộc.

## Rủi ro

- MAY_CALL của các tên chung (`get`, `update`) có thể kéo nhiều caller vào vùng. Tín hiệu theo dõi là số node trung
  vị và số task PARTIAL trong lần đo lại. Nếu vùng phình mạnh, giới hạn MAY_CALL chỉ ở hop cuối (để tới test).
- File test lớn (xarray `test_dataset.py` có khoảng 570 test) sẽ chiếm hết `max_nodes`/`limit`. Sắp xếp theo việc
  nhắc tên giúp test liên quan đứng trước.
- `tests_named_for` chỉ theo quy ước pytest. Repo đặt test theo kiểu khác (django: `tests/<app>/tests.py`) sẽ không
  khớp. Chấp nhận, ghi trong báo cáo.
