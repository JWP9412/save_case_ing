# -*- coding: utf-8 -*-
"""
자동조회(--auto) 실패/취소 알림
================================
작업 스케줄러로 돌아가는 CLI 조회가 중간에 끊기면, 결과 메일이 안 갑니다.
이 모듈은:
  1) 구글 시트 '자동조회기록'에 시작/완료/실패/취소를 남기고
  2) 실패·취소면 '알림메일' 시트에 빨간 배너 메일 행을 넣어
     GAS가 실제로 메일을 보내게 합니다.

주니어: 알림 때문에 조회 자체가 죽으면 안 되므로, 시트/메일 실패는
예외를 밖으로 던지지 않고 로그만 남깁니다.
"""
from __future__ import annotations

import html
import os
from datetime import datetime

import config


# 상태 상수 — 시트 B열·메일 제목에 그대로 씁니다.
STATUS_START = "시작"
STATUS_DONE = "완료"
STATUS_FAIL = "실패"
STATUS_CANCEL = "취소"

KIND_FAIL = "실패"
KIND_CANCEL = "취소"


def make_run_id():
    """한 번의 자동조회 실행을 짝짓는 ID. 예: 20261202_082901"""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def format_started_display(run_id):
    """
    실행ID(20261202_082901) → 사람이 읽는 시각(2026-12-02 08:29).
    파싱 실패 시 run_id 원문을 그대로 반환합니다.
    """
    s = (run_id or "").strip()
    if len(s) >= 15 and s[8] == "_":
        try:
            return (
                f"{s[0:4]}-{s[4:6]}-{s[6:8]} "
                f"{s[9:11]}:{s[11:13]}"
            )
        except Exception:
            pass
    return s or "(시각 미상)"


def _log(sheets, message):
    """sheets 서비스의 _log가 있으면 쓰고, 없으면 print."""
    try:
        if sheets is not None and hasattr(sheets, "_log"):
            sheets._log(message)
            return
    except Exception:
        pass
    try:
        print(message)
    except Exception:
        pass


def record_event(sheets, status, message, run_id, log_fn=None):
    """
    '자동조회기록' 시트에 한 행을 남깁니다.
    실패해도 예외를 밖으로 던지지 않습니다.
    """
    try:
        if sheets is None:
            if log_fn:
                log_fn("⚠️ 자동조회기록: sheets 서비스 없음")
            return False
        ok = sheets.append_auto_run_log(status, message, run_id)
        if log_fn:
            if ok:
                log_fn(f"📒 자동조회기록: {status} — {message}")
            else:
                log_fn(f"⚠️ 자동조회기록 저장 실패: {status}")
        return bool(ok)
    except Exception as e:
        msg = f"⚠️ 자동조회기록 예외: {e}"
        if log_fn:
            log_fn(msg)
        else:
            _log(sheets, msg)
        return False


def _progress_line(progress, total):
    """
    처리 현황 한 줄.
    예: 25건 중 성공 3, 결과변경 1, 변경없음 5, 캡차 0, 실패 0, 미처리 16
    """
    progress = progress or {}
    success = int(progress.get("success", 0) or 0)
    result_changed = int(progress.get("result_changed", 0) or 0)
    no_update = int(progress.get("no_update", 0) or 0)
    captcha = int(progress.get("captcha", 0) or 0)
    fail = int(progress.get("fail", 0) or 0)
    done = success + result_changed + no_update + captcha + fail
    total_n = int(total or 0)
    remaining = max(total_n - done, 0) if total_n > 0 else 0
    if total_n > 0:
        head = f"{total_n}건 중 "
    else:
        head = ""
    return (
        f"{head}성공 {success}, 결과변경 {result_changed}, "
        f"변경없음 {no_update}, 캡차 {captcha}, 실패 {fail}"
        + (f", 미처리 {remaining}" if total_n > 0 else "")
    )


def failure_subject(kind, started_at):
    """
    받은편지함 목록만 봐도 실패/취소인지 알 수 있는 제목.
    kind: "실패" | "취소"
    started_at: "2026-12-02 08:29" 형태 권장
    """
    label = KIND_CANCEL if kind == KIND_CANCEL else KIND_FAIL
    when = (started_at or "").strip() or "(시각 미상)"
    return f"[case-ing][자동조회 {label}] {when} 시작분"


