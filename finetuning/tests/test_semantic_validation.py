import copy
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from cook_scheduler.engine import generate_plan
from cook_scheduler.models import ContinuousGroup, Request, ResourceHold, Task

from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.output_contract import (
    DirectOutput,
    LayeredOutput,
    convert_direct,
    convert_layered,
)
from recipe_distillation.semantic_validation import validate_candidate

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())


def span(text, quote):
    start = text.index(quote)
    return {"start": start, "end": start + len(quote), "quote": quote}


def reanchor(value, text, old, new):
    if isinstance(value, dict):
        if {"start", "end", "quote"} <= value.keys():
            return span(text, value["quote"].replace(old, new))
        return {key: reanchor(item, text, old, new) for key, item in value.items()}
    if isinstance(value, list):
        return [reanchor(item, text, old, new) for item in value]
    return value


def candidate(text=None, output=None, route="direct"):
    text = text or PAIR["source_text"]
    output = output or copy.deepcopy(PAIR[route])
    parsed = DirectOutput.model_validate(output) if route == "direct" else LayeredOutput.model_validate(output)
    recipe = convert_direct(text, parsed) if route == "direct" else convert_layered(text, parsed)
    return {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
            "training_eligible": False, "route": route,
            "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
            "output": output, "converted_recipe": recipe.model_dump(mode="json")}


def test_both_routes_remain_pending_human_review():
    for route in ("direct", "layered"):
        result = validate_candidate(PAIR["source_text"], candidate(route=route))
        assert result["status"] in {"semantic_pass", "review_required"}
        assert result["destination"] == "human_review"
        assert result["training_eligible"] is False
        assert result["feasibility"] == "feasible"


def test_wrong_step_number_is_rejected_even_when_quote_contains_matching_duration():
    old, new = "翻炒2分钟", "翻炒1分钟后焖2分钟"
    text = PAIR["source_text"].replace(old, new)
    output = reanchor(copy.deepcopy(PAIR["direct"]), text, old, new)
    result = validate_candidate(text, candidate(text, output))
    assert result["status"] == "label_invalid"
    assert result["destination"] == "quarantine"
    assert any(issue["code"] == "duration_wrong_operation" for issue in result["issues"])


def test_negated_ingredient_is_rejected_despite_matching_quantity():
    old, new = "鸡蛋2个", "不要鸡蛋2个"
    text = PAIR["source_text"].replace(old, new)
    output = reanchor(copy.deepcopy(PAIR["layered"]), text, old, new)
    result = validate_candidate(text, candidate(text, output, "layered"))
    assert result["status"] == "label_invalid"
    assert any(issue["code"] == "negated_ingredient" for issue in result["issues"])


def test_continuity_needs_all_operation_evidence_not_just_a_cue():
    text = PAIR["source_text"] + " 翻炒后立即装盘。"
    output = copy.deepcopy(PAIR["direct"])
    output["recipe"]["continuous_groups"] = [{"task_ids": ["cut", "fry"]}]
    output["claims"].append({"path": "continuous_groups[0]", "state": "explicit",
                             "evidence": [span(text, "翻炒后立即装盘")]})
    result = validate_candidate(text, candidate(text, output))
    assert result["status"] == "label_invalid"
    assert any(issue["code"] == "continuity_operations_missing" for issue in result["issues"])


def test_unknown_reference_and_cycle_are_quarantined():
    unknown = copy.deepcopy(PAIR["direct"])
    unknown["recipe"]["tasks"][0]["dependencies"] = ["absent"]
    unknown["claims"].append({"path": "tasks[0].dependencies[0]", "state": "explicit",
                              "evidence": [span(PAIR["source_text"], "切好番茄、打好鸡蛋后")]})
    base = candidate()
    base["output"] = unknown
    result = validate_candidate(PAIR["source_text"], base)
    assert result["status"] == "label_invalid"
    assert result["issues"][0]["code"] == "unknown_reference"

    cycle = copy.deepcopy(unknown)
    cycle["recipe"]["tasks"][0]["dependencies"] = ["fry"]
    base["output"] = cycle
    result = validate_candidate(PAIR["source_text"], base)
    assert result["status"] == "label_invalid"
    assert result["issues"][0]["code"] == "dependency_cycle"


def test_contradicted_dependency_is_rejected():
    text = PAIR["source_text"] + " 翻炒后再切番茄。"
    output = copy.deepcopy(PAIR["direct"])
    claim = next(item for item in output["claims"]
                 if item["path"] == "tasks[2].dependencies[0]")
    claim["evidence"] = [span(text, "翻炒后再切番茄")]
    result = validate_candidate(text, candidate(text, output))
    assert result["status"] == "label_invalid"
    assert any(item["code"] == "dependency_order_contradicted" for item in result["issues"])


