import os
import sys
import time
import threading
import traceback
import queue
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import config

# GUI(main.py)와 동일: user_settings.json 을 메모리에 올립니다.
# 주니어: 이 호출이 없으면 NOTIFICATION_EMAIL_ADDRESS 등이 config.py 기본값("")로 남습니다.
# CLI 자동조회는 설정 창에 저장해 둔 수신 메일을 못 읽고 "주소 없음" 경고가 납니다.
config.load_user_settings()

from services.logger_service import setup_logger, get_logger
from services.google_sheets import GoogleSheetsService
from services.puppeteer import PuppeteerService
from services.history_manager import HistoryManager as LogHistoryManager
from services.update_history import HistoryManager as UpdateHistoryManager
from services import update_history as update_history_service
from services.process_controller import ProcessController
from services import email_manager as email_manager_module
from services import auto_run_monitor as auto_run_monitor_module


class MockApp:
    """
    CLI(명령줄) 모드에서 GUI(Tkinter) 객체를 흉내내는 가짜 앱 객체입니다.
    ProcessController가 GUI 메서드를 호출할 때 에러가 나지 않도록 인터페이스만 제공합니다.
    """
    def __init__(self):
        setup_logger()
        self._logger = get_logger("auto_runner")
        self._file_lock = threading.Lock()
        
        # ProcessController가 기대하는 상태 변수들
        self.case_list = []
        self.browser_ws_urls = {}
        self.browser_processes = {}
        self.case_start_times = {}
        self.processed_cases = set()
        self.processing = True
        self.ui_queue = queue.Queue()
        self.lane_events = {}
        self.case_images = {}
        self.case_status = {}
        self.case_checkboxes = {}
        
        max_profiles = getattr(config, "MAX_PARALLEL_LIMIT", 20)
        self.profile_locks = [threading.Lock() for _ in range(max_profiles)]
        
        # 서비스 인스턴스 초기화
        self.google_sheets_service = GoogleSheetsService()
        # Puppeteer 진행 로그가 CLI 콘솔에 바로 보이도록 콜백 연결
        self.puppeteer_service = PuppeteerService(
            log_callback=self.log_message,
            processing_flag=lambda: self.processing,
        )
        self.log_history_manager = LogHistoryManager(self)
        self.history_manager = UpdateHistoryManager()
        
        # Mock Tkinter Root
        class MockRoot:
            def after(self, ms, func, *args):
                try:
                    func(*args)
                except Exception:
                    pass
        self.root = MockRoot()
        
        # Mock GUI Elements
        class MockBtn:
            def configure(self, **kwargs): pass
            def cget(self, attr): return ""
        self.start_btn = MockBtn()
        self.stop_btn = MockBtn()
        self.complete_btn = MockBtn()
        self.email_btn = MockBtn()
        
        class MockVar:
            def set(self, val): pass
            def get(self): return 3
        self.header_select_all_var = MockVar()
        self.max_parallel = MockVar()
        
    def log_message(self, msg):
        self._logger.info(msg)
        try:
            print(msg)
        except UnicodeEncodeError:
            enc = getattr(sys.stdout, "encoding", None) or "utf-8"
            safe = msg.encode(enc, errors="replace").decode(enc)
            print(safe)
        
    def update_case_status(self, case_number, status_text, color, icon=""):
        """CLI 처리 중 상태 변경 시 로그 출력, 메모리 저장, 파일(status_history.json) 저장."""
        from gui.utils.glyphs import sanitize
        display = sanitize(f"{icon} {status_text}" if icon else status_text)
        # get_case_status_text / 메일 요약에서 쓰도록 메모리에도 저장
        self.case_status[case_number] = display
        self.log_message(f"[상태] {case_number}: {display}")
        try:
            self.log_history_manager.save_status_history(case_number, status_text, color, icon)
        except Exception as e:
            self.log_message(f"상태 기록 저장 실패: {e}")
        
    def update_progress(self, percent, msg):
        self.log_message(f"[진행률 {percent:.1f}%] {msg}")
        
    def add_to_search_log(self, case_number):
        self.log_history_manager.add_to_search_log(case_number)
        
    def _set_control_btn_state(self, btn, state):
        pass
        
    def find_case_index(self, case_number):
        return case_number
        
    def load_update_history(self):
        return self.history_manager.load_history()
        
    def update_case_timestamp(
        self, case, original_index, row_count, is_auto=True, hearing_info=None, hearing_events=None
    ):
        """CLI 조회 성공 시 업데이트 기록 저장 (자동 조회 플래그·기일 캐시 포함). history_ui.py 시그니처와 동일."""
        try:
            case_number = case.get("사건번호", "")
            with self._file_lock:
                history = update_history_service.load_update_history(config.UPDATE_HISTORY_FILE)
                new_history = update_history_service.update_case_record(
                    case_number,
                    row_count,
                    history,
                    is_auto=is_auto,
                    hearing_info=hearing_info,
                    hearing_events=hearing_events,
                )
                update_history_service.save_update_history(
                    new_history, config.UPDATE_HISTORY_FILE
                )
            self.log_message(f"📝 자동 조회 기록 완료: {case_number}")
        except Exception as e:
            self.log_message(f"⚠️ 자동 조회 기록 실패: {e}")
        
    def update_email_btn_text(self):
        pass
        
    def update_captcha_image(self, case_index, image_path):
        pass
        
    def deselect_all_cases(self):
        pass
        
    def start_batch_processing(self):
        pass

    def reset_internal_data(self):
        """인터페이스 일관성용. CLI에서는 사용하지 않음."""
        pass

    def cleanup_case_process(self, case_number):
        """인터페이스 일관성용. 실제 정리는 ProcessController.cleanup_case_process에서 수행."""
        pass

    def show_warning(self, message):
        """CLI: 경고 메시지 로그만 출력."""
        self.log_message(f"⚠️ [경고] {message}")

    def show_info(self, message):
        """CLI: 안내 메시지 로그만 출력."""
        self.log_message(f"ℹ️ [알림] {message}")

    def ask_yesno(self, title, message):
        """CLI: 대화상자 불가. 항상 False 반환."""
        self.log_message(f"❓ [{title}] {message} (CLI에서는 자동으로 아니오)")
        return False

    def get_case_status_text(self, case_index):
        """CLI: 상태 라벨 없음. 빈 문자열 반환."""
        return getattr(self, "case_status", {}).get(case_index, "")

    def update_auto_search_label(self, case_number):
        """CLI: UI 없음. no-op."""
        pass


