import json
import re
from datetime import datetime, timedelta

from langchain_core.tools import tool
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.user import User
from app.schemas.reservation import ReservationCreateRequest
from app.services import equipment_service, kb_service, lab_service, reservation_service


def _to_date(value) -> str:
    """把模型给出的各种日期写法归一成 YYYY-MM-DD。"""
    if value is None:
        return ""
    text = str(value).strip()
    today = datetime.now().date()
    if text in ("今天", "今日"):
        return today.strftime("%Y-%m-%d")
    if text in ("明天", "明日"):
        return (today + timedelta(days=1)).strftime("%Y-%m-%d")
    if text in ("后天",):
        return (today + timedelta(days=2)).strftime("%Y-%m-%d")
    match = re.match(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", text)
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return text


def _to_clock(value) -> str:
    """把模型给出的时间写法归一成 HH:mm。"""
    if value is None:
        return ""
    text = str(value).strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{1,2})", text)
    if match:
        return f"{int(match.group(1)):02d}:{int(match.group(2)):02d}"
    match = re.fullmatch(r"(\d{1,2})点(?:(\d{1,2})分?)?", text)
    if match:
        return f"{int(match.group(1)):02d}:{int(match.group(2) or 0):02d}"
    match = re.fullmatch(r"(上午|下午|晚上|中午)(\d{1,2})点?(?:(\d{1,2})分?)?", text)
    if match:
        hour = int(match.group(2))
        minute = int(match.group(3) or 0)
        if match.group(1) in ("下午", "晚上") and hour < 12:
            hour += 12
        return f"{hour:02d}:{minute:02d}"
    return text


def _to_int_or_none(value):
    """把 lab_id / equipment_id 归一成整数或 None。"""
    if value is None or str(value).strip() in ("", "无", "None", "null"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_tools(db: Session, current_user: User):

    @tool
    def search_lab_docs(query: str) -> str:
        """根据用户的提问检索知识库"""
        try:
            return kb_service.search(query) or "没有检索到相关的资料"
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @tool
    def list_open_labs(keywords: str = "") -> str:
        """查询开放的实验室列表"""
        try:
            keywords = keywords.strip() or None
            page = lab_service.get_lab_page_list(
                db, page=1, page_size=10, keywords=keywords, status=1
            )
            rows = [
                {
                    "id": item.id,
                    "name": item.name,
                    "location": item.location,
                    "capacity": item.capacity,
                    "open_time": item.open_time,
                    "close_time": item.close_time,
                }
                for item in page.list
            ]
            return json.dumps({"total": page.total, "labs": rows}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @tool
    def list_lab_equipments(lab_id: int, keywords: str = "") -> str:
        """查询某个实验室的设备列表"""
        try:
            keywords = keywords.strip() or None
            page = equipment_service.get_equipment_page_list(
                db, page=1, page_size=10, lab_id=int(lab_id), keywords=keywords
            )
            rows = [
                {
                    "id": item.id,
                    "name": item.name,
                    "lab_id": item.lab_id,
                    "lab_name": item.lab_name,
                    "sepc": item.spec,
                    "quantity": item.quantity,
                    "status": item.status,
                }
                for item in page.list
            ]
            return json.dumps(
                {"total": page.total, "equipments": rows}, ensure_ascii=False
            )
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @tool
    def create_lab_reservation(
        lab_id: str | int,
        date: str,
        start_time: str,
        end_time: str,
        equipment_id: str | int | None = None,
        remark: str | None = None,
    ) -> str:
        """创建预约单预约实验室或设备。

        lab_id 必须是实验室 ID（整数）；date 用 YYYY-MM-DD；
        start_time / end_time 用 24 小时制 HH:mm；equipment_id 是设备 ID，
        只预约实验室时留空。
        """
        print(
            f"[AI-TOOL] 收到预约参数: lab_id={lab_id!r}, date={date!r}, "
            f"start={start_time!r}, end={end_time!r}, equipment_id={equipment_id!r}"
        )
        try:
            normalized_lab_id = _to_int_or_none(lab_id)
            if normalized_lab_id is None:
                return json.dumps(
                    {"ok": False, "error": "缺少有效的实验室 ID（lab_id）"},
                    ensure_ascii=False,
                )

            data = ReservationCreateRequest(
                lab_id=normalized_lab_id,
                equipment_id=_to_int_or_none(equipment_id),
                date=_to_date(date),
                start_time=_to_clock(start_time),
                end_time=_to_clock(end_time),
                remark=remark,
            )
            reservation_service.create_reservation(db, current_user, data)
            print(
                f"[AI-TOOL] 落库成功: lab={data.lab_id} {data.date} "
                f"{data.start_time}-{data.end_time}"
            )
            return json.dumps(
                {
                    "ok": True,
                    "message": "预约已提交，请等待管理员审核",
                    "lab_id": data.lab_id,
                    "equipment_id": data.equipment_id,
                    "date": data.date,
                    "start_time": data.start_time,
                    "end_time": data.end_time,
                },
                ensure_ascii=False,
            )
        except BusinessException as exc:
            print(f"[AI-TOOL] 业务校验失败: {exc.message}")
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)
        except Exception as exc:
            print(f"[AI-TOOL] 未预期异常: {type(exc).__name__}: {exc}")
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @tool
    def get_today() -> str:
        """获取服务器当前的日期  2026-09-20"""
        now = datetime.now()
        return now.strftime("%Y-%m-%d")

    return [
        search_lab_docs,
        list_open_labs,
        list_lab_equipments,
        create_lab_reservation,
        get_today,
    ]
