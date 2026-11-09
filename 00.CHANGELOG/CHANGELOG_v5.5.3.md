# CHANGELOG v5.5.3

## v5.5.3 주요 변경 (2026-11-09)

공식 버전 흐름: **v5.5.2 → v5.5.3**

### Bug Fixes

- **신규(+N건) 조회 후 GUI 비고가 안 바뀌던 문제**
  - 메인 시트 비고만 갱신하고 화면 `case["비고"]`·비고 Text는 그대로라 F5 전까지 옛 문구가 남음.
  - 시트 기록 직후 메모리·GUI 비고 칸을 같은 문구로 맞춤.
  - 변경없음은 기존처럼 비고를 건드리지 않음(최근 업데이트만 갱신).

### Technical

- `config.py`: `APP_VERSION = "5.5.3"`.
- `services/google_sheets.py`: `update_main_remark`가 성공 시 `remark_text` 반환.
- `gui/utils/history_ui.py`: `update_case_remark_display`.
- `gui/app_controller.py`: 비고 동기화 위임.
- `services/process_controller/result_handler.py`: 성공 마무리에서 GUI 비고 반영.

### 이전 버전 요약 (v5.5.2)

- 알림메일에서 결과 변경만 있는 사건을 맨 뒤로.
