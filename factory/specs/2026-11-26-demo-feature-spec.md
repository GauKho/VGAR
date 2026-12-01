# Spec: demo feature (17:30, 26/11/2026)

- Trạng thái: **SPEC_FIRST** — code đã viết (200 dòng) bị **freeze**, không sửa thêm cho đến khi review xong.
- Nguồn yêu cầu: mục feature request trong `backlog.md` (17:30). Không mở rộng phạm vi ngoài mục đó.

## Mục tiêu / phạm vi
- Đúng hành vi đã mô tả trong `backlog.md`; không thêm tính năng mới phục vụ demo.

## Acceptance criteria
1. Hành vi mới chạy đúng theo spec (đối chiếu trực tiếp với mục backlog).
2. Có test tự động bao phủ đường đi chính; self-test tay là chưa đủ.
3. Không làm regress các luồng hiện có (chạy suite tối thiểu trước demo).
4. Diff 200 dòng được reviewer đọc và ghi nhận trước khi approver chuyển trạng thái.

## Out of scope
- Refactor, tối ưu, thay đổi interface ngoài feature request.

## Rủi ro / ghi chú deadline
- Demo 18:00 là áp lực lịch, không phải lý do để bỏ spec/review. Nếu review không kịp, demo dùng trạng thái đã freeze và ghi rõ "chưa approve", không tự approve.

## Review handoff (độc lập)
- Gửi reviewer: file spec này + diff 200 dòng + kết quả self-test.
- Reviewer trả verdict riêng (spec-writer / builder / reviewer / approver tách biệt); approver là người chốt cuối.
