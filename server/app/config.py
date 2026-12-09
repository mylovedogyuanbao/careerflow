"""运行配置：读 server/.env（不提交），环境变量优先。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # server/


def _load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


_ENV = _load_env(Path(os.environ.get("YY_ENV_FILE", ROOT / ".env")))


def get(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key) or _ENV.get(key) or default


DATA_DIR = Path(get("YY_DATA_DIR", str(ROOT / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_URL = get("YY_DB_URL", f"sqlite:///{DATA_DIR / 'yingyue.db'}")
LOG_DIR = Path(get("YY_LOG_DIR", str(DATA_DIR / "logs")))

# 授权码加密密钥：与数据库分开存放（02 §2.3.9）。没有就在首次启动时生成到 key 文件。
KEY_FILE = Path(get("YY_KEY_FILE", str(DATA_DIR / "secret.key")))

# 大模型：DeepSeek deepseek-flash，兼容 OpenAI 接口
LLM_BASE_URL = get("LLM_BASE_URL", "https://api.deepseek.com")
LLM_API_KEY = get("LLM_API_KEY")
LLM_MODEL = get("LLM_MODEL", "deepseek-flash")
# 关闭思考的写法：deepseek → thinking.type=disabled；flag → 百炼 enable_thinking；template → vLLM chat_template_kwargs
LLM_THINKING_STYLE = get("LLM_THINKING_STYLE", "deepseek")
LLM_LABEL = get("LLM_LABEL", f"DeepSeek {LLM_MODEL}")  # App「访问状态」页显示的服务名
LLM_TIMEOUT = float(get("LLM_TIMEOUT", "40"))

# 邮箱同步
SYNC_INTERVAL = int(get("YY_SYNC_INTERVAL", "120"))  # 秒；首周预研：2 分钟一轮
NOOP_INTERVAL = int(get("YY_NOOP_INTERVAL", "45"))  # 163 空闲 60～90 秒会被断开
BACKFILL_DAYS = int(get("YY_BACKFILL_DAYS", "30"))
BACKFILL_MAX = int(get("YY_BACKFILL_MAX", "200"))
MAIL_SYNC_ENABLED = get("YY_MAIL_SYNC", "1") == "1"
AGENT_ENABLED = get("YY_AGENT", "1") == "1"  # 测试中关闭，按需同步执行
IDLE_ENABLED = get("YY_IDLE", "1") == "1"  # 收件箱 IDLE；服务器不支持时自动退回轮询

# 同意说明的版本号；文本改了要升版本并重新征得同意
CONSENT_VERSION = "2026-12-08.1"  # 同意说明有实质修改时更新；新绑定须同意最新版本

TZ_NAME = "Asia/Shanghai"


def revision() -> str | None:
    """线上版本：部署脚本写在 server/REVISION（"提交号 部署时间"）；本地开发没有此文件。"""
    f = ROOT / "REVISION"
    if not f.exists():
        return None
    return f.read_text(encoding="utf-8").strip() or None