def _run_auto_batch_impl(app, run_id, progress):
    """
    실제 자동조회 본문.
    반환: (상태, 메시지, total_cases)
      상태: "완료" | "실패"
    progress: results 딕셔너리(공유). 실패 메일에 진행 현황을 넣기 위해 같은 객체를 갱신합니다.
    """
    # 1. 사건 목록 가져오기 (+ GUI와 동일하게 숨긴 사건 제외)
    # 주니어: 숨김은 data/hidden_cases.json 에만 있습니다. 시트에서 지우지 않습니다.
    # CLI가 필터를 빼먹으면 숨긴 사건도 조회·캡차·메일에 올라갑니다.
    try:
        cases = app.google_sheets_service.load_case_list()
        if not cases:
            app.log_message("📭 구글 시트에 처리할 사건이 없습니다.")
            return (auto_run_monitor_module.STATUS_DONE, "조회할 사건 없음", 0)
    except Exception as e:
        app.log_message(f"❌ 사건 목록 로드 실패: {e}")
        return (
            auto_run_monitor_module.STATUS_FAIL,
            f"사건 목록 로드 실패: {e}",
            0,
        )

    try:
        from gui.utils.google_sheet_ui import (
            load_hidden_cases,
            _hidden_item_to_case_number,
        )

        hidden_set = {
            _hidden_item_to_case_number(x) for x in load_hidden_cases()
        }
    except Exception:
        hidden_set = set()

    if hidden_set:
        before = len(cases)

        def _case_number_str(c):
            raw = c.get("사건번호") or ""
            return str(raw).strip() if raw is not None else ""

        cases = [c for c in cases if _case_number_str(c) not in hidden_set]
        skipped = before - len(cases)
        if skipped > 0:
            app.log_message(
                f"🙈 숨긴 사건 {skipped}건 제외 "
                f"(숨김 목록 {len(hidden_set)}건 · 조회 대상 {len(cases)}건)"
            )

    if not cases:
        app.log_message(
            "📭 숨긴 사건을 제외하니 조회할 사건이 없습니다. "
            "(사건목록 관리에서 숨김 해제 후 다시 실행하세요)"
        )
        return (auto_run_monitor_module.STATUS_DONE, "조회할 사건 없음", 0)

    total_cases = len(cases)
    app.case_list = list(cases)
    app.log_message(f"📋 총 {total_cases}개의 사건을 로드했습니다. 스마트 스킵 조회를 시작합니다.")

    # GUI와 동일 Chrome 프로필(쿠키) 경로 — Node CASEING_COOKIE_DIR 과 같아야 함
    cookie_rel = getattr(config, "COOKIE_DATA_DIR", "cookie_data_for_save")
    cookie_abs = config.path_from_base(cookie_rel)
    profile_count = int(getattr(config, "PROFILE_COUNT", 4) or 4)
    app.log_message(
        f"📂 COOKIE_DIR={cookie_abs} | PROFILE_COUNT={profile_count} "
        f"(GUI와 동일 프로필 · 스마트 스킵)"
    )

    # GUI 배치와 동일: 시작 전에 남은 interactive_runner·Chrome 을 치웁니다.
    # 주니어: 이전 CLI/GUI 가 프로필을 잠그면 첫 워커 기동이 60초까지 늘어납니다.
    try:
        from services.puppeteer import kill_orphan_interactive_runners

        kill_orphan_interactive_runners(log_fn=app.log_message)
    except Exception as e:
        app.log_message(f"⚠️ 시작 전 Node 고아 청소 생략: {e}")

    # 종국 후보 목록 초기화 (CLI는 질문 없이 감지만 로그)
    try:
        from services import finalized_case as finalized_case_module

        finalized_case_module.clear_pending_finalized(app)
    except Exception:
        app._pending_finalized_for_hide = []
        app._pending_finalized_case_numbers = set()
    
    # 2. ProcessController를 이용한 병렬 처리 (CLICK 방식 강제)
    controller = ProcessController(app)
    max_workers = getattr(config, "MAX_PARALLEL_INSTANCES", 3)
    
    # 처리 완료 여부: 건수 + 메일 하단용 결과 맵 (스레드 안전)
    # progress 는 호출자가 넘긴 공유 dict — 실패/취소 메일에 그대로 씁니다.
    results = progress
    run_results_map = {}
    results_lock = threading.Lock()

    def process_worker(case):
        case_number = case.get("사건번호", "")
        if not case_number:
            return

        case_info = {
            "사건번호": case_number,
            "피고": case.get("피고", ""),
            "사건명": case.get("사건명", ""),
        }

        max_attempts = 3  # 1차 + 재시도 2회
        result = None
        for attempt in range(1, max_attempts + 1):
            app.case_start_times[case_number] = time.time()
            try:
                result = controller.process_cli_auto_case(
                    case, case_number, attempt=attempt, max_attempts=max_attempts
                )
                if result is True:
                    # 변경없음인지 상태 텍스트로 판별
                    status_text = app.get_case_status_text(case_number) or ""
                    with results_lock:
                        if "변경없음" in status_text:
                            results["no_update"] += 1
                            case_info["상태"] = email_manager_module.STATUS_NO_UPDATE
                        elif "결과변경" in status_text:
                            results["result_changed"] += 1
                            case_info["상태"] = email_manager_module.STATUS_RESULT_CHANGED
                        else:
                            results["success"] += 1
                            case_info["상태"] = email_manager_module.STATUS_SUCCESS
                        run_results_map[case_number] = dict(case_info)
                    return
                if result == "captcha":
                    with results_lock:
                        results["captcha"] += 1
                        case_info["상태"] = email_manager_module.STATUS_CAPTCHA
                        run_results_map[case_number] = dict(case_info)
                    return
                # result == "fail" (재시도 가능)
                if attempt < max_attempts:
                    app.log_message(f"{case_number} 재시도 ({attempt}/{max_attempts - 1})")
                else:
                    with results_lock:
                        results["fail"] += 1
                        case_info["상태"] = email_manager_module.STATUS_FAIL
                        run_results_map[case_number] = dict(case_info)
            except Exception as e:
                app.log_message(f"사건 {case_number} 처리 중 예외 발생: {e}")
                if attempt < max_attempts:
                    app.log_message(f"{case_number} 재시도 ({attempt}/{max_attempts - 1})")
                else:
                    with results_lock:
                        results["fail"] += 1
                        case_info["상태"] = email_manager_module.STATUS_FAIL
                        run_results_map[case_number] = dict(case_info)
                    return
            finally:
                # 다음 재시도를 위해 또는 완전히 실패 시 프로세스 정리
                if result != True and result != "captcha" and attempt < max_attempts:
                    controller.cleanup_case_process(case_number)
                elif result == "fail" or attempt == max_attempts:
                    controller.cleanup_case_process(case_number)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(process_worker, case) for case in cases]
        for future in as_completed(futures):
            future.result()  # 예외 확인

    app.log_message(
        f"조회 완료: 성공 {results['success']}건, 결과변경 {results['result_changed']}건, "
        f"변경없음 {results['no_update']}건, "
        f"캡차(재시도 안 함) {results['captcha']}건, 3회 시도 후 실패 {results['fail']}건"
    )

    # 종국 감지 요약만 (CLI — 숨김 대화상자 없음)
    try:
        from services import finalized_case as finalized_case_module

        finalized_case_module.prompt_hide_finalized_cases(app)
    except Exception:
        pass

    # 누적 파일에 기록 → GUI와 공유
    email_manager_module.record_run_results(run_results_map)

    # 3. 브라우저·Node 워커 정리 (고아 interactive_runner 포함)
    try:
        for case_num in list(app.browser_processes.keys()):
            app.puppeteer_service.cleanup_process(case_num)
        app.puppeteer_service.shutdown_all_workers()
    except Exception as e:
        app.log_message(f"프로세스 정리 중 오류: {e}")
        try:
            from services.puppeteer import kill_orphan_interactive_runners

            kill_orphan_interactive_runners(log_fn=app.log_message)
        except Exception:
            pass

    # 4. 결과 메일 발송 (전체 사건 기준 요약, 한도 초과 시 여러 통으로 분할)
    app.log_message("이메일 발송을 준비합니다.")
    parts, _ = email_manager_module.get_summary_html_parts(all_cases=cases)

    recipient = (getattr(config, "NOTIFICATION_EMAIL_ADDRESS", "") or "").strip()
    if not recipient:
        app.log_message("⚠️ 설정된 수신 메일 주소가 없습니다. 이메일을 발송할 수 없습니다.")
        # 조회 자체는 끝났으므로 완료로 본다. 메일 미발송은 별도 경고.
        return (
            auto_run_monitor_module.STATUS_DONE,
            "조회 완료(수신 메일 주소 없음)",
            total_cases,
        )
    elif not parts:
        app.log_message("📭 조회 결과가 없어 이메일을 발송하지 않습니다.")
        return (
            auto_run_monitor_module.STATUS_DONE,
            "조회 완료(발송할 결과 없음)",
            total_cases,
        )
    else:
        # 실패·캡차가 있으면 제목 앞에 [일부 실패 N건]을 붙여 받은편지함에서 바로 보이게 합니다.
        mail_subject = auto_run_monitor_module.partial_fail_subject(
            results.get("fail", 0),
            results.get("captcha", 0),
        )
        try:
            ok = app.google_sheets_service.append_notification_mails(
                parts, recipient, subject=mail_subject
            )
            if ok:
                email_manager_module.clear_unsent_emails_and_update_last_sent()
                app.log_message(f"알림메일 분할 발송: {len(parts)}통 시트 기록")
                auto_run_monitor_module.request_gas_immediate_send(
                    log_fn=app.log_message
                )
                return (
                    auto_run_monitor_module.STATUS_DONE,
                    "조회 완료 및 알림메일 기록",
                    total_cases,
                )
            else:
                app.log_message("❌ 구글 시트 알림메일 기록에 실패했습니다.")
                return (
                    auto_run_monitor_module.STATUS_FAIL,
                    "알림메일 시트 기록 실패",
                    total_cases,
                )
        except Exception as e:
            app.log_message(f"❌ 이메일 발송 처리 중 예외 발생: {e}")
            return (
                auto_run_monitor_module.STATUS_FAIL,
                f"알림메일 시트 기록 실패: {e}",
                total_cases,
            )


