import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import render_dependency_review as view  # noqa: E402


def unpack(html):
    return json.loads(html.split('id="payload">')[1].split("</script>")[0])


def test_escape_binding_and_exclusive(tmp_path):
    text = "</script><img src=x onerror=alert(1)>"
    payload = dict(scope="review", items=[dict(key="a", source=text)], binding="a")
    path = tmp_path / "review.html"
    view.write(path, payload)
    html = path.read_text()
    assert text not in html and "innerHTML" not in html
    assert unpack(html)["items"] == payload["items"]
    assert unpack(html)["version"] != unpack(view.render(dict(payload, binding="b")))["version"]
    with pytest.raises(FileExistsError):
        view.write(path, payload)


@pytest.mark.skipif(not shutil.which("node"), reason="requires node")
def test_import_validator():
    validator = view.HTML.split("function validate(p)")[1].split('el("load").onchange')[0]
    script = (
        """
const assert=require("node:assert/strict"),items=[{key:"a"}],scope="review",version="1";
function validate(p)"""
        + validator
        + """
const p={scope,version,entries:[{key:"a",choice:"正常并行",note:"很好"}]};
assert.deepEqual(validate(p),p.entries);
for(const change of [{scope:"gold"},{version:"2"},{entries:[]},{entries:[{...p.entries[0],key:"b"}]},
 {entries:[{...p.entries[0],choice:"随意"}]},{entries:[{...p.entries[0],note:1}]}]) {
 assert.throws(()=>validate({...p,...change}));
}
"""
    )
    subprocess.run(["node", "-e", script], check=True)
