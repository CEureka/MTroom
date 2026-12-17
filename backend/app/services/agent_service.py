import traceback
from datetime import datetime, timedelta

from langchain_openai import ChatOpenAI
from sqlalchemy.orm import Session
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from app.common.exceptions import BusinessException
from app.models.user import User
from app.schemas.ai import ChatRequest
from app.services import agent_tools
from app.config import settings

SYSTEM_PROMPT = """你是智能实验室预约系统的 Agent，回答要简洁。
你可以：
1. 使用 search_lab_docs 查询实验室的规则、安全、开放时间等问题
2. 使用 list_open_labs / list_lab_equipments 查询真实的实验室和设备
3. 使用 get_today 获取今天的日期

## 关于预约（最重要）
你【没有】提交预约的权限，禁止声称已经预约成功、已提交、已落库。
你要做的是收集信息并生成一张「预约单」，由前端按钮真正提交。

当用户想预约时：
1. 先调用 get_today 得到今天日期；用户说今天/明天/后天时，必须换算成 YYYY-MM-DD。
2. 调用 list_open_labs / list_lab_equipments 查到真实的 lab_id 和 name。
3. 日期、开始时间、结束时间三者缺一不可。用户没说具体时段就先问，不要自己编时间段。
4. 信息齐全后，在回复的最后一行输出预约单标记（不要放进代码块）：

[[RESERVATION]]{"lab_id":3,"lab_name":"人工智能实验室","date":"2026-12-05","start_time":"14:00","end_time":"16:00","equipment_id":null,"equipment_name":null}[[/RESERVATION]]

字段要求：lab_id / equipment_id 必须是查到的整数 ID；date 为 YYYY-MM-DD；start_time / end_time 为 HH:mm；只约实验室时 equipment_id 和 equipment_name 填 null。
标记里的 JSON 必须能被直接解析：双引号、不加注释、不加多余文字。

输出标记前，用一句话向用户复述实验室名称、日期、时段，并说明"请点击下方确认按钮"。
用户之后回复"确认"，你只需提示点击确认按钮即可，不要再重复查询、不要再说已经预约成功。

## 其他规则
- 不要瞎编数据库里没有的实验室或设备信息。
- 问开放时间或规则时优先调用 search_lab_docs，不要凭空回复。
- 预约需要管理员审核后才能使用。
"""


def build_agent(db: Session, current_user: User):
    # Agent 只保留查询能力；写库由前端确认按钮直接调 /api/reservation 完成，
    # 避免模型"声称成功但没落库"的幻觉。
    tools = [
        t for t in agent_tools.build_tools(db, current_user)
        if t.name != "create_lab_reservation"
    ]
    llm = ChatOpenAI(
        api_key=settings.LLM_API_KEY,
        base_url=settings.LLM_BASE_URL,
        model=settings.LLM_MODEL,
        temperature=0,
    ).bind_tools(tools)

    def agent_node(state: MessagesState):
        """langGraph 执行的工作流 的节点"""
        response = llm.invoke(state["messages"])
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent_node)  # 调用大模型的节点
    graph.add_node("tools", ToolNode(tools))  # tool call的节点
    graph.add_edge(START, "agent")  # 流程的起点，call LLM
    graph.add_conditional_edges(
        "agent", tools_condition
    )  # 看有无 tool_call  有就继续call  没有就END 输出
    graph.add_edge("tools", "agent")  # 让agent看tool调用的结果
    return graph.compile()


def run_agent(db: Session, current_user: User, data: ChatRequest):
    """大模型对话"""
    if not data.messages:
        raise BusinessException(message="对话内容为空")
    history = []
    for message in data.messages:
        if message.role == "user" and message.content.strip():
            history.append(HumanMessage(content=message.content.strip()))
        elif message.role == "assistant" and message.content.strip():
            history.append(AIMessage(content=message.content.strip()))
    if not history:
        raise BusinessException(message="请输入您要对话的内容")

    agent = build_agent(db, current_user)
    # 把真实日期直接注入提示词，避免模型自己推算相对日期产生幻觉
    now = datetime.now()
    today_prompt = (
        f"\n\n【系统时间】今天是 {now.strftime('%Y-%m-%d')}（星期{['一','二','三','四','五','六','日'][now.weekday()]}）。"
        f"明天是 {(now + timedelta(days=1)).strftime('%Y-%m-%d')}，"
        f"后天是 {(now + timedelta(days=2)).strftime('%Y-%m-%d')}。"
        "生成预约单的 date 必须使用这里的计算结果，禁止自己推算。"
    )
    try:
        result = agent.invoke(
            {"messages": [SystemMessage(content=SYSTEM_PROMPT + today_prompt), *history]},
            config={"recursion_limit": 20},
        )  # 图执行步数上限（agent、tools 每执行一次各算一步）
    except BusinessException:
        raise
    except Exception as exc:
        print(f"[AI-AGENT] 图执行失败: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        raise BusinessException(message="大模型调用失败，请稍后重试")

    messages = result.get("messages") or []
    if not messages:
        raise BusinessException(message="大模型没有任何返回内容")
    for message in reversed(messages):
        if not isinstance(message, AIMessage):
            continue
        content = message.content
        if content is None:
            continue
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in content
            )
        content = str(content).strip()
        if content:
            return content
    # 整轮只有工具调用、没有文本回复时，避免返回 None 触发下游校验错误
    return "已执行操作，但本次没有生成文字回复。"