def test_evidence_mismatch_and_resource_shortage_are_distinct():
    bad = candidate()
    bad["output"]["claims"][0]["evidence"][0]["start"] += 1
    result = validate_candidate(PAIR["source_text"], bad)
    assert result["status"] == "label_invalid"
    assert result["feasibility"] == "not_checked"
    shortage = validate_candidate(PAIR["source_text"], candidate(), capacities={"wok": 0})
    assert shortage["status"] != "label_invalid"
    assert shortage["feasibility"] == "insufficient_resources"


def test_wrong_ingredient_unit_and_unknown_equipment_are_quarantined():
    wrong_unit = candidate()
    wrong_unit["output"]["recipe"]["ingredients"][0]["unit"] = "只"
    result = validate_candidate(PAIR["source_text"], wrong_unit)
    assert result["status"] == "label_invalid"
    assert result["issues"][0]["code"] == "numeric_unsupported"

    unknown_resource = candidate()
    unknown_resource["output"]["recipe"]["tasks"][2]["resources"] = {"alien_cooker": 1}
    resource_claim = next(item for item in unknown_resource["output"]["claims"]
                          if item["path"] == "tasks[2].resources.wok")
    resource_claim["path"] = "tasks[2].resources.alien_cooker"
    result = validate_candidate(PAIR["source_text"], unknown_resource)
    assert result["status"] == "label_invalid"
    assert result["issues"][0]["code"] == "resource_invalid"


def test_hold_and_task_wok_double_count_is_rejected():
    text = PAIR["source_text"] + " 炒锅翻炒后一直占用。"
    output = copy.deepcopy(PAIR["direct"])
    output["recipe"]["holds"] = [{"resource": "wok", "quantity": 1,
                                  "start_task": "fry", "end_task": "fry"}]
    output["claims"].append({"path": "holds[0]", "state": "explicit",
                             "evidence": [span(text, "炒锅翻炒后一直占用")]})
    base = candidate()
    base["output"] = output
    result = validate_candidate(text, {**base, "raw_hash": hashlib.sha256(text.encode()).hexdigest()})
    assert result["status"] == "label_invalid"
    assert result["issues"][0]["code"] == "resource_double_count"


def test_scheduler_soaking_and_preparation_can_overlap_before_hot_group():
    tasks = [
        Task(id="soak_mushroom", recipe_id="chicken", name="泡发香菇",
             duration_seconds=600, attention_type="passive"),
        Task(id="cut_chicken", recipe_id="chicken", name="切鸡块",
             duration_seconds=120),
        Task(id="fry", recipe_id="chicken", name="热锅翻炒", duration_seconds=60,
             dependencies=["cut_chicken"], resources={"wok": 1}),
        Task(id="braise", recipe_id="chicken", name="加入香菇焖煮", duration_seconds=300,
             dependencies=["soak_mushroom"], resources={"wok": 1}),
    ]
    request = Request(tasks=tasks, capacities={"wok": 1}, cook_count=1,
                      continuous_groups=[ContinuousGroup(task_ids=["fry", "braise"])])
    plan = generate_plan(request, time_limit_seconds=2)
    by_id = {task.task_id: task for task in plan.tasks}
    assert by_id["soak_mushroom"].start_seconds <= by_id["cut_chicken"].start_seconds
    assert by_id["fry"].start_seconds >= by_id["soak_mushroom"].end_seconds
    assert by_id["braise"].start_seconds == by_id["fry"].end_seconds


def test_scheduler_rice_soak_external_dependency_precedes_heat():
    tasks = [
        Task(id="soak_rice", recipe_id="rice", name="浸泡米", duration_seconds=300,
             attention_type="passive"),
        Task(id="heat", recipe_id="rice", name="加热锅", duration_seconds=30),
        Task(id="cook", recipe_id="rice", name="下米煮饭", duration_seconds=600,
             dependencies=["soak_rice"]),
    ]
    plan = generate_plan(Request(tasks=tasks, capacities={}, cook_count=1,
                                 continuous_groups=[ContinuousGroup(task_ids=["heat", "cook"])]),
                         time_limit_seconds=2)
    by_id = {task.task_id: task for task in plan.tasks}
    assert by_id["heat"].start_seconds >= by_id["soak_rice"].end_seconds