def _install_console_close_handler(ctx):
    """
    Windows: 콘솔 창 X / 로그오프 / PC 종료 시 취소 기록을 남깁니다.

    주니어: 윈도우는 이 핸들러에 약 5초만 줍니다. 5초 안에 시트·메일을
    못 남겨도, GAS 감시(checkAutoRunWatchdog, 08:35 이후)가 뒤를 받칩니다.
    CTRL_C_EVENT 는 KeyboardInterrupt 쪽이 처리하므로 False 를 돌려
    기본 동작에 맡깁니다.
    """
    if os.name != "nt":
        return None

    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None

    CTRL_C_EVENT = 0
    CTRL_CLOSE_EVENT = 2
    CTRL_LOGOFF_EVENT = 5
    CTRL_SHUTDOWN_EVENT = 6

    HandlerRoutine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def _handler(ctrl_type):
        # Ctrl+C → KeyboardInterrupt 경로에 맡김
        if ctrl_type == CTRL_C_EVENT:
            return False
        if ctrl_type == CTRL_CLOSE_EVENT:
            reason = "콘솔 창이 닫힘"
        elif ctrl_type == CTRL_LOGOFF_EVENT:
            reason = "로그오프"
        elif ctrl_type == CTRL_SHUTDOWN_EVENT:
            reason = "PC 종료"
        else:
            return False

        # 한 번만 기록 (중복 방지)
        if ctx.get("notified"):
            return True
        ctx["notified"] = True
        ctx["final_status"] = auto_run_monitor_module.STATUS_CANCEL
        ctx["final_reason"] = reason
        try:
            app = ctx.get("app")
            sheets = getattr(app, "google_sheets_service", None) if app else None
            log_fn = app.log_message if app and hasattr(app, "log_message") else None
            auto_run_monitor_module.record_event(
                sheets,
                auto_run_monitor_module.STATUS_CANCEL,
                reason,
                ctx.get("run_id", ""),
                log_fn=log_fn,
            )
            auto_run_monitor_module.send_failure_mail(
                sheets,
                auto_run_monitor_module.KIND_CANCEL,
                reason,
                ctx.get("run_id", ""),
                progress=ctx.get("progress"),
                total=ctx.get("total", 0),
                log_fn=log_fn,
                started_at=ctx.get("started_at"),
            )
        except Exception:
            pass
        # True = 우리가 처리함. 프로세스가 바로 안 죽게 조금 버팀(시트 기록용).
        return True

    try:
        handler = HandlerRoutine(_handler)
        # 핸들러 객체를 유지해야 GC에 안 사라집니다.
        ctx["_console_handler_ref"] = handler
        ok = ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
        if not ok:
            return None
        return handler
    except Exception:
        return None


