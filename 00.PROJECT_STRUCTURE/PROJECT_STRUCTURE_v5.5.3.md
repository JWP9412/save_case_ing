# 프로젝트 구조 (Project Structure) - v5.5.3

## Root Directory

- **`config.py`**: `APP_VERSION = "5.5.3"`.

## services/

- **`google_sheets.py`**: `update_main_remark` — 메인 시트 비고 기록 후 문구 문자열 반환.
- **`process_controller/result_handler.py`**: 신규 성공 시 시트 비고 + GUI 비고 동기화.

## gui/

- **`utils/history_ui.py`**: `update_case_remark_display` — `case_list` 비고 + `case_info_text_widgets[...][2]` Text 갱신.
- **`app_controller.py`**: `update_case_remark_display` 위임.

## 문서

- `00.CHANGELOG/CHANGELOG_v5.5.3.md`
- `00.README/README_v5.5.3.md`
- `00.PROJECT_STRUCTURE/PROJECT_STRUCTURE_v5.5.3.md`

## 트리 형식 (요약)

```
case-ing/
├── config.py                              # 5.5.3
├── services/google_sheets.py              # update_main_remark → remark_text
├── services/process_controller/result_handler.py
└── gui/utils/history_ui.py                # update_case_remark_display
```