def build_failure_html(
    kind,
    reason,
    started_at,
    ended_at,
    progress=None,
    total=0,
    log_file="",
):
    """
    실패/취소 알림 메일 HTML.
    빨간 배너 + 항목 표. 내용은 한 글자도 과장하지 않고 사실만 적습니다.
    """
    is_cancel = kind == KIND_CANCEL
    banner = (
        "자동조회가 중간에 취소되었습니다."
        if is_cancel
        else "자동조회가 실패해 중단되었습니다."
    )
    reason_label = "취소 원인" if is_cancel else "실패 이유"
    safe_reason = html.escape(str(reason or "(사유 없음)"))
    safe_started = html.escape(str(started_at or "(미상)"))
    safe_ended = html.escape(str(ended_at or "(미상)"))
    progress_text = html.escape(_progress_line(progress, total))
    log_name = html.escape(str(log_file or "(로그 파일 없음)"))

    rows = [
        ("시작 시각", safe_started),
        ("중단 시각", safe_ended),
        (reason_label, safe_reason),
        ("처리 현황", progress_text),
        ("확인할 로그", log_name),
    ]
    row_html = "".join(
        f"<tr><th style='text-align:left;padding:6px 10px;background:#f5f5f5;"
        f"border:1px solid #ddd;width:120px;'>{html.escape(k)}</th>"
        f"<td style='padding:6px 10px;border:1px solid #ddd;'>{v}</td></tr>"
        for k, v in rows
    )
    return (
        "<!DOCTYPE html><html><body style='font-family:sans-serif;font-size:14px;'>"
        f"<div style='background:#c0392b;color:#fff;padding:14px 16px;"
        f"border-radius:6px;font-size:16px;font-weight:bold;'>{banner}</div>"
        f"<table style='border-collapse:collapse;margin-top:16px;width:100%;"
        f"max-width:640px;'>{row_html}</table>"
        "<p style='margin-top:16px;color:#333;'>"
        "프로그램에서 [일괄 조회]를 다시 실행하세요. "
        "작업 스케줄러의 마지막 실행 결과도 함께 확인하면 원인 파악에 도움이 됩니다."
        "</p>"
        "</body></html>"
    )


def _latest_app_log_basename():
    """현재 세션 또는 가장 최근 app_*.log 파일명. 실패하면 빈 문자열."""
    try:
        from services.logger_service import get_latest_log_file, LOG_FILE

        path = LOG_FILE if LOG_FILE and os.path.isfile(LOG_FILE) else get_latest_log_file()
        if path:
            return os.path.basename(path)
    except Exception:
        pass
    return ""


def request_gas_immediate_send(log_fn=None):
    """
    NOTIFICATION_GAS_WEBAPP_URL 이 있으면 POST로 즉시 발송을 요청합니다.
    401 등이 나도 트리거가 나중에 보내므로 예외를 밖으로 던지지 않습니다.
    """
    webapp_url = (getattr(config, "NOTIFICATION_GAS_WEBAPP_URL", "") or "").strip()
    if not webapp_url:
        if log_fn:
            log_fn("ℹ️ 즉시 발송 URL 없음 — 트리거 대기")
        return False
    try:
        import urllib.request

        req = urllib.request.Request(webapp_url, method="POST", data=b"")
        with urllib.request.urlopen(req, timeout=15) as _:
            if log_fn:
                log_fn("✅ GAS 웹 앱을 통해 이메일 즉시 발송을 요청했습니다.")
        return True
    except Exception as e:
        if log_fn:
            log_fn(f"⚠️ GAS 웹 앱 호출 실패 (트리거로 발송될 예정): {e}")
        return False


def send_failure_mail(
    sheets,
    kind,
    reason,
    run_id,
    progress=None,
    total=0,
    log_fn=None,
    started_at=None,
):
    """
    실패/취소 알림을 '알림메일' 시트에 대기 행으로 남깁니다.

    kind: "실패" | "취소"
    reason: 사람이 읽을 한 줄 사유
    run_id: make_run_id() 결과
    progress: results 딕셔너리 (success/no_update/...)
    total: 조회 대상 총 건수
    반환: True면 시트 기록 성공.
    """
    recipient = (getattr(config, "NOTIFICATION_EMAIL_ADDRESS", "") or "").strip()
    if not recipient:
        if log_fn:
            log_fn("⚠️ 수신 메일 주소가 없어 실패/취소 알림 메일을 남기지 않습니다.")
        return False

    display_started = started_at or format_started_display(run_id)
    ended_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_file = _latest_app_log_basename()
    subject = failure_subject(kind, display_started)
    body = build_failure_html(
        kind=kind,
        reason=reason,
        started_at=display_started,
        ended_at=ended_at,
        progress=progress,
        total=total,
        log_file=log_file,
    )

    try:
        ok = sheets.append_notification_mails(
            [body], recipient, subject=subject
        )
        if ok:
            if log_fn:
                log_fn(f"📧 자동조회 {kind} 알림메일 시트 기록: {subject}")
            request_gas_immediate_send(log_fn=log_fn)
            return True
        if log_fn:
            log_fn(f"❌ 자동조회 {kind} 알림메일 시트 기록 실패")
        return False
    except Exception as e:
        if log_fn:
            log_fn(f"❌ 자동조회 {kind} 알림메일 예외: {e}")
        return False


def partial_fail_subject(fail_count, captcha_count, base_time=None):
    """
    조회는 끝났지만 실패·캡차가 있을 때 결과 메일 제목.
    예: [case-ing][일부 실패 2건] case-ing 최신 업데이트 내역 (2026-12-02 08:31:19)
    """
    n = int(fail_count or 0) + int(captcha_count or 0)
    if n <= 0:
        return None
    when = base_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return f"[case-ing][일부 실패 {n}건] case-ing 최신 업데이트 내역 ({when})"
