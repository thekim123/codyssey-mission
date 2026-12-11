"""요구사항 11. AI 생성물의 사람 검토 대기열과 현황."""
from avagent.llm import sha256_json


def content_sha256(element):
    """검토 대상 산출물(전이, 기능 등 요소 하나)의 내용 해시. 키 순서와 관계없이 같은 내용이면 같다."""
    return sha256_json(element)