def run_auto_batch():
    """
    작업 스케줄러 등을 통해 자동 실행될 때 호출되는 메인 함수.
    GUI 없이 스마트 스킵(CLICK)을 이용해 백그라운드에서 전체 사건을 조회하고 알림 메일을 발송합니다.

    실패·취소 시 '자동조회기록' + '알림메일'에 남겨 GAS가 메일을 보냅니다.
    """
    print("=== 일괄 처리 자동 실행 모드(CLI) 시작 ===")
    run_id = auto_run_monitor_module.make_run_id()
    started_at = auto_run_monitor_module.format_started_display(run_id)
    # 공유 진행 현황 — 실패/취소 메일에 그대로 사용
    progress = {
        "success": 0,
        "no_update": 0,
        "result_changed": 0,
        "captcha": 0,
        "fail": 0,
    }
    ctx = {
        "run_id": run_id,
        "started_at": started_at,
        "progress": progress,
        "total": 0,
        "app": None,
        "notified": False,
        "final_status": None,
        "final_reason": None,
    }
    _install_console_close_handler(ctx)

    app = MockApp()
    ctx["app"] = app
    app.log_message("🚀 백그라운드 자동 실행 초기화 완료")
    app.log_message(f"🆔 자동조회 실행ID: {run_id}")

    auto_run_monitor_module.record_event(
        app.google_sheets_service,
        auto_run_monitor_module.STATUS_START,
        "자동조회 시작",
        run_id,
        log_fn=app.log_message,
    )

    final_status = auto_run_monitor_module.STATUS_DONE
    final_reason = "조회 완료"
    total_cases = 0

    try:
        status, reason, total_cases = _run_auto_batch_impl(app, run_id, progress)
        ctx["total"] = total_cases
        # 창 닫기 핸들러가 이미 취소로 표시했다면 그 결과를 우선합니다.
        if ctx.get("notified") and ctx.get("final_status"):
            final_status = ctx["final_status"]
            final_reason = ctx.get("final_reason") or "취소됨"
        else:
            final_status = status
            final_reason = reason
    except KeyboardInterrupt:
        final_status = auto_run_monitor_module.STATUS_CANCEL
        final_reason = "Ctrl+C"
        app.log_message("⏹️ 사용자에 의해 자동조회가 취소되었습니다 (Ctrl+C).")
    except Exception as e:
        final_status = auto_run_monitor_module.STATUS_FAIL
        # 메일/시트에는 한 줄만. 상세는 로그에.
        final_reason = f"예외: {e}"
        app.log_message(f"❌ 자동조회 예외: {e}")
        app.log_message(traceback.format_exc())

    # 창 닫기 핸들러가 이미 기록·메일을 보냈으면 중복하지 않습니다.
    if not ctx.get("notified"):
        auto_run_monitor_module.record_event(
            app.google_sheets_service,
            final_status,
            final_reason,
            run_id,
            log_fn=app.log_message,
        )
        if final_status in (
            auto_run_monitor_module.STATUS_FAIL,
            auto_run_monitor_module.STATUS_CANCEL,
        ):
            kind = (
                auto_run_monitor_module.KIND_CANCEL
                if final_status == auto_run_monitor_module.STATUS_CANCEL
                else auto_run_monitor_module.KIND_FAIL
            )
            auto_run_monitor_module.send_failure_mail(
                app.google_sheets_service,
                kind,
                final_reason,
                run_id,
                progress=progress,
                total=total_cases or ctx.get("total", 0),
                log_fn=app.log_message,
                started_at=started_at,
            )
        ctx["notified"] = True

    print("=== 일괄 처리 자동 실행 모드(CLI) 종료 ===")


if __name__ == "__main__":
    run_auto_batch()
