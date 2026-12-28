"""T09 conservative checks for unreviewed T08 teacher candidates."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from cook_scheduler.engine import SchedulingError, generate_plan
from cook_scheduler.models import Request
from pydantic import ValidationError
from service.schemas import DEFAULT_CAPACITIES

from .output_contract import (
    RESOURCE_ALIASES,
    DirectOutput,
    InsufficientSource,
    LayeredOutput,
    _evidence_clauses,
    convert_direct,
    convert_layered,
)

RULE_VERSION = "t09-1.4"
NEGATION = re.compile(r"(?:不要|无需|不需要|别|禁止|未|没有|不放|不加)")
DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(小时|分钟|分|秒钟|秒)")
ACTION = re.compile(r"翻炒|搅拌|预热|浸泡|泡发|加入|切|打|焖|炖|煮|蒸|烤|泡|炒|煎|拌|炸")
DURATION_SCALE = {"小时": 3600, "分钟": 60, "分": 60, "秒钟": 1, "秒": 1}


def _issue(code: str, path: str, evidence: list[dict] | None = None) -> dict:
    return {"code": code, "field_path": path, "evidence": evidence or []}


def _converter_code(error: Exception) -> str:
    message = str(error).lower()
    for needle, code in (
        ("cyclic", "dependency_cycle"), ("unknown dependency", "unknown_reference"),
        ("unknown hold", "unknown_reference"), ("unknown resource hold", "unknown_reference"),
        ("unknown continuous", "unknown_reference"), ("span", "evidence_mismatch"),
        ("source evidence", "evidence_missing"), ("quantity", "numeric_unsupported"),
        ("duration", "numeric_unsupported"), ("resource counted", "resource_double_count"),
        ("duplicate resource", "resource_double_count"),
        ("resource", "resource_invalid"), ("continuous", "continuity_invalid"),
    ):
        if needle in message:
            return code
    return "contract_invalid"


def _spans(spans: Any) -> list[dict]:
    return spans if isinstance(spans, list) else []


def _near_negation(quote: str, term: str) -> bool:
    for match in re.finditer(re.escape(term), quote):
        if NEGATION.search(quote[max(0, match.start() - 5):match.start()]):
            return True
    return False


def _duration_attached(name: str, seconds: int, evidence: list[dict], names: list[str]) -> bool:
    """The closest preceding named operation must own the cited duration."""
    for span in evidence:
        for clause in _evidence_clauses(span["quote"]):
            operations = sorted(
                ((match.start(), match.end(), candidate) for candidate in names
                 for match in re.finditer(re.escape(candidate), clause)),
                key=lambda item: item[0],
            )
            for match in DURATION.finditer(clause):
                measured = int(float(match[1]) * DURATION_SCALE[match[2]])
                previous = [item for item in operations if item[0] < match.start()]
                if measured == seconds and previous and previous[-1][2] == name:
                    owner = previous[-1]
                    if any(owner[1] <= action.start() < match.start()
                           for action in ACTION.finditer(clause)):
                        continue
                    if not _near_negation(clause, name):
                        return True
    return False


def _normalized_action(text: str) -> str:
    return re.sub(r"[好完了将用把]", "", text)


def _relation_status(evidence: list[dict], before: str, after: str) -> str:
    quote = " ".join(item["quote"] for item in evidence)
    normalized = _normalized_action(quote)
    left, right = _normalized_action(before).strip(), _normalized_action(after).strip()
    if not left or not right or left == right:
        return "uncertain"
    first, second = normalized.find(left), normalized.find(right)
    if first < 0 or second < 0:
        return "uncertain"
    # A shared substring cannot establish an ordering between distinct steps.
    if first < second + len(right) and second < first + len(left):
        return "uncertain"
    return "supported" if first < second else "contradicted"


def _group_operations_ordered(evidence: list[dict], names: list[str]) -> bool:
    quote = _normalized_action(" ".join(item["quote"] for item in evidence))
    positions = [quote.find(_normalized_action(name)) for name in names]
    return all(position >= 0 for position in positions) and positions == sorted(positions)


ORDER_CUE = re.compile(
    r"(?:完成|完毕|好|完|结束)?(?:之|以)?后[ \t]*[，,]?[ \t]*(?:再|才|方可|然后|立即|接着)[ \t]*"
)
PARALLEL_OR_UNCERTAIN = re.compile(r"同时|分别|并行|一边|或者|如果|不必|不能|并非|菜名|标题|^\s*#")
OTHER_ACTION = re.compile(r"腌|洗|过滤|装盘|沥|焯|揉|焙|焗|烫|调味|盛出|捞出|冷却|晾凉")


TIMED_PREP = re.compile(
    r"(?P<prep>腌制|浸泡|泡发|腌)\s*[约大概]*(?P<amount>[0-9一二两三四五六七八九十半.]+)\s*个?(?P<unit>小时|分钟|秒钟)"
    r"(?:之后|以后|后)?[。；，,\s]*(?:\d+[.、]\s*)?(?:然后|再|接着)?"
    r"(?P<cook>放入电饭煲|入电饭煲|启动电饭煲|放入锅中|入锅|下锅)"
)
EGG_MIX = re.compile(
    r"(?:鸡蛋|蛋液)[^。；！\n]{0,12}打散[^。；！\n]{0,30}[。，,\s]*(?:\d+[.、]\s*)?"
    r"(?:再|然后)?加入[^。；！\n]{0,16}(?P<liquid>温水|清水|牛奶|凉水)[^。；！\n]{0,30}搅拌均匀"
)


def _preparation_pairs(text, recipe):
    """Require a specific source transition and corroborating task descriptions."""
    for pattern in (TIMED_PREP, EGG_MIX):
        matches = list(pattern.finditer(text))
        if len(matches) != 1:
            continue
        match = matches[0]
        start, end = match.span()
        prefix = re.split(r"[。；！\n]", text[:start])[-1]
        # Optional seasoning in a preceding aside does not negate beating the eggs.
        prefix = re.sub(r"（[^（）]*可以不加）", "", prefix)
        context = prefix + match.group()
        if (NEGATION.search(context) or PARALLEL_OR_UNCERTAIN.search(context)
                or match.group() in recipe.name):
            continue
        if pattern is TIMED_PREP:
            prep = match["prep"]
            appliance = "电饭煲" if "电饭煲" in match["cook"] else "锅"
            before = [i for i, t in enumerate(recipe.tasks) if prep in t.name]
            if len(before) != 1:
                continue
            amount = match["amount"]
            number = dict(zip("一二三四五六七八九十", range(1, 11)))
            number.update({"两": 2, "半": 0.5})
            if re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]{1,2})?", amount):
                quantity = float(amount)
            else:
                quantity = number.get(amount, 0)
            seconds = quantity * DURATION_SCALE[match["unit"]]
            timed = seconds > 0 and getattr(recipe.tasks[before[0]], "duration_seconds", None) == seconds
            after = [i for i, t in enumerate(recipe.tasks)
                     if re.search("启动|入锅|下锅|放入|入电饭煲", t.name)
                     and appliance in t.name + t.notes
                     and (re.search(prep + "(?:好|过|完|后)", t.notes)
                          or (timed and match["cook"] in t.name
                              and not PARALLEL_OR_UNCERTAIN.search(t.name + t.notes)
                              and not re.search("另取|另将|另外|另起", t.notes)))]
        else:
            before = [i for i, t in enumerate(recipe.tasks)
                      if "打散" in t.name and re.search("鸡蛋|蛋液", t.name + t.notes)]
            after = [i for i, t in enumerate(recipe.tasks)
                     if re.search("混合|搅拌|加入", t.name) and match["liquid"] in t.name + t.notes
                     and re.search("鸡蛋|蛋液", t.name + t.notes)]
        if len(before) == len(after) == 1 and before != after:
            yield before, after[0], {"start": start, "end": end, "quote": match.group()}


def _blanch_pairs(text, recipe):
    """Require the same ingredient in both the source operations and both tasks."""
    if not re.search("焯|过水", text):
        return
    ingredients = [item.name.strip() for item in getattr(recipe, "ingredients", ())]
    for name in sorted(set(ingredients)):
        if len(name) < 2 or ingredients.count(name) != 1:
            continue
        # A later step may omit the fresh qualifier, but only for a unique referent.
        alias = name.removeprefix("鲜") if len(name) >= 3 else name
        if sum(alias in other for other in ingredients) != 1:
            continue
        prep = re.compile(
            rf"{re.escape(name)}(?:水洗干净|洗净|用水|沸水里|先|放入沸水中)*?(?:焯|过水)"
            rf"|(?:焯水|焯一下|焯){re.escape(name)}"
        )
        ingredient = rf"(?:{re.escape(name)}|{re.escape(alias)})"
        cook = re.compile(
            rf"(?:放入|加入|倒入|下入|拌入)(?:焯好(?:的)?|焯过的|过水后的)?{ingredient}"
            rf"(?:和[^。，；\n]{{1,10}})?[，, ]?(?:再|一起)?(?:翻炒|炒|拌)"
            rf"|(?:翻炒|凉拌|拌入)(?:焯好的|过水后的){ingredient}"
        )
        starts, ends = list(prep.finditer(text)), list(cook.finditer(text))
        if len(starts) != 1 or len(ends) != 1 or starts[0].end() > ends[0].start():
            continue
        start, end = starts[0].start(), ends[0].end()
        context = re.split(r"[。；！\n]", text[:start])[-1] + text[start:end]
        if (NEGATION.search(context) or PARALLEL_OR_UNCERTAIN.search(context)
                or re.search("不再|不需|不焯|不炒|不拌", context)):
            continue
        before, after = [], []
        for i, task in enumerate(recipe.tasks):
            description = task.name + "。" + task.notes
            if (name not in description or NEGATION.search(description)
                    or PARALLEL_OR_UNCERTAIN.search(description)):
                continue
            if re.search("焯|过水", task.name) and name in task.name:
                before.append(i)
            if re.search("炒|拌", task.name) and (name in task.name or cook.search(task.notes)):
                after.append(i)
        if len(before) == len(after) == 1 and before != after:
            yield before, after[0], {"start": start, "end": end, "quote": text[start:end]}


def missing_explicit_edges(text: str, recipe, route: str = "direct") -> list[dict]:
    """Check literal, unambiguous ordering clauses against a validated App Recipe DAG."""
    tasks = recipe.tasks
    parents = {task.id: set(task.dependencies) for task in tasks}
    names = [_normalized_action(task.name).strip() for task in tasks]

    def match(phrase, clause):
        key = _normalized_action(phrase.strip())
        if not key or names.count(key) != 1 or clause.count(key) != 1:
            return None
        if not ACTION.search(key) and not OTHER_ACTION.search(key):
            return None
        if any(other and other != key and (other in key or key in other) for other in names):
            return None
        return names.index(key)

    pairs = list(_preparation_pairs(text, recipe))
    pairs.extend(_blanch_pairs(text, recipe))
    for segment in re.finditer(r"[^。！？；;\n]+", text):
        clause = segment.group()
        cues = list(ORDER_CUE.finditer(clause))
        if (len(cues) != 1 or NEGATION.search(clause) or PARALLEL_OR_UNCERTAIN.search(clause)
                or clause.strip() in recipe.name or recipe.name in clause and ORDER_CUE.search(recipe.name)):
            continue
        cue = cues[0]
        left = re.sub(r"^\s*(?:\d+[.、]|先)\s*", "", clause[:cue.start()])
        right = re.sub(r"^用(?:炒锅|平底锅|蒸锅|烤箱|砂锅|锅|刀)", "", clause[cue.end():])
        right = re.sub(DURATION.pattern + r"\s*$", "", right)
        normalized = _normalized_action(clause)
        after = match(right, normalized)
        before = [match(part, normalized) for part in left.split("、")]
        if after is None or None in before or after in before or len(set(before)) != len(before):
            continue
        pairs.append((before, after, {"start": segment.start(), "end": segment.end(), "quote": clause}))
    issues = []
    for before, after, evidence in pairs:
        ancestors = set()
        pending = list(parents[tasks[after].id])
        while pending:
            key = pending.pop()
            if key not in ancestors:
                ancestors.add(key)
                pending.extend(parents[key])
        if any(tasks[index].id not in ancestors for index in before):
            field = "steps" if route == "layered" else "tasks"
            issues.append(_issue("explicit_dependency_missing", f"{field}[{after}].dependencies",
                                 [evidence]))
    return issues


# Capture the food from the source itself, even when the model dropped the ingredient.
PAN_ACTION = re.compile(
    r"(?:下锅|入锅)(?:翻|爆|煸|快)?炒(?P<object>[一-龥]{2,8}?)(?=即可|至熟|后出锅|[，,。！；;\n]|$)"
    r"|(?:将|把|放入|加入|倒入)(?P<subject>[一-龥]{2,8}?)(?:下锅|入锅)(?:翻|爆|煸|快)?炒"
)
OPTIONAL_ACTION = re.compile(r"(?<!即)可|可以|随意|按需|或|替代|代替|换成|不|无需|别|若|如果|建议|省略|跳过")


def missing_explicit_steps(text: str, recipe, route: str = "direct") -> list[dict]:
    """Report omitted frying operations for review, without changing the App recipe."""
    issues = []
    for sentence in re.finditer(r"[^。！？；;\n]+", text):
        clause = sentence.group()
        if OPTIONAL_ACTION.search(clause) or PARALLEL_OR_UNCERTAIN.search(clause):
            continue
        for match in PAN_ACTION.finditer(clause):
            food = match["object"] or match["subject"]
            start, end = (sentence.start() + pos for pos in match.span())
            # A second source mention helps distinguish ingredients from result phrases.
            if food not in text[:start] or match.group() in recipe.name:
                continue
            if any(food in task.name + "。" + task.notes
                   and re.search(r"炒(?!锅|勺|铲)", task.name + "。" + task.notes)
                   for task in recipe.tasks):
                continue
            field = "steps" if route == "layered" else "tasks"
            issues.append(_issue("explicit_step_missing", field, [
                {"start": start, "end": end, "quote": match.group()},
            ]))
    return issues


def _semantic_issues(output: dict, route: str) -> tuple[list[dict], list[dict]]:
    invalid: list[dict] = []
    review: list[dict] = []
    if route == "layered":
        ingredients = output["ingredients"]
        steps = output["steps"]
        for index, item in enumerate(ingredients):
            if item["quantity_state"] == "explicit" and any(
                _near_negation(clause, item["name"])
                for span in _spans(item.get("quantity_evidence", []))
                for clause in _evidence_clauses(span["quote"])
            ):
                invalid.append(_issue("negated_ingredient", f"ingredients[{index}].quantity",
                                      item["quantity_evidence"]))
        names = [step["name"] for step in steps]
        ids = {step["local_id"]: step["name"] for step in steps}
        for index, step in enumerate(steps):
            if step["duration_state"] == "explicit" and not _duration_attached(
                step["name"], step["duration_seconds"], step["duration_evidence"], names,
            ):
                invalid.append(_issue("duration_wrong_operation", f"steps[{index}].duration_seconds",
                                      step["duration_evidence"]))
            for resource_index, resource in enumerate(step.get("resources", [])):
                if any(_near_negation(span["quote"], resource["alias"])
                       for span in resource["evidence"]):
                    invalid.append(_issue("negated_resource",
                                          f"steps[{index}].resources[{resource_index}]",
                                          resource["evidence"]))
            for dep_index, dep in enumerate(step.get("dependencies", [])):
                if dep["before"] in ids:
                    relation = _relation_status(dep["evidence"], ids[dep["before"]], step["name"])
                    if relation != "supported":
                        issue = _issue("dependency_order_contradicted" if relation == "contradicted"
                                       else "dependency_relation_uncertain",
                                       f"steps[{index}].dependencies[{dep_index}]", dep["evidence"])
                        (invalid if relation == "contradicted" else review).append(issue)
        for index, group in enumerate(output.get("continuous_groups", [])):
            if any(local not in ids for local in group["task_ids"]) or not _group_operations_ordered(
                group["evidence"], [ids[local] for local in group["task_ids"] if local in ids],
            ):
                invalid.append(_issue("continuity_operations_missing", f"continuous_groups[{index}]",
                                      group["evidence"]))
    else:
        recipe = output["recipe"]
        claims = {claim["path"]: claim for claim in output["claims"]}
        names = [step["name"] for step in recipe["tasks"]]
        ids = {step["id"]: step["name"] for step in recipe["tasks"]}
        for index, item in enumerate(recipe["ingredients"]):
            claim = claims.get(f"ingredients[{index}].quantity", {})
            spans = _spans(claim.get("evidence"))
            if claim.get("state") == "explicit" and any(
                _near_negation(clause, item["name"])
                for span in spans for clause in _evidence_clauses(span["quote"])
            ):
                invalid.append(_issue("negated_ingredient", f"ingredients[{index}].quantity", spans))
        for index, step in enumerate(recipe["tasks"]):
            path = f"tasks[{index}].duration_seconds"
            claim = claims.get(path, {})
            spans = _spans(claim.get("evidence"))
            if claim.get("state") == "explicit" and not _duration_attached(
                step["name"], step["duration_seconds"], spans, names,
            ):
                invalid.append(_issue("duration_wrong_operation", path, spans))
            for resource in step.get("resources", {}):
                path = f"tasks[{index}].resources.{resource}"
                spans = _spans(claims.get(path, {}).get("evidence"))
                aliases = [alias for alias, canonical in RESOURCE_ALIASES.items()
                           if canonical == resource]
                if any(_near_negation(span["quote"], alias)
                       for span in spans for alias in aliases):
                    invalid.append(_issue("negated_resource", path, spans))
            for dep_index, before in enumerate(step.get("dependencies", [])):
                path = f"tasks[{index}].dependencies[{dep_index}]"
                spans = _spans(claims.get(path, {}).get("evidence"))
                if before in ids:
                    relation = _relation_status(spans, ids[before], step["name"])
                    if relation != "supported":
                        issue = _issue("dependency_order_contradicted" if relation == "contradicted"
                                       else "dependency_relation_uncertain", path, spans)
                        (invalid if relation == "contradicted" else review).append(issue)
        for index, group in enumerate(recipe.get("continuous_groups", [])):
            path = f"continuous_groups[{index}]"
            spans = _spans(claims.get(path, {}).get("evidence"))
            if any(local not in ids for local in group["task_ids"]) or not _group_operations_ordered(
                spans, [ids[local] for local in group["task_ids"] if local in ids],
            ):
                invalid.append(_issue("continuity_operations_missing", path, spans))
    return invalid, review


def validate_candidate(raw_text: str, candidate: dict, *,
                       capacities: dict[str, int] | None = None,
                       cook_count: int = 1) -> dict:
    """Return a queue decision; semantic pass still requires T10 human review."""
    issues: list[dict] = []
    if (candidate.get("candidate_version") != "t08-1.0" or
            candidate.get("status") != "pending_t09_t10_review" or
            candidate.get("training_eligible") is not False or
            candidate.get("route") not in ("direct", "layered") or
            candidate.get("raw_hash") != hashlib.sha256(raw_text.encode()).hexdigest()):
        issues.append(_issue("candidate_envelope_invalid", "candidate"))
        return _result("label_invalid", "quarantine", "not_checked", issues)
    route: Literal["direct", "layered"] = candidate["route"]
    output = candidate.get("output")
    try:
        if route == "direct":
            recipe = convert_direct(raw_text, DirectOutput.model_validate(output))
        else:
            recipe = convert_layered(raw_text, LayeredOutput.model_validate(output))
    except InsufficientSource:
        return _result("review_required", "human_review", "not_checked",
                       [_issue("source_insufficient", "output")])
    except (ValueError, TypeError, KeyError, ValidationError) as error:
        return _result("label_invalid", "quarantine", "not_checked",
                       [_issue("unknown_reference" if isinstance(error, KeyError)
                               else _converter_code(error), "output")])
    if candidate.get("converted_recipe") != recipe.model_dump(mode="json"):
        return _result("label_invalid", "quarantine", "not_checked",
                       [_issue("converted_recipe_mismatch", "converted_recipe")])
    invalid, review = _semantic_issues(output, route)
    if invalid:
        return _result("label_invalid", "quarantine", "not_checked", invalid + review)
    review.extend(missing_explicit_edges(raw_text, recipe, route))
    review.extend(missing_explicit_steps(raw_text, recipe, route))
    kitchen = DEFAULT_CAPACITIES.copy() if capacities is None else capacities
    if set(kitchen) - DEFAULT_CAPACITIES.keys() or any(
        type(value) is not int or value < 0 for value in kitchen.values()
    ):
        raise ValueError("invalid kitchen capacities")
    request = Request(tasks=recipe.tasks, holds=recipe.holds,
                      continuous_groups=recipe.continuous_groups,
                      capacities=kitchen, cook_count=cook_count)
    try:
        generate_plan(request, time_limit_seconds=2)
        feasibility = "feasible"
    except SchedulingError as error:
        message = str(error)
        feasibility = ("insufficient_resources" if message.startswith("insufficient resource") else
                       "infeasible_kitchen" if message.startswith("infeasible") else "not_determined")
    return _result("review_required" if review else "semantic_pass",
                   "human_review", feasibility, review)


def _result(status: str, destination: str, feasibility: str, issues: list[dict]) -> dict:
    return {"rule_version": RULE_VERSION, "status": status, "destination": destination,
            "feasibility": feasibility, "issues": issues,
            "training_eligible": False}
