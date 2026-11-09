#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
App Controller (AppController)
==========================

Role: Main controller that assembles ProcessController, panels, and utilities,
and mediates user input.
"""
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import customtkinter as ctk
import gspread
import json
import threading
import queue
import time
import subprocess
import os
import glob
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import config
from config import (
    COL_WIDTHS,
    COL_NAMES,
    DEFAULT_COL_ORDER,
    COLUMN_ORDER_FILE,
    HEADER_IMAGE_PATH,
    HEADER_BG_COLOR,
)

from services.google_sheets import GoogleSheetsService
from services.puppeteer import PuppeteerService
from services.process_controller import ProcessController
from services.history_manager import HistoryManager
from services.logger_service import setup_logger, register_gui_handler, get_logger
from services.search_manager import find_match_indices
from services import theme_manager as theme_manager_module
from services import update_history as update_history_service
from services import google_oauth

import sys

# Add project root to sys.path for gui/ modules
_gui_dir = os.path.dirname(os.path.abspath(__file__))
_root = os.path.dirname(_gui_dir)
if _root and _root not in sys.path:
    sys.path.insert(0, _root)

from gui.dialogs.captcha_dialog import CaptchaInputDialog
from gui.dialogs.settings_dialog import SettingsDialog
from gui.dialogs.find_dialog import FindDialog
from gui.dialogs.sheet_viewer_dialog import SheetViewerDialog
from gui.dialogs.case_list_manage_dialog import CaseListManageDialog
from gui.dialogs.general_info_dialog import GeneralInfoDialog
from gui.panels import (
    HeaderPanel,
    ControlPanel,
    ProgressPanel,
    CaseListPanel,
)
from gui.utils.search_ui import SearchUI
from gui.utils import window_lifecycle as window_lifecycle_module
from gui.utils import window_bootstrap as window_bootstrap_module
from gui.utils import bind_utils as bind_utils_module
from gui.utils import case_list_columns as case_list_columns_module
from gui.utils import google_sheet_ui as sheet_loader_module
from gui.utils import ui_queue_manager as ui_queue_manager_module
from gui.utils import captcha_ui as captcha_ui_module
from gui.utils import selection_manager as selection_manager_module
from gui.utils import email_ui as email_ui_module
from gui.utils import case_list_builder as case_list_builder_module
from gui.utils import history_ui as history_ui_module
from gui.utils import column_resizer as column_resizer_module
from gui.utils import batch_actions as batch_actions_module

try:
    from tksheet import Sheet
    TKSHEET_AVAILABLE = True
except ImportError:
    TKSHEET_AVAILABLE = False
    Sheet = None


class AppController:
    """
    Main controller for batch processing app.
    """

    def __init__(self):
        """Initialize controller. GUI window is created in create_window()."""
        self.root = None
        self.case_list = []
        self.selected_cases = []
        self.processing = False
        self.progress_var = None
        self.status_text = None
        self.case_checkboxes = {}
        self.header_select_all_var = None
        self.processing_thread = None
        # 캡차 제출 배치 스레드 중복 실행 방지 플래그
        self._captcha_batch_running = False

        self._ui_updating = False
        self._extra_width_last_col = 0
        self.ui_queue = queue.Queue()
        self._file_lock = threading.Lock()

        self.browser_ws_urls = {}
        self.browser_processes = {}

        # 기본 정렬: 최근 업데이트 열(내부 인덱스 9)
        self.sort_column_index = 9
        self.sort_reverse = False
        self._resize_col = None
        self._resize_start_x = None
        self._resize_start_width = None
        self._resize_current_width = None
        self.resize_guide_line = None
        self.col_order = list(DEFAULT_COL_ORDER)
        self.col_widths = list(COL_WIDTHS)
        self._tksheet_warned = False

        self.max_parallel = None
        self.max_retry = None
        self.retry_delay = None
        self._appearance_mode = "Dark"
        self._theme_index = 1
        self._last_search_query = ""
        self._current_search_index = 0

        # 배치 특수 모드 플래그 (중복제거 / 재수집 / 기간조회 / 시트대조)
        self.is_dedup_mode = False
        self.is_reset_mode = False
        self.is_period_mode = False
        self.is_compare_mode = False
        self.period_range = None
        self.period_results = {}
        self.compare_results = {}
        # 자동 실행(--auto)이 갱신한 이력 파일 감지용
        self._history_mtime_snapshot = None

    def get_theme_color(self, key):
        """Return theme color or font. Delegated to theme_manager."""
        return theme_manager_module.get_theme_color(key, self._theme_index)

    def _load_theme_setting(self):
        """Load theme setting. Delegated to theme_manager."""
        return theme_manager_module.load_theme_setting()

    def _save_theme_setting(self, mode):
        """Save theme setting. Delegated to theme_manager."""
        theme_manager_module.save_theme_setting(mode)

    def _apply_theme(self, mode):
        """Apply theme. Delegated to theme_manager."""
        self._appearance_mode = mode
        self._theme_index = theme_manager_module.apply_theme(mode)

    def on_closing(self):
        """Handle window closing. Delegated to window_lifecycle."""
        window_lifecycle_module.handle_window_closing(self)

    def create_window(self):
        """Create main window. Delegated to window_bootstrap after theme application."""
        saved_theme = self._load_theme_setting()
        self._apply_theme(saved_theme)
        root = window_bootstrap_module.create_root_and_services(self)
        # EasyOCR 모델을 GUI 조작 중에 미리 로드 (첫 사건 19초 대기 제거)
        try:
            from services import captcha_ocr_service as captcha_ocr_service_module

            captcha_ocr_service_module.warmup_easyocr_async()
        except Exception:
            pass
        # 프로필 캐시·스크린샷 정리 (앱 시작 1회)
        try:
            from services import profile_maintenance as profile_maintenance_module

            profile_maintenance_module.prune_on_app_start(self.log_message)
        except Exception:
            pass
        # 가용 메모리 대비 프로필 수 경고
        try:
            self._warn_if_profile_count_heavy()
        except Exception:
            pass
        return root

    def _warn_if_profile_count_heavy(self):
        """가용 메모리로 Chrome N개를 감당하기 어려우면 경고 로그만 남깁니다."""
        import psutil

        profile_count = int(getattr(config, "PROFILE_COUNT", 4) or 4)
        estimate = int(getattr(config, "CHROME_MEM_ESTIMATE_MB", 450) or 450)
        available_mb = psutil.virtual_memory().available / (1024 * 1024)
        capacity = max(1, int((available_mb * 0.6) / max(estimate, 1)))
        if profile_count > capacity:
            self.log_message(
                f"⚠️ 가용 메모리 {available_mb/1024:.1f}GB — 현재 프로필 수 {profile_count}는 "
                f"부담될 수 있습니다. 설정에서 {capacity}개 이하로 낮추는 것을 권장합니다."
            )

    def create_header(self, parent):
        """Create header. Delegated to HeaderPanel."""
        return HeaderPanel.create(parent, self)

    def create_control_panel(self, parent):
        """Create control panel. Delegated to ControlPanel."""
        frame = ControlPanel.create(parent, self)
        self.root.after(100, self.update_email_btn_text)
        self.root.after(2000, self._poll_external_history_updates)
        return frame

    def _history_files_mtime(self):
        """update_history / status_history / unsent_emails 의 최신 mtime."""
        paths = [
            config.path_from_base(config.UPDATE_HISTORY_FILE),
            config.path_from_base(getattr(config, "STATUS_HISTORY_FILE", "data/status_history.json")),
            config.path_from_base(config.UNSENT_EMAILS_FILE),
        ]
        mt = 0.0
        for p in paths:
            try:
                if os.path.isfile(p):
                    mt = max(mt, os.path.getmtime(p))
            except Exception:
                pass
        return mt

    def _poll_external_history_updates(self):
        """
        자동 실행(--auto)이 같은 데이터 파일을 갱신했는지 주기적으로 확인합니다.
        발견 시 상태바에 안내만 남기고, 강제 새로고침은 하지 않습니다.
        """
        try:
            mt = self._history_files_mtime()
            if self._history_mtime_snapshot is None:
                self._history_mtime_snapshot = mt
            elif mt > (self._history_mtime_snapshot or 0) + 0.5:
                self._history_mtime_snapshot = mt
                if not self.processing:
                    self.log_message(
                        "자동 실행 기록이 갱신된 것 같습니다. 반영하려면 새로고침(F5)을 누르세요."
                    )
                    try:
                        if hasattr(self, "status_text") and self.status_text:
                            self.status_text.configure(
                                text="자동 실행 기록 갱신됨 - 새로고침(F5)"
                            )
                    except Exception:
                        pass
        except Exception:
            pass
        if self.root and self.root.winfo_exists():
            self.root.after(5000, self._poll_external_history_updates)

    def _set_control_btn_state(self, btn, enabled):
        """Set control button state. Delegated to ControlPanel."""
        ControlPanel.set_control_btn_state(self, btn, enabled)

    def _open_settings_dialog(self):
        """Open settings dialog."""
        dlg = SettingsDialog(
            self.root,
            app=self,
            on_save_callback=lambda: self.log_message("설정을 적용했습니다."),
        )
        dlg.focus_set()

    def ensure_google_linked_on_startup(self):
        """
        (레거시 이름 유지) 시작 시 강제 연동 팝업은 더 이상 띄우지 않습니다.
        미연동이면 로그만 남기고, 실제 안내는 maybe_show_first_run_guide()가 담당합니다.
        """
        mode = str(getattr(config, "GOOGLE_AUTH_MODE", "oauth")).strip().lower()
        if mode != "oauth":
            return
        if google_oauth.has_valid_token():
            return
        self.log_message(
            "ℹ️ Google 미연동 상태입니다. 필요하면 「첫 실행 설정 가이드」 또는 설정에서 연동하세요."
        )

    def maybe_show_first_run_guide(self):
        """
        세팅이 미완료이고 SHOW_FIRST_RUN_GUIDE=1 일 때만 첫 실행 가이드 창을 띄웁니다.
        이미 세팅된 사용자(토큰+시트)에게는 아무 창도 뜨지 않습니다.
        """
        try:
            if not google_oauth.should_show_first_run_guide():
                return
            from gui.dialogs.first_run_dialog import FirstRunDialog

            dlg = FirstRunDialog(self.root, app=self)
            dlg.focus_set()
        except Exception as e:
            self.log_message(f"⚠️ 첫 실행 가이드 표시 실패: {e}")

    def open_first_run_guide(self):
        """설정 창 등에서 수동으로 첫 실행 가이드를 엽니다."""
        from gui.dialogs.first_run_dialog import FirstRunDialog

        dlg = FirstRunDialog(self.root, app=self)
        dlg.focus_set()

    def _sync_spin(self, entry_widget, int_var, low, high):
        """
        Entry 값을 IntVar에 맞추고 [low, high]로 클램프합니다.
        (설정 창·기타 숫자 입력에서 재사용 가능)
        """
        try:
            val = int(entry_widget.get().strip())
            val = max(low, min(high, val))
            int_var.set(val)
            entry_widget.delete(0, tk.END)
            entry_widget.insert(0, str(val))
        except (ValueError, tk.TclError):
            entry_widget.delete(0, tk.END)
            entry_widget.insert(0, str(int_var.get()))

    def create_case_list_panel(self, parent):
        """Create case list panel. Delegated to CaseListPanel."""
        frame = CaseListPanel.create(parent, self)
        self._search_ui = SearchUI(self)
        return frame

    def _clear_find_highlights(self):
        if getattr(self, "_search_ui", None):
            self._search_ui.clear_find_highlights()

    def _apply_find_highlight(self, row_index, q):
        if getattr(self, "_search_ui", None):
            self._search_ui.apply_find_highlight(row_index, q)

    def _scroll_to_row_and_highlight(self, row_index, query):
        if getattr(self, "_search_ui", None):
            self._search_ui.scroll_to_row_and_highlight(row_index, query)

    def update_search_count(self):
        """Update search count label. Delegated to search_ui."""
        if getattr(self, "_search_ui", None):
            self._search_ui.update_search_count()

    def perform_search(self, query=None, direction="next"):
        """Perform search. Delegated to search_ui."""
        if getattr(self, "_search_ui", None):
            self._search_ui.perform_search(query=query, direction=direction)

    def _bind_mousewheel_recursive(self, widget, handler):
        """Bind mousewheel handler recursively. Delegated to bind_utils."""
        bind_utils_module.bind_mousewheel_recursive(widget, handler)

    def _bind_mousewheel_to_case_list(self):
        """Bind mousewheel to case list. Delegated to bind_utils."""
        if not hasattr(self, "_case_list_mousewheel_handler") or not hasattr(
            self, "case_list_frame"
        ):
            return
        bind_utils_module.bind_mousewheel_to_case_list(
            self.case_list_frame, self._case_list_mousewheel_handler
        )

    def _open_column_order_dialog(self):
        """Open column order dialog. Delegated to case_list_columns."""
        case_list_columns_module.open_column_order_dialog(self)

    def _open_case_list_manage_dialog(self):
        """Open case list manage dialog (add/edit/delete/hide/unhide)."""
        if (
            getattr(self, "_case_list_manage_dialog", None) is not None
            and self._case_list_manage_dialog.winfo_exists()
        ):
            self._case_list_manage_dialog.focus_set()
            return
        # 주니어: 생성 중 예외가 나도 메인 앱은 살아 있게 try/except로 감쌉니다.
        try:
            self._case_list_manage_dialog = CaseListManageDialog(self.root, self)
            self._case_list_manage_dialog.focus_set()
        except Exception as e:
            import traceback

            self.log_message(f"사건목록 관리 창 열기 실패: {e}")
            self.log_message(traceback.format_exc())
            dlg = getattr(self, "_case_list_manage_dialog", None)
            if dlg is not None:
                try:
                    if dlg.winfo_exists():
                        dlg.destroy()
                except Exception:
                    pass
                self._case_list_manage_dialog = None
            messagebox.showerror(
                "오류",
                "사건목록 관리 창을 열지 못했습니다.\n자세한 내용은 로그를 확인하세요.",
                parent=getattr(self, "root", None),
            )

    def _open_find_dialog(self, event=None):
        """Open find dialog."""
        if (
            getattr(self, "_find_dialog", None) is not None
            and self._find_dialog.winfo_exists()
        ):
            self._find_dialog.focus_set()
            return "break"

        match_indices = []
        current_index = [0]

        def on_find(query):
            self._clear_find_highlights()
            match_indices[:] = find_match_indices(getattr(self, "case_list", []), query)
            current_index[0] = 0
            if not match_indices:
                messagebox.showinfo("Find", "No matches found.", parent=self._find_dialog)
                return
            self._scroll_to_row_and_highlight(match_indices[0], query)

        def on_next(query):
            self._clear_find_highlights()
            match_indices[:] = find_match_indices(getattr(self, "case_list", []), query)
            if not match_indices:
                messagebox.showinfo("Find", "No matches found.", parent=self._find_dialog)
                return
            current_index[0] = (current_index[0] + 1) % len(match_indices)
            self._scroll_to_row_and_highlight(match_indices[current_index[0]], query)

        def on_close():
            self._clear_find_highlights()
            self._find_dialog = None

        self._find_dialog = FindDialog(self.root, on_find, on_next, on_close)
        return "break"

    def create_progress_panel(self, parent):
        """Create progress panel. Delegated to ProgressPanel."""
        frame = ProgressPanel.create(parent, self)
        register_gui_handler(self)
        return frame

    def reset_internal_data(self):
        """Reset internal data. Delegated to case_list_builder."""
        case_list_builder_module.reset_internal_data(self)

    def sort_case_list(self):
        """Sort case list. Delegated to case_list_columns."""
        case_list_columns_module.sort_case_list(self)

    def on_header_click(self, col_idx):
        """Handle header click for sorting. Delegated to case_list_columns."""
        case_list_columns_module.on_header_click(self, col_idx)

    def load_google_sheet(self, force_network=False):
        """Load Google Sheet data. force_network=False면 캐시 우선, True면 구글 시트에서 조회. Delegated to sheet_loader."""
        sheet_loader_module.load_google_sheet(self, force_network)

    def _display_width_up_to(self, display_idx):
        """Return cumulative width up to display_idx."""
        return sum(self.col_widths[self.col_order[i]] for i in range(display_idx + 1))

    def _get_effective_widths(self):
        """Return total width and extra width for last column."""
        if not hasattr(self, "col_widths") or not hasattr(self, "col_order"):
            return sum(getattr(self, "col_widths", [400])), 0
        total = sum(self.col_widths)
        if not hasattr(self, "case_canvas") or not self.case_canvas.winfo_exists():
            return total, 0
        self.case_canvas.update_idletasks()
        canvas_w = self.case_canvas.winfo_width()
        extra = max(0, canvas_w - total)
        return total + extra, extra

    def create_list_header(self):
        """Create list header. Delegated to CaseListPanel."""
        CaseListPanel.create_list_header(self)

    def _on_resize_press(self, display_idx, event):
        """Handle resize drag start. Delegated to column_resizer."""
        column_resizer_module.on_resize_press(self, display_idx, event)

    def _on_resize_motion(self, display_idx, event):
        """Handle resize drag motion. Delegated to column_resizer."""
        column_resizer_module.on_resize_motion(self, display_idx, event)

    def _on_resize_release(self, event):
        """Handle resize drag release. Delegated to column_resizer."""
        column_resizer_module.on_resize_release(self, event)

    def apply_column_width(self, display_idx):
        """Apply column width after resize. Delegated to column_resizer."""
        column_resizer_module.apply_column_width(self, display_idx)

    def create_case_row(self, parent, case, index, total_width, initial_status=None):
        """Create single case row. Delegated to CaseListPanel."""
        from gui.panels import CaseListPanel
        return CaseListPanel.create_case_row(
            self, parent, case, index, total_width, initial_status
        )

    def _validate_captcha_entry(self, index):
        """Validate captcha entry (6 digits). Delegated to captcha_ui."""
        captcha_ui_module.validate_captcha_entry(self, index)

    def update_case_list_ui(self):
        """Update case list UI. Delegated to case_list_builder."""
        case_list_builder_module.update_case_list_ui(self)

    def _on_ui_update_complete(self):
        """Finish UI update. Delegated to case_list_builder."""
        case_list_builder_module._on_ui_update_complete(self)

    def _on_header_select_toggle(self):
        """Toggle header select all. Delegated to case_list_columns."""
        case_list_columns_module.on_header_select_toggle(self)

    def _open_sheet_viewer(self, case_index):
        """Open sheet viewer for a case."""
        if case_index < 0 or case_index >= len(self.case_list):
            return
        
        if not TKSHEET_AVAILABLE:
            if not getattr(self, "_tksheet_warned", False):
                self._tksheet_warned = True
                messagebox.showwarning(
                    "Library Missing",
                    "tksheet is not installed. Please run 'pip install tksheet'.",
                )
            return

        SheetViewerDialog(
            self.root,
            self.case_list[case_index],
            self.google_sheets_service,
            self.get_theme_color
        )

    def _open_general_info(self, case_index):
        """
        피고/사건명 칸의 돋보기 버튼 → 일반내용 창 열기.
        sheet_viewer와 동일하게 행 인덱스만 받아 case_list에서 조회합니다.
        """
        if case_index < 0 or case_index >= len(self.case_list):
            return
        GeneralInfoDialog(
            self.root,
            self.case_list[case_index],
            self.get_theme_color,
            app=self,
        )

    def select_all_cases(self):
        """Select all cases. Delegated to selection_manager."""
        selection_manager_module.select_all_cases(self)

    def deselect_all_cases(self):
        """Deselect all cases. Delegated to selection_manager."""
        selection_manager_module.deselect_all_cases(self)

    def get_selected_cases(self):
        """Return list of selected cases. Delegated to selection_manager."""
        return selection_manager_module.get_selected_cases(self)

    def on_checkbox_change(self, index):
        """Handle checkbox change. Delegated to selection_manager."""
        selection_manager_module.on_checkbox_change(self, index)

    def start_batch_processing(self):
        """Start batch processing. Delegated to ProcessController."""
        selected_cases_with_index = self.get_selected_cases()
        selected_cases = [case for _, case in selected_cases_with_index]
        self.process_controller.start_processing(selected_cases)

    def stop_batch_processing(self):
        """Stop batch processing. Delegated to ProcessController."""
        self.process_controller.stop_processing()

    def cleanup_case_process(self, case_number):
        """Cleanup individual case process. Delegated to ProcessController."""
        self.process_controller.cleanup_case_process(case_number)

    def _lane_for_case(self, case_number, n_lanes):
        """Return lane index for a case. Delegated to ProcessController."""
        return self.process_controller._lane_for_case(case_number, n_lanes)

    def get_case_profile_index(self, case_number):
        """Return profile index for a case. Delegated to ProcessController."""
        return self.process_controller.get_case_profile_index(case_number)

    def execute_actual_processing(self, cases):
        """Execute actual processing. Delegated to ProcessController."""
        self.process_controller.execute_actual_processing(cases)

    def _check_and_prompt_failed_cases(self, processed_cases):
        """Check and prompt for failed cases. Delegated to ProcessController."""
        self.process_controller._check_and_prompt_failed_cases(processed_cases)

    def _process_auto_case(self, case, case_index):
        """Process auto case. Delegated to ProcessController."""
        return self.process_controller._process_auto_case(case, case_index)

    def process_single_case_parallel(self, case, case_index, instance_index=0):
        """Process single case in parallel. Delegated to ProcessController."""
        return self.process_controller.process_single_case_parallel(case, case_index, instance_index)

    def get_captcha_input(self, case_index):
        """Get captcha input. Delegated to captcha_ui."""
        return captcha_ui_module.get_captcha_input(self, case_index)

    def set_captcha_input(self, case_index, text, lock_after=True):
        """Set captcha input (thread-safe). Delegated to captcha_ui."""
        captcha_ui_module.set_captcha_input(self, case_index, text, lock_after=lock_after)

    def set_captcha_entry_locked(self, case_index, locked):
        """Lock/unlock captcha entry. Delegated to captcha_ui."""
        captcha_ui_module.set_captcha_entry_locked(self, case_index, locked)

    def on_captcha_enter(self, case_index):
        """Handle captcha enter. Delegated to captcha_ui."""
        captcha_ui_module.on_captcha_enter(self, case_index)

    def move_to_next_input(self, current_case_index):
        """Move focus to next input. Delegated to captcha_ui."""
        captcha_ui_module.move_to_next_input(self, current_case_index)

    def start_processing_thread(self):
        """Start processing thread."""
        if getattr(self, "_captcha_batch_running", False):
            self.log_message("ℹ️ 캡차 제출 이미 진행 중 — 중복 시작 생략")
            return
        processing_thread = threading.Thread(
            target=self.process_all_captcha_inputs, daemon=True
        )
        processing_thread.start()
        self.log_message("Background processing started.")

    def _process_one_case(
        self, original_index, case, total_cases, total_start_time, selected_cases
    ):
        """Process one case. Delegated to ProcessController."""
        return self.process_controller._process_one_case(
            original_index, case, total_cases, total_start_time, selected_cases
        )

    def process_all_captcha_inputs(self):
        """Process all captcha inputs. Delegated to ProcessController."""
        self.process_controller.process_all_captcha_inputs()

    def capture_captcha_image(self, case_number, defendant, court, instance_index=0):
        """Capture captcha image. Delegated to ProcessController."""
        return self.process_controller.capture_captcha_image(
            case_number, defendant, court, instance_index
        )

    def execute_case_processing_with_captcha(self, case, case_index, instance_index=0):
        """Execute processing with captcha. Delegated to ProcessController."""
        return self.process_controller.execute_case_processing_with_captcha(
            case, case_index, instance_index
        )

    def parse_puppeteer_result(self, stdout):
        """Parse Puppeteer execution result."""
        try:
            image_path = None
            for line in stdout.split("\n"):
                if "GUI_IMAGE_PATH:" in line:
                    image_path = line.split("GUI_IMAGE_PATH: ")[1].strip()
                    break

            if "case_result_" in stdout:
                result_files = glob.glob("results/case_result_*.json")
                if result_files:
                    latest_file = max(result_files, key=os.path.getctime)
                    with open(latest_file, "r", encoding="utf-8") as f:
                        result_data = json.load(f)
                    if image_path:
                        result_data["image_path"] = image_path
                    return result_data

            return {"success": True, "message": "Processing complete", "image_path": image_path}
        except Exception as e:
            self.log_message(f"Result parsing error: {e}")
            return {"success": False, "message": str(e)}

    def execute_case_processing(self, case, captcha_input):
        """Execute case processing. Delegated to ProcessController."""
        return self.process_controller.execute_case_processing(case, captcha_input)

    def extract_progress_from_result(self, case_number):
        """Extract progress data from result JSON. Delegated to puppeteer_service."""
        return self.puppeteer_service.extract_progress_from_result(case_number)

    def load_update_history(self):
        """Load update history. Delegated to update_history_service."""
        try:
            with getattr(self, "_file_lock", threading.Lock()):
                return update_history_service.load_update_history(
                    config.UPDATE_HISTORY_FILE
                )
        except Exception as e:
            self.log_message(f"Failed to load update history: {e}")
            return {}

    def save_update_history(self, history):
        """Save update history. Delegated to update_history_service."""
        try:
            with getattr(self, "_file_lock", threading.Lock()):
                update_history_service.save_update_history(
                    history, config.UPDATE_HISTORY_FILE
                )
        except Exception as e:
            self.log_message(f"Failed to save update history: {e}")

    def update_case_timestamp(
        self, case, original_index=None, row_count=0, is_auto=False, hearing_info=None, hearing_events=None
    ):
        """Update case timestamp. Delegated to history_ui."""
        history_ui_module.update_case_timestamp(
            self,
            case,
            original_index=original_index,
            row_count=row_count,
            is_auto=is_auto,
            hearing_info=hearing_info,
            hearing_events=hearing_events,
        )

    def update_case_remark_display(self, case_number, remark_text, original_index=None):
        """신규 반영 후 비고 칸(메모리+GUI) 동기화. Delegated to history_ui."""
        history_ui_module.update_case_remark_display(
            self, case_number, remark_text, original_index=original_index
        )

    def get_days_since_update(self, case):
        """Return days since last update. Delegated to update_history_service."""
        history = self.load_update_history()
        return update_history_service.get_days_since_update(case, history)

    def get_days_until_hearing(self, hearing_info):
        """기일 문자열에서 오늘로부터 기일까지의 일수. Delegated to update_history_service."""
        return update_history_service.get_days_until_hearing(hearing_info)

    def load_column_widths(self):
        """Load column widths. Delegated to case_list_columns."""
        return case_list_columns_module.load_column_widths()

    def load_column_order(self):
        """Load column order. Delegated to case_list_columns."""
        return case_list_columns_module.load_column_order()

    def _save_column_order(self):
        """Save current column order. Delegated to case_list_columns."""
        case_list_columns_module.save_column_order(self)

    def _save_column_widths(self):
        """Save current column widths. Delegated to case_list_columns."""
        case_list_columns_module.save_column_widths(self)

    def save_to_google_sheets(self, case, result_data):
        """Save results to Google Sheets. Delegated to ProcessController."""
        return self.process_controller.save_to_google_sheets(case, result_data)

    def update_case_status(self, case_index, status, color, emoji=""):
        """Update case status. Delegated to ui_queue_manager."""
        ui_queue_manager_module.update_case_status(self, case_index, status, color, emoji)

    def update_captcha_image(self, case_index, image_path):
        """Update captcha image. Delegated to captcha_ui."""
        return captcha_ui_module.update_captcha_image(self, case_index, image_path)

    def wait_for_captcha_input(self, case_index, timeout_seconds=300):
        """Wait for captcha input. Delegated to captcha_ui."""
        return captcha_ui_module.wait_for_captcha_input(self, case_index, timeout_seconds)

    def find_case_index(self, case_number):
        """Find case index by case number. Delegated to selection_manager."""
        return selection_manager_module.find_case_index(self, case_number)

    def update_email_btn_text(self):
        """Update email button text. Delegated to email_ui."""
        email_ui_module.update_email_btn_text(self)

    def send_notification_email(self):
        """Send notification email. Delegated to email_ui."""
        email_ui_module.send_notification_email(self)

    def remove_duplicates_for_selected_cases(self):
        """선택 사건 중복 제거. Delegated to batch_actions."""
        batch_actions_module.remove_duplicates_for_selected_cases(self)

    def reset_and_refetch_selected_cases(self):
        """선택 사건 기록 초기화·재수집. Delegated to batch_actions."""
        batch_actions_module.reset_and_refetch_selected_cases(self)

    def run_period_query_for_selected_cases(self):
        """선택 사건 특정 기간 조회. Delegated to batch_actions."""
        batch_actions_module.run_period_query_for_selected_cases(self)

    def run_sheet_compare_for_selected_cases(self):
        """선택 사건 시트-대법원 대조. Delegated to batch_actions."""
        batch_actions_module.run_sheet_compare_for_selected_cases(self)

    def open_hearing_calendar(self):
        """
        미어캣싱 기일 달력 창을 엽니다.
        update_history의 hearing_events + 사건 목록으로 월간 기일을 표시합니다.
        """
        try:
            from gui.dialogs.hearing_calendar_dialog import (
                HearingCalendarDialog,
                collect_hearing_items,
            )

            history = self.load_update_history()
            cases = getattr(self, "case_list", None) or []
            items = collect_hearing_items(history, cases)
            HearingCalendarDialog(self.root, items=items)
            if not items:
                self.log_message(
                    "📅 기일 달력: 아직 저장된 기일이 없습니다. "
                    "사건을 한 번 조회하면 hearing_events가 쌓입니다."
                )
            else:
                self.log_message(f"📅 기일 달력 열림 ({len(items)}건)")
        except Exception as e:
            self.log_message(f"⚠️ 기일 달력 오류: {e}")
            try:
                from tkinter import messagebox

                messagebox.showerror("기일 달력", f"달력을 열지 못했습니다.\n{e}", parent=self.root)
            except Exception:
                pass

    def check_app_update(self):
        """
        GitHub 최신 릴리스와 로컬 APP_VERSION을 비교합니다.
        네트워크 요청은 백그라운드 스레드에서 수행해 UI가 멈추지 않게 합니다.
        """
        import threading
        import webbrowser
        from services.update_checker import check_for_update
        from gui.utils.glyphs import sanitize as _sanitize

        btn = getattr(self, "update_check_btn", None)
        if btn is not None:
            try:
                self._set_control_btn_state(btn, False)
                btn.configure(text="확인 중...")
            except Exception:
                pass

        def _worker():
            result = check_for_update()

            def _show():
                if btn is not None:
                    try:
                        btn.configure(
                            text=_sanitize(
                                getattr(config, "BTN_TEXT_CHECK_UPDATE", "버전 업데이트 확인")
                            )
                        )
                        self._set_control_btn_state(btn, True)
                    except Exception:
                        pass

                if not result.get("ok"):
                    messagebox.showerror(
                        "버전 업데이트 확인",
                        f"확인에 실패했습니다.\n\n{result.get('error', '알 수 없는 오류')}",
                        parent=self.root,
                    )
                    return

                status = result.get("status")
                local = result.get("local", "")
                remote = result.get("remote", "")
                url = result.get("html_url") or getattr(
                    config, "GITHUB_RELEASES_PAGE_URL", ""
                )

                if status == "update_available":
                    open_page = messagebox.askyesno(
                        "버전 업데이트 확인",
                        f"새 버전이 있습니다.\n\n"
                        f"현재 버전: {local}\n"
                        f"최신 버전: {remote}\n\n"
                        f"릴리스 페이지를 열까요?",
                        parent=self.root,
                    )
                    if open_page and url:
                        try:
                            webbrowser.open(url)
                        except Exception as e:
                            messagebox.showwarning(
                                "버전 업데이트 확인",
                                f"브라우저를 열지 못했습니다.\n{e}\n\n{url}",
                                parent=self.root,
                            )
                elif status == "ahead":
                    messagebox.showinfo(
                        "버전 업데이트 확인",
                        f"로컬 버전이 GitHub 최신보다 높습니다.\n\n"
                        f"현재 버전: {local}\n"
                        f"GitHub 최신: {remote}",
                        parent=self.root,
                    )
                else:
                    messagebox.showinfo(
                        "버전 업데이트 확인",
                        f"최신 버전을 사용 중입니다.\n\n현재 버전: {local}",
                        parent=self.root,
                    )

            try:
                self.root.after(0, _show)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def processing_completed(self):
        """Finish processing. Delegated to ui_queue_manager."""
        ui_queue_manager_module.processing_completed(self)

    def log_message(self, message):
        """Log message. Delegated to standard logger. 깨지는 이모지는 sanitize."""
        from gui.utils.glyphs import sanitize
        get_logger().info("%s", sanitize(message))

    def update_progress(self, percentage, status_text=""):
        """Update progress bar. Delegated to ui_queue_manager."""
        ui_queue_manager_module.update_progress(self, percentage, status_text)

    def show_warning(self, message):
        """Show warning dialog. Called from ProcessController (main or via ui_queue)."""
        messagebox.showwarning("경고", message)

    def show_info(self, message):
        """Show info dialog. Called from ProcessController (main or via ui_queue)."""
        messagebox.showinfo("알림", message)

    def ask_yesno(self, title, message):
        """Show yes/no dialog. Returns True/False. Called from ProcessController (main or via ui_queue)."""
        return messagebox.askyesno(title, message)

    def prompt_hide_finalized_cases(self):
        """종국 사건 숨김 확인 (배치 종료 후 UI 스레드). services.finalized_case 위임."""
        from services import finalized_case as finalized_case_module

        finalized_case_module.prompt_hide_finalized_cases(self)

    def prompt_persisted_finalized_on_startup(self):
        """CLI가 남겨 둔 종국 후보 시작 안내. services.finalized_case 위임."""
        from services import finalized_case as finalized_case_module

        finalized_case_module.prompt_persisted_finalized_on_startup(self)

    def get_case_status_text(self, case_index):
        """Return current status label text for case. Used by ProcessController for email result grouping."""
        if case_index not in getattr(self, "case_status", {}):
            return ""
        try:
            return self.case_status[case_index].cget("text") or ""
        except Exception:
            return ""

    def update_auto_search_label(self, case_number):
        """Update the '자동 조회' column label to '자동 가능' after a successful search. Called from ProcessController via ui_queue."""
        case_index = self.find_case_index(case_number)
        if case_index == -1:
            return
        labels = getattr(self, "case_record_labels", {})
        if case_index not in labels:
            return
        lbl = labels[case_index]
        if lbl and getattr(lbl, "winfo_exists", lambda: False)() and lbl.winfo_exists():
            try:
                lbl.configure(text="자동 가능", fg=self.get_theme_color("success"))
            except Exception:
                try:
                    lbl.configure(
                        text="자동 가능", text_color=self.get_theme_color("success")
                    )
                except Exception:
                    pass

    def _process_ui_queue(self):
        """Process UI update queue. Delegated to ui_queue_manager."""
        ui_queue_manager_module.process_ui_queue(self)

    def run(self):
        """Start GUI event loop. 캐시가 있으면 창을 띄우기 전에 목록을 그려 두어, 열리자마자 사건 항목이 보이도록 함."""
        self.root.after(100, self._process_ui_queue)
        # 강제 연동 팝업 대신: 미연동 로그 + (필요 시) 첫 실행 가이드
        self.ensure_google_linked_on_startup()
        self.root.after(200, self.maybe_show_first_run_guide)

        cached = sheet_loader_module.load_case_list_cache()
        if cached is not None:
            self.root.withdraw()
            self.root.update()
            self.reset_internal_data()
            sheet_loader_module._apply_loaded_data_to_app(self, cached)
            self.log_message(f"캐시에서 {len(cached)}개 사건 로드")
            self.root.deiconify()
            # CLI가 남겨 둔 종국 후보 → 시작 안내 (첫 실행 가이드 이후)
            try:
                from services import finalized_case as finalized_case_module

                finalized_case_module.schedule_persisted_finalized_prompt(self, delay_ms=900)
            except Exception:
                pass
        else:
            self.root.after(100, self.load_google_sheet)

        self.root.mainloop()
