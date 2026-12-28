import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from extend_app_pack import select  # noqa: E402

from test_pack_app_sft import fixture  # noqa: E402


def row(i):
    answer = json.loads(fixture()["answer"])
    answer["name"] += str(i)
    return dict.fromkeys(["source_id", "source_url", "name", "group", "receipt"], str(i)) | {
        "messages": [{}, {"content": f"鸡蛋打散炒熟{i}"}, {"content": json.dumps(answer)}]
    }


def test_extension_rejects_overlap_omission_and_incomplete_batches():
    duplicate = row(20)
    duplicate["messages"][1]["content"] = " 鸡蛋打散炒熟 0"
    omitted = row(21)
    omitted["messages"][1]["content"] = "切肉丝，下锅炒肉丝。"
    extra, reasons = select([row(0)], [duplicate, omitted, row(0)] + [row(i) for i in range(1, 10)])
    assert [r["name"] for r in extra] == list(map(str, range(1, 9)))
    assert reasons == {"overlap": 2, "semantic_review": 1, "batch_remainder": 1}
