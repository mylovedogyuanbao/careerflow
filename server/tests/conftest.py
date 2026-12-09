import os
import tempfile

os.environ.setdefault("YY_DATA_DIR", tempfile.mkdtemp(prefix="yy-test-"))
os.environ["YY_MAIL_SYNC"] = "0"
os.environ["YY_AGENT"] = "0"
# 测试替换了所有大模型调用；填占位配置，使没有 .env 的环境也走"大模型可用"分支
os.environ.setdefault("LLM_BASE_URL", "http://llm.invalid/v1")
os.environ.setdefault("LLM_API_KEY", "test-placeholder")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_network_llm(monkeypatch):
    """单元测试不联网：大模型辅助归并默认判为新岗位（需要时在测试里另行替换）。"""
    from app import llm
    monkeypatch.setattr(llm, "match_job", lambda *a, **k: {"decision": "new", "job_id": None, "reason": "测试"})
    monkeypatch.setattr(llm, "chat_tools", lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("测试中不联网")))
