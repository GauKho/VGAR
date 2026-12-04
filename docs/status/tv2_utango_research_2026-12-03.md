# Tách commit lẫn lộn (tangled commit): UTango và các cách không dùng mô hình học — tóm tắt nghiên cứu (03/12/2026)

Mục đích: làm căn cứ cho spec L4-3 (proposal §7.3 bước [2] "UTango-style clustering / dependency + textual
coherence"). Chế độ `deep-research quick`. Mỗi dòng ghi rõ mức kiểm chứng:
- **[đã đọc bài]**: lấy từ chính bài báo;
- **[trang thông tin]**: lấy từ trang hội nghị, kho lưu trữ của trường, hoặc README, không phải từ bài báo;
- **[chưa kiểm]**: chưa đối chiếu được với nguồn.

Có dùng công cụ AI để tìm và đọc tài liệu.

## 1. Câu hỏi

1. UTango phát hiện và tách commit lẫn lộn bằng cách nào?
2. Có những cách tách nào **không cần học** (dựa trên phụ thuộc và độ gần về chữ)?
3. Các cách đó được đánh giá thế nào?
4. Với Python và không dùng GNN, thiết kế nào làm được trong pipeline GraphDiff?

## 2. UTango (Li, Wang, Nguyen — ESEC/FSE 2022, tr. 221–232, DOI 10.1145/3540250.3549171)

- **Cách làm** [trang thông tin: bản ghi NJIT, README]:
  - một mô hình biểu diễn thay đổi code bằng đồ thị, có xét ngữ cảnh: "integrates program dependencies and the surrounding contexts of the changes", và "contexts and cloned code are also explicitly represented";
  - nhúng các thay đổi bằng graph convolution;
  - gom cụm bằng "agglomerative clustering ... into a supervised-learning clustering model ... via trainable parameters and a loss function".
- **Dữ liệu** [trang thông tin]: C# có 1 612 commit lẫn lộn; Java khoảng 14 nghìn. Kết quả báo theo **accuracy**: cao hơn 28,6–462,5% (C#) và 13,3–100% (Java) so với các cách trước.
- **Công cụ** [trang thông tin: README `atommit/utango`]:
  - chỉ có dữ liệu đã tiền xử lý (`torch_geometric` `Data`) và lệnh train/test;
  - **không có parser** tạo đồ thị từ mã nguồn;
  - chỉ hỗ trợ C# và Java;
  - repo đã lưu trữ (archived), là fork của `Commit-Untangling/commit-untangling`.
- **Chưa kiểm**:
  - bài báo tạo commit lẫn lộn bằng cách nào;
  - định nghĩa chính xác của accuracy và số tuyệt đối;
  - kiến trúc mạng.

  Lý do: link PDF trên trang NJIT trả 404, và bản ghi NJIT ghi "not available here". Trang chương trình ESEC/FSE 2022
  liệt kê một danh sách tác giả khác cho cùng tiêu đề; bản ghi NJIT và bản ghi DOI ghi Li, Wang, Nguyen.
- **Hệ quả cho dự án**:
  - Dùng UTango thật nghĩa là phải viết parser Python sinh đồ thị đúng định dạng của nó, có dữ liệu Python đã gán nhãn để huấn luyện, và chạy GNN.
  - Proposal đã bỏ GNN khỏi phần lõi (§0 điểm 2, §16).
  - §7.3 chỉ yêu cầu "UTango-style clustering / dependency + textual coherence", nên một cách gom cụm không học vẫn đúng yêu cầu.

## 3. Các cách không học (hoặc học rất ít)

| Bài | Đơn vị | Tín hiệu quan hệ | Cách gom | Đánh giá | Mức kiểm |
|---|---|---|---|---|---|
| **Herzig & Zeller, MSR 2013, tr. 121–130** "The Impact of Tangled Code Changes" | "change operation": thêm/xoá định nghĩa hoặc lời gọi method, gắn với file + dòng; rename/move coi như xoá + thêm | 5 "confidence voter", mỗi cái trả giá trị trong [0, 1]: **FileDistance** (số dòng giữa hai thay đổi / độ dài file, chỉ khi cùng file), **PackageDistance** (số đoạn tên package khác nhau, chỉ khi khác file), **CallGraph** (đường ngắn nhất trên call graph, trọng số cạnh = 1 / số lời gọi), **ChangeCouplings** (Zimmermann: hai file hay được sửa cùng nhau), **DataDependency** (1 nếu cùng đọc/ghi một biến, phân tích intra-procedural) | Bắt đầu mỗi thay đổi một nhóm, lặp lại việc gộp hai nhóm có confidence cao nhất. Confidence giữa hai nhóm = **max** confidence giữa các cặp thay đổi. Dừng khi đạt số nhóm cho trước (trong bài: lấy số nhóm thật) **hoặc** khi không ô nào vượt ngưỡng | **Commit lẫn lộn nhân tạo** gộp từ các commit "atomic" đã gán nhãn tay, theo 3 cách: package gần nhau; co-change; commit liên tiếp của cùng tác giả. Chỉ gộp commit cách nhau ≤ 14 ngày; mỗi commit nhân tạo gộp 2–4 commit. **Precision** = số thay đổi vào đúng nhóm / tổng. Kết quả: trung bình **0,79** (gộp 2) đến **0,58** (gộp 4). 6–15% commit sửa issue là commit lẫn lộn; 5 dự án Java | [đã đọc bài] (trích từ PDF). Cách gộp điểm của 5 voter thành một số: chưa tìm thấy trong đoạn trích được |
| **Barnett, Bird, Brunet, Lahiri, ICSE 2015, tr. 134–144** "Helping developers help themselves: automatic decomposition of code review changesets" (ClusterChanges) | thay đổi trong changeset review | quan hệ định nghĩa–sử dụng (chi tiết: [chưa kiểm]) | phân hoạch tự động | 1 000 changeset của Microsoft Office 2013 + nghiên cứu người dùng; công cụ không công khai | [trang thông tin] |
| **Dias, Bacchelli, Gousios, Cassou, Ducasse, SANER 2015, tr. 341–350** "Untangling Fine-Grained Code Changes" (EpiceaUntangler) | thay đổi chi tiết ghi từ IDE (Pharo) | 3 đặc trưng quan trọng nhất: khoảng thời gian giữa hai thay đổi, số thay đổi khác nằm giữa, có cùng class không | gom cụm có dùng một bộ phân loại huấn luyện nhẹ (200 thay đổi đã gom tay là đủ) | 7 lập trình viên trong 2 tuần; trung vị 91%, trung bình 75% | [trang thông tin: tóm tắt arXiv] |
| **Pârțachi, Dash, Allamanis, Barr, ESEC/FSE 2020** "Flexeme: Untangling Commits Using Lexical Flows" | dòng/lệnh trong đồ thị nhiều phiên bản δ-NFG (phụ thuộc chương trình + **luồng tên định danh**, "name flows") | độ giống của lân cận trên đồ thị (Weisfeiler–Lehman graph kernel) | agglomerative clustering | C#; accuracy 0,81, nhanh hơn cách tốt nhất trước đó khoảng 32 lần | [trang thông tin] |
| **Shen et al., ESEC/FSE 2021** "SmartCommit: A Graph-Based Interactive Assistant for Activity-Oriented Commits" | hunk của diff | đồ thị quan hệ giữa các hunk (loại cạnh: [chưa kiểm]) | phân hoạch đồ thị, có thể kết hợp ý kiến lập trình viên | trung vị accuracy 71–84% khi tự động hoàn toàn; khảo sát thực tế 83 kỹ sư | [trang thông tin] |
| **Kirinuki, Higo, Hotta, Kusumoto, ICPC 2014, tr. 262–265** "Hey! Are you committing tangled changes?" | — | — | — | — | Chỉ kiểm thông tin xuất bản; nội dung [chưa kiểm] |

Python: chưa thấy bộ benchmark tách commit nào cho Python. HaPy-Bug (793 commit Python sửa lỗi, gán nhãn theo dòng) là
bộ gần nhất, nhưng không phải benchmark tách commit [trang thông tin; chưa đọc bài].

## 4. Tổng hợp

- **Điểm chung của cả nhóm (WHY):** commit lẫn lộn làm dữ liệu khai thác lịch sử bị nhiễu. Herzig & Zeller đo được tác động lên mô hình đếm lỗi: chênh 6–50% ở nhóm file "nhiều lỗi nhất".
- **Hai hướng làm (HOW):**
  - (a) đo khoảng cách hoặc độ liên quan giữa từng cặp thay đổi bằng phụ thuộc tĩnh (call graph, phụ thuộc dữ liệu), vị trí (cùng file, gần dòng, gần package), lịch sử (co-change) và chữ (luồng tên);
  - (b) gom cụm agglomerative hoặc phân hoạch đồ thị.
  - UTango và Flexeme học hoặc dùng kernel cho bước (a); Herzig & Zeller dùng voter cố định.
- **Cách đánh giá chuẩn của nhóm (WHAT):**
  - gộp các commit atomic thành commit lẫn lộn nhân tạo, theo quy tắc gần giống thực tế (cùng tác giả, liên tiếp, package gần, co-change), rồi đo tỉ lệ thay đổi vào đúng nhóm;
  - kết quả giảm rõ khi số commit gộp tăng.
- **Khoảng trống:** chưa có cách nào cho Python, và chưa có benchmark Python.

## 5. Hệ quả cho thiết kế L4-3 (chi tiết trong spec)

- Dùng khung của **Herzig & Zeller**: voter theo cặp + gộp nhóm theo max + dừng bằng ngưỡng (vì commit thật không cho biết số nhóm). Đây là bản gần nhất với "dependency + textual coherence" mà không cần học.
- Các voter lấy từ graph sẵn có:
  - **CallGraph** ← cạnh `CALLS`/`MAY_CALL` của snapshot;
  - **DataDependency** ← cạnh `REFERENCES` / đọc biến (TSG);
  - **FileDistance** / **PackageDistance** ← đường dẫn và số dòng;
  - **ChangeCouplings** ← cửa sổ lịch sử mà GraphDiff đã đọc;
  - **TextualCoherence** ← identifier dùng chung (thay cho "lexical flows" của Flexeme).
- Đánh giá bằng **commit lẫn lộn nhân tạo** theo 3 cách gộp của Herzig & Zeller, trên các repo Python có lịch sử. Không cần nhãn tay.

## 6. Giới hạn của bản tóm tắt

- Chưa đọc được toàn văn UTango, Flexeme, SmartCommit, ClusterChanges và Kirinuki.
- Bài Herzig & Zeller được trích text bằng một script tự viết (ký tự đặc biệt bị lỗi, ví dụ "fi" → "002"). Cách gộp điểm của 5 voter chưa tìm thấy trong đoạn trích được.

## Nguồn

- [UTANGO — ESEC/FSE 2022 program](https://2022.esec-fse.org/details/fse-2022-research-papers/93/UTANGO-Untangling-Commits-with-Context-Aware-Graph-Based-Code-Change-Clustering-Le)
- [UTANGO — NJIT Digital Commons](https://digitalcommons.njit.edu/fac_pubs/2517)
- [UTango repository (README)](https://github.com/atommit/utango)
- [Herzig & Zeller 2013 — PDF](https://www.st.cs.uni-saarland.de/publications/files/herzig-msr-2013.pdf), [DBLP](https://dblp.dagstuhl.de/rec/conf/msr/HerzigZ13.html)
- [Barnett et al. 2015 — Microsoft Research](https://www.microsoft.com/en-us/research/publication/helping-developers-help-themselves-automatic-decomposition-of-code-review-changesets/)
- [Dias et al. 2015 — arXiv 1502.06757](https://arxiv.org/abs/1502.06757v1)
- [Flexeme — ESEC/FSE 2020 program](https://2020.esec-fse.org/details/fse-2020-papers/27/Flexeme-Untangling-Commits-Using-Lexical-Flows), [author PDF](https://pppi.github.io/papers/untangle.pdf)
- [SmartCommit — ESEC/FSE 2021 program](https://2021.esec-fse.org/details/fse-2021-papers/20/SmartCommit-A-Graph-Based-Interactive-Assistant-for-Activity-Oriented-Commits)
- [Kirinuki et al. 2014 — DBLP](https://dblp.uni-trier.de/rec/conf/iwpc/KirinukiHHK14.html)
- [HaPy-Bug — arXiv 2504.04810](https://export.arxiv.org/pdf/2504.04810)
