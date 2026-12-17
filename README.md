# MTroom · 实验室预约系统

一个前后端分离的实验室预约管理系统，支持实验室与设备管理、预约申请与审核，并内置一个基于大模型的 AI 预约助手。

## 功能概览

- 用户注册 / 登录（JWT 鉴权），区分学生与管理员角色
- 实验室管理：名称、位置、容纳人数、开放时间、封面图、开放状态
- 设备管理：归属于实验室的设备、规格、数量、状态
- 预约管理：提交预约、管理员审核（通过 / 拒绝）、取消、我的预约
- 预约过期自动扫描（服务启动时的后台异步任务）
- 文件上传与静态资源访问（`/uploads`）
- 个人信息与密码修改
- AI 助手：对话式查询与预约，结合本地知识库（RAG）与工具调用

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | Python 3.12、FastAPI、SQLAlchemy 2、MySQL（PyMySQL）、PyJWT、bcrypt |
| AI | LangChain / LangGraph、OpenAI 兼容接口、Chroma 向量库、BAAI/bge-small-zh-v1.5 |
| 前端 | Vue 3、Vite、Vue Router、Element Plus、Axios、marked + DOMPurify |

## 目录结构

```
MTroom/
├── backend/
│   ├── app/
│   │   ├── api/          # 路由层（auth / user / lab / equipment / reservation / files / ai）
│   │   ├── models/       # SQLAlchemy 数据模型
│   │   ├── schemas/      # Pydantic 请求与响应模型
│   │   ├── services/     # 业务逻辑、AI 助手、知识库检索
│   │   ├── common/       # 统一响应与异常处理
│   │   └── utils/        # JWT、密码加密
│   ├── data/
│   │   ├── kb/           # 知识库 Markdown 文档
│   │   └── chroma/       # Chroma 持久化目录（自动生成）
│   ├── uploads/          # 上传文件（自动生成）
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── api/          # 接口封装
    │   ├── views/        # 页面
    │   ├── components/   # 组件
    │   ├── layouts/      # 布局
    │   ├── router/       # 路由
    │   └── utils/        # 请求封装与登录态
    └── package.json
```

## 环境要求

- Python 3.12
- Node.js `^22.18.0 || >=24.12.0`
- MySQL 8.x（项目默认使用 MySQL，也可自行替换为其他 SQLAlchemy 支持的数据库）

## 后端启动

1. 创建数据库：

```sql
CREATE DATABASE mtagent DEFAULT CHARACTER SET utf8mb4;
```

2. 安装依赖：

```bash
cd backend
python -m venv .venv
# Windows
.venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` 只列出了基础依赖，AI 助手部分还需要额外安装：

```bash
pip install chromadb langchain-core langchain-openai langgraph openai sentence-transformers
```

3. 配置环境变量：在 `backend/` 下新建 `.env`（该文件已被 `.gitignore` 忽略，不要提交）：

```dotenv
# 数据库连接
DATABASE_URL=mysql+pymysql://用户名:密码@127.0.0.1:3306/mtagent

# JWT
JWT_SECRET_KEY=请替换为随机长字符串
JWT_EXPIRE_HOURS=24
JWT_ALGORITHM=HS256

# 大模型（OpenAI 兼容接口）
LLM_API_KEY=你的APIKey
LLM_BASE_URL=https://你的接口地址/v1
LLM_MODEL=模型名称
```

4. 启动服务（默认 8000 端口）：

```bash
uvicorn app.main:app --reload --port 8000
```

启动时会自动建表（`Base.metadata.create_all`），并预热向量库。首次运行会自动下载 embedding 模型 `BAAI/bge-small-zh-v1.5`（通过 hf-mirror），需要几分钟；如果没有 `backend/data/kb/` 目录，请自行创建并放入 Markdown 知识库文档，系统会据此构建向量索引。

## 前端启动

```bash
cd frontend
npm install
npm run dev
```

访问 http://localhost:5173 。Vite 已将 `/api` 与 `/uploads` 代理到 `http://127.0.0.1:8000`，后端保持默认端口即可。如需修改后端地址，可在 `frontend/.env.development` 中设置 `VITE_API_BASE_URL`。

打包生产版本：

```bash
npm run build
```

## 使用说明

- 首次使用时通过 `/register` 注册账号，注册后的角色默认为学生。
- 管理员功能（实验室、设备、用户管理、预约审核）需要 `users.role` 为 `admin`，可在数据库中手动把某个账号的角色改为 `admin` 后重新登录体验。
- 后端所有接口统一挂在 `/api` 前缀下，交互文档可通过 FastAPI 自带的 `/docs` 查看。

## 说明

- `backend/.env`、`backend/.venv`、`backend/uploads`、`backend/data`、`frontend/node_modules`、`frontend/dist` 均不纳入版本管理，克隆后需按上文自行准备。
- AI 助手的对话与预约能力依赖大模型接口，未配置 `LLM_API_KEY` 时相关功能不可用。