def test_scheduler_cross_step_wok_hold_blocks_other_wok_use():
    tasks = [
        Task(id="acquire", recipe_id="braise", name="热锅", duration_seconds=30),
        Task(id="braise", recipe_id="braise", name="焖鸡", duration_seconds=300,
             dependencies=["acquire"], attention_type="passive"),
        Task(id="release", recipe_id="braise", name="盛出", duration_seconds=30,
             dependencies=["braise"]),
        Task(id="other", recipe_id="side", name="炒配菜", duration_seconds=50,
             resources={"wok": 1}),
    ]
    plan = generate_plan(Request(tasks=tasks, capacities={"wok": 1}, cook_count=1,
                                 holds=[ResourceHold(resource="wok", start_task="acquire",
                                                     end_task="release")]),
                         time_limit_seconds=2)
    by_id = {task.task_id: task for task in plan.tasks}
    assert (by_id["other"].end_seconds <= by_id["acquire"].start_seconds or
            by_id["other"].start_seconds >= by_id["release"].end_seconds)


def test_queue_tracks_mismatched_source_and_unsupported_candidate_version(tmp_path):
    database = tmp_path / "candidates.sqlite"
    db = DataStore(database)
    text = PAIR["source_text"]
    source = SourceInput(source_id="fixture", family_id="fixture", url="https://example.org/fixture",
                         fetched_at=datetime.now(timezone.utc), license_basis="self-authored test",
                         raw_text=text)
    version, _ = db.import_source(source)
    for suffix, change in (("mismatch", {"source_id": "other"}),
                           ("unknown-version", {"candidate_version": "t08-next"})):
        task = db.create_task("fixture", version, TaskMode.RETRIEVE_BY_NAME, f"t08-{suffix}")
        assert db.claim_stage(task, "clean")
        db.complete_stage(task, "clean", {"text": text})
        assert db.claim_stage(task, "labeled")
        label = {**candidate(), "source_id": "fixture", "source_version": version,
                 "clean_hash": hashlib.sha256(text.encode()).hexdigest(),
                 "provider_mode": "SIMULATED", **change}
        db.complete_stage(task, "labeled", {"label": label, "teacher_model": "fixture",
                                             "prompt_version": "fixture", "evidence": [],
                                             "estimated_fields": []})
    db.close()
    script = Path(__file__).resolve().parents[1] / "scripts/validate_candidates.py"
    output = tmp_path / "t09"
    result = subprocess.run([sys.executable, str(script), "--database", str(database),
                             "--output-root", str(output), "--version", "fixture-v1"],
                            capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["candidate_count"] == 2
    rows = [json.loads(line) for line in (output / "fixture-v1/quarantine.jsonl").read_text().splitlines()]
    assert len(rows) == 2
    assert {row["issues"][0]["code"] for row in rows} == {
        "candidate_source_mismatch", "candidate_version_unsupported"}
    assert all(row["training_eligible"] is False for row in rows)


def test_repeated_actions_and_overlap_require_review():
    from recipe_distillation.semantic_validation import RULE_VERSION, _relation_status

    assert RULE_VERSION == "t09-1.4"
    for quote, before, after in [
        ("煮汤再煮一会", "煮", "煮"),
        ("煮好再煮", "煮好", "煮"),
        ("煮汤", "将把", "煮"),
        ("煮汤", "煮", "  "),
        ("先翻炒再装盘", "炒", "翻炒"),
        ("先翻炒再装盘", "翻炒", "炒"),
        ("切片装盘", "切片", "片装"),
    ]:
        assert _relation_status([{"quote": quote}], before, after) == "uncertain"
    assert _relation_status([{"quote": "切片装盘"}], "切片", "装盘") == "supported"
    assert _relation_status([{"quote": "切片装盘"}], "装盘", "切片") == "contradicted"


def test_explicit_missing_edge_reviews_both_routes_without_mutation():
    text = PAIR["source_text"]
    for route in ("direct", "layered"):
        for keep in (0, 1):
            output = copy.deepcopy(PAIR[route])
            if route == "direct":
                output["recipe"]["tasks"][2]["dependencies"] = ["cut"][:keep]
                output["claims"] = [c for c in output["claims"] if ".dependencies" not in c["path"]
                                    or keep and c["path"].endswith("dependencies[0]")]
            else:
                step = output["steps"][2]
                step["dependencies"] = step["dependencies"][:keep]
            envelope = candidate(text, output, route)
            original = copy.deepcopy(envelope)
            result = validate_candidate(text, envelope)
            assert result["status"] == "review_required"
            issue, = [x for x in result["issues"] if x["code"] == "explicit_dependency_missing"]
            assert issue["field_path"] == ("tasks" if route == "direct" else "steps") + "[2].dependencies"
            assert issue["evidence"] == [span(text, "切好番茄、打好鸡蛋后，立即用炒锅翻炒2分钟")]
            assert envelope == original


def test_explicit_edges_allow_transitive_paths_and_skip_ambiguous_clauses():
    from types import SimpleNamespace

    from recipe_distillation.semantic_validation import missing_explicit_edges

    def task(name, dependencies=()):
        return SimpleNamespace(id=name, name=name, dependencies=dependencies)

    recipe = SimpleNamespace(name="煎鱼", tasks=[task("腌制"), task("沥干", ["腌制"]), task("煎制")])
    text = "腌制完成后再煎制"
    assert missing_explicit_edges(text, recipe)[0]["evidence"] == [span(text, text)]
    for sentence in ("腌制。煎制。", "同时腌制完成后再煎制", "分别腌制完成后再煎制",
                     "不要腌制完成后再煎制", "腌制、腌制完成后再煎制", "菜名：腌制完成后再煎制"):
        assert not missing_explicit_edges(sentence, recipe)
    recipe.tasks[-1].dependencies = ["沥干"]
    assert not missing_explicit_edges(text, recipe)
    recipe.tasks[-1].dependencies = []
    recipe.name = text
    assert not missing_explicit_edges(text, recipe)
    recipe.name = "煎鱼"
    recipe.tasks.append(task("腌制好"))
    assert not missing_explicit_edges(text, recipe)


def test_source_confirmed_preparation_edges_need_unique_actions_and_matching_notes():
    from types import SimpleNamespace

    from recipe_distillation.semantic_validation import missing_explicit_edges

    def task(name, notes=""):
        return SimpleNamespace(id=name, name=name, notes=notes, dependencies=[])

    for text, before, after in [
        ("腌制一小时。\n3. 入电饭煲，按下按键。", task("腌制"), task("启动电饭煲", "把腌制好的食材放入电饭煲")),
        ("浸泡15分钟后下锅。", task("浸泡"), task("下锅", "浸泡过的豆子下锅")),
        ("加入少许盐（也可以不加）把鸡蛋打散。加入温水搅拌均匀。", task("打散鸡蛋"), task("混合蛋液与温水")),
        ("将鸡蛋打散至起泡。\n2. 加入温水，搅拌均匀。", task("打散鸡蛋"), task("混合蛋液与温水")),
    ]:
        recipe = SimpleNamespace(name="测试", tasks=[before, after])
        issue, = missing_explicit_edges(text, recipe)
        evidence, = issue["evidence"]
        assert text[evidence["start"]:evidence["end"]] == evidence["quote"]
        assert issue["field_path"] == "tasks[1].dependencies"
        assert not missing_explicit_edges("同时" + text, recipe)
        assert not missing_explicit_edges("不要" + text, recipe)
        recipe.tasks.append(copy.deepcopy(before))
        assert not missing_explicit_edges(text, recipe)
        recipe.tasks.pop()
        after.dependencies = [before.id]
        assert not missing_explicit_edges(text, recipe)
    recipe.tasks = [task("腌制"), task("启动电饭煲", "另取大米煮饭")]
    assert not missing_explicit_edges("腌制一小时。启动电饭煲。", recipe)


def test_timed_preparation_and_literal_appliance_action_without_repeated_notes():
    from types import SimpleNamespace

    from recipe_distillation.semantic_validation import missing_explicit_edges

    prep = SimpleNamespace(id="a", name="腌制一小时", notes="", duration_seconds=3600, dependencies=[])
    cook = SimpleNamespace(id="b", name="入电饭煲并启动", notes="将鸡放入电饭煲", dependencies=[])
    recipe = SimpleNamespace(name="测试", tasks=[prep, cook])
    text = "腌制一小时。\n3. 入电饭煲，按下煲饭按键。"
    assert missing_explicit_edges(text, recipe)[0]["field_path"] == "tasks[1].dependencies"
    assert not missing_explicit_edges("腌制一小时。同时将大米放入电饭煲。", recipe)
    assert not missing_explicit_edges("腌制半小时后入电饭煲。", recipe)
    cook.notes = "另取大米放入电饭煲"
    assert not missing_explicit_edges(text, recipe)
    cook.notes = ""
    cook.dependencies = ["a"]
    assert not missing_explicit_edges(text, recipe)


def test_blanching_requires_unambiguous_source_and_task_ingredient_and_no_existing_path():
    from types import SimpleNamespace

    from recipe_distillation.semantic_validation import missing_explicit_edges

    def task(name, notes=""):
        return SimpleNamespace(name=name, id=name, notes=notes, dependencies=[])

    prep = task("鲜笋洗净过水")
    cook = task("炒鲜笋", "放入鲜笋翻炒均匀")
    recipe = SimpleNamespace(name="测试", ingredients=[SimpleNamespace(name="鲜笋")], tasks=[prep, cook])
    text = "鲜笋洗净过水沥干。放入鲜笋翻炒均匀。"
    issue, = missing_explicit_edges(text, recipe, "layered")
    assert issue["field_path"] == "steps[1].dependencies"
    evidence, = issue["evidence"]
    assert text[evidence["start"]:evidence["end"]] == evidence["quote"]
    for other in ("不要" + text, "同时" + text, text.replace("放入", "不再放入"),
                  text.replace("放入鲜笋", "放入肉丝"), text + text):
        assert not missing_explicit_edges(other, recipe)
    recipe.tasks.append(task("再炒鲜笋"))
    assert not missing_explicit_edges(text, recipe)
    recipe.tasks.pop()
    drain = task("沥干")
    drain.dependencies = [prep.id]
    recipe.tasks.append(drain)
    cook.dependencies = [drain.id]
    assert not missing_explicit_edges(text, recipe)


def test_blanching_explicitly_reused_ingredient_and_unique_short_name():
    from types import SimpleNamespace as NS

    from recipe_distillation.semantic_validation import missing_explicit_edges

    prep = NS(name="焯鲜豆角", notes="", id="a", dependencies=[])
    cook = NS(name="拌蔬菜", notes="放入焯好的鲜豆角拌匀", id="b", dependencies=[])
    recipe = NS(name="测试", ingredients=[NS(name="鲜豆角")], tasks=[prep, cook])
    text = "鲜豆角用水焯一下。放入焯好的豆角拌匀。"
    assert missing_explicit_edges(text, recipe)
    recipe.ingredients.append(NS(name="干豆角"))
    assert not missing_explicit_edges(text, recipe)
    recipe.ingredients.pop()
    cook.notes = "放入焯好的白菜拌匀"
    assert not missing_explicit_edges(text, recipe)
    cook.notes = "全部材料一拌"
    assert not missing_explicit_edges("鲜豆角用水焯一下。下锅炒肉丝。全部材料一拌。", recipe)


def test_omitted_pan_action_absent_from_both_candidate_ingredients_and_steps():
    text = PAIR["source_text"] + "切点肉丝，稍微腌一下，下锅炒肉丝。"
    for route, field in (("direct", "tasks"), ("layered", "steps")):
        result = validate_candidate(text, candidate(text, route=route))
        assert result["status"] == "review_required"
        assert result["training_eligible"] is False
        assert {"code": "explicit_step_missing", "field_path": field,
                "evidence": [span(text, "下锅炒肉丝")]} in result["issues"]


def test_omitted_pan_action_respects_combined_tasks_and_optional_instructions():
    from types import SimpleNamespace

    from recipe_distillation.semantic_validation import missing_explicit_steps

    task = SimpleNamespace(name="切洋葱", notes="准备炒锅")
    recipe = SimpleNamespace(name="测试", tasks=[task], ingredients=[])
    text = "洋葱切丝。将洋葱下锅翻炒至变软。"
    assert missing_explicit_steps(text, recipe)
    for clause in ("不必下锅炒洋葱", "可选，下锅炒洋葱", "下锅炒洋葱或改用蒸制",
                   "如果喜欢，下锅炒洋葱", "也可将洋葱下锅翻炒", "下锅炒至变软"):
        assert not missing_explicit_steps("洋葱切丝。" + clause + "。", recipe)
    task.notes = "切丝后放入锅内翻炒至变软"
    assert not missing_explicit_steps(text, recipe)
    task.name, task.notes = "切配并炒洋葱", ""
    assert not missing_explicit_steps(text, recipe)


def test_pan_action_completion_suffix_is_not_an_optional_instruction():
    from types import SimpleNamespace

    from recipe_distillation.semantic_validation import missing_explicit_steps

    recipe = SimpleNamespace(name="测试", tasks=[])
    for suffix in ("即可出锅", "至熟", "后出锅", "，即可出锅"):
        text = "肉丝。下锅炒肉丝" + suffix + "。"
        issue, = missing_explicit_steps(text, recipe)
        assert issue["evidence"] == [span(text, "下锅炒肉丝")]
    for prefix in ("可以", "不必", "可选，", "也可"):
        assert not missing_explicit_steps("肉丝。" + prefix + "下锅炒肉丝即可出锅。", recipe)
