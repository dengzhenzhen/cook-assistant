"""Export T07 versioned Pydantic JSON Schemas."""

import json
from pathlib import Path

from recipe_distillation.output_contract import DirectOutput, LayeredOutput

folder = Path("finetuning/schemas")
folder.mkdir(exist_ok=True)
for name, model in (("direct-v1", DirectOutput), ("layered-v1", LayeredOutput)):
    path = folder / f"{name}.schema.json"
    path.write_text(json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2) + "\n")
    print(path)
