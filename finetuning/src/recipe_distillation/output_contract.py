"""T07 text-grounded direct and layered recipe output contracts."""

import hashlib
import re
import unicodedata
from decimal import Decimal
from enum import Enum
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from cook_scheduler.models import Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from service.quantities import UNITS, parse_amount
from service.schemas import DEFAULT_CAPACITIES, Recipe

OUTPUT_VERSION = "1.0"
RESOURCE_ALIASES = {
    "灶眼": "burner", "炉灶": "burner", "burner": "burner",
    "炒锅": "wok", "wok": "wok", "锅": "pot", "汤锅": "pot", "pot": "pot",
    "蒸锅": "steamer", "steamer": "steamer", "电饭煲": "rice_cooker",
    "rice_cooker": "rice_cooker", "空气炸锅": "air_fryer", "air_fryer": "air_fryer",
    "烤箱": "oven", "oven": "oven", "微波炉": "microwave", "microwave": "microwave",
    "砧板": "board", "board": "board", "刀": "knife", "knife": "knife",
    "大碗": "large_bowl", "large_bowl": "large_bowl", "碗": "bowl", "bowl": "bowl",
    "盘": "plate", "盘子": "plate", "plate": "plate",
}
ORDER_WORDS = ("后", "再", "之前", "先", "然后", "接着", "立即", "随即", "紧接着")
CONTINUOUS_WORDS = ("立即", "马上", "连续", "不停", "紧接着", "随即", "趁热")
DURATION_NUMBER = r"\d+(?:[.．]\d+)?"
DURATION_UNIT = r"小时|分钟|分|秒钟|秒"
DURATION_SPACE = r"[^\S\r\n]*"
DURATION_PATTERN = re.compile(
    rf"(?<![\d./．])(?:"
    rf"(?P<range>{DURATION_NUMBER}{DURATION_SPACE}(?:{DURATION_UNIT})?"
    rf"{DURATION_SPACE}[-－—–~～−至到]{DURATION_SPACE}{DURATION_NUMBER}"
    rf"{DURATION_SPACE}(?:{DURATION_UNIT}))|"
    rf"(?P<value>{DURATION_NUMBER}){DURATION_SPACE}(?P<unit>{DURATION_UNIT}))"
)


class SourceState(str, Enum):
    EXPLICIT = "explicit"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"
    MISSING = "missing"


class EvidenceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("evidence end must follow start")
        return self

    def check(self, text: str) -> None:
        if text[self.start:self.end] != self.quote:
            raise ValueError("evidence span does not match source text")


def _check_spans(text: str, spans: list[EvidenceSpan], required: bool = True) -> None:
    if required and not spans:
        raise ValueError("explicit claim requires source evidence")
    for span in spans:
        span.check(text)


def _duration_supported(text: str, seconds: int, spans: list[EvidenceSpan]) -> bool:
    # Inspect the source so a citation cannot turn the end of a range into an exact time.
    unit_seconds = {"小时": 3600, "分钟": 60, "分": 60, "秒钟": 1, "秒": 1}
    return any(
        match["range"] is None
        and Decimal(match["value"].replace("．", ".")) * unit_seconds[match["unit"]] == seconds
        and any(span.start <= match.start() and match.end() <= span.end for span in spans)
        for match in DURATION_PATTERN.finditer(text)
    )


def _servings_supported(value: int, spans: list[EvidenceSpan]) -> bool:
    pattern = re.compile(rf"(?<![\d./]){value}(?![\d./])\s*(?:人份|个人(?:吃|食用)|個人(?:吃|食用)|人|份)")
    return any(pattern.search(span.quote) for span in spans)


def _evidence_clauses_with_offsets(quote: str):
    """Split sentences/lists, keeping punctuation inside quantity expressions."""
    start = 0
    for index, char in enumerate(quote):
        category = unicodedata.category(char)
        name = unicodedata.name(char, "")
        decimal_point = (
            char in ".．" and 0 < index < len(quote) - 1
            and quote[index - 1].isdecimal() and quote[index + 1].isdecimal()
        )
        boundary = any(word in name for word in (
            "FULL STOP", "QUESTION MARK", "EXCLAMATION MARK", "SEMICOLON", "COMMA", "ELLIPSIS",
        ))
        if not decimal_point and (boundary or category in {"Zl", "Zp"} or char in "\r\n\v\f\x85"):
            yield start, quote[start:index]
            start = index + 1
    yield start, quote[start:]


def _evidence_clauses(quote: str):
    for _, clause in _evidence_clauses_with_offsets(quote):
        yield clause


_SOURCE_NUMBER = r"(?:\d+/\d+|\d+(?:[.．]\d+)?|[零一二三四五六七八九两十半]+)"
_RANGE_SEPARATOR = r"[-－—–~～−至到]"
_APPROX_BEFORE = re.compile(r"(?:约|大约|大概|将近|近|至少|至多|不少于|不超过|超过|不到)\s*$")
_APPROX_AFTER = re.compile(r"^\s*(?:左右|上下|以内|以上|以下|余|多)")
_RANGE_CONTINUATION = re.compile(rf"^\s*{_RANGE_SEPARATOR}\s*{_SOURCE_NUMBER}")


def _exact_amount_context(text: str, start: int, end: int, units: str) -> bool:
    """Do not certify a clipped range endpoint or an approximate amount as exact."""
    left, right = text[max(0, start - 40):start], text[end:end + 40]
    left_range = re.search(rf"{_SOURCE_NUMBER}\s*(?:{units})?\s*{_RANGE_SEPARATOR}\s*$", left)
    return not (left_range or _RANGE_CONTINUATION.match(right) or
                _APPROX_BEFORE.search(left) or _APPROX_AFTER.match(right))


def _ingredient_quantity_supported(
    name: str, quantity: str, unit: str, spans: list[EvidenceSpan], text: str,
) -> bool:
    # Require the exact ingredient token and both endpoints of any source range.
    unit_pattern = re.escape(unit)
    number = rf"(?<![\d./．]){re.escape(quantity)}(?![\d./．])"
    scalar = rf"{number}\s*{unit_pattern}"
    aliases = sorted(set(UNITS) | ({unit} if unit else set()), key=len, reverse=True)
    units = "|".join(re.escape(alias) for alias in aliases)
    amount_pattern = scalar
    claimed = parse_amount(quantity, unit)
    if unit and claimed["kind"] == "range":
        repeated = (rf"(?P<low>{_SOURCE_NUMBER})\s*(?P<low_unit>{units})?\s*"
                    rf"{_RANGE_SEPARATOR}\s*(?P<high>{_SOURCE_NUMBER})\s*"
                    rf"(?P<high_unit>{units})")
        amount_pattern = rf"(?:{repeated}|{scalar})"
        # Permit an adjacent cooking verb, but not a suffix alias of another ingredient.
        name_after = (rf"(?:(?<![0-9A-Za-z\u4e00-\u9fff])|(?<=加入)|"
                      rf"(?<=放入)|(?<=加)|(?<=取)){re.escape(name)}")
        name_before = rf"{re.escape(name)}(?![0-9A-Za-z\u4e00-\u9fff])"
    else:
        # Preserve the existing scalar name matching; source-context checks below
        # still reject clipped range endpoints and approximate scalar amounts.
        name_after = name_before = re.escape(name)
    after = re.compile(rf"{name_after}\s*[:：]?\s*(?P<amount>{amount_pattern})")
    before = re.compile(rf"(?P<amount>{amount_pattern})\s*{name_before}")
    for span in spans:
        for clause_start, clause in _evidence_clauses_with_offsets(span.quote):
            for pattern in (after, before):
                for match in pattern.finditer(clause):
                    start = span.start + clause_start + match.start("amount")
                    end = span.start + clause_start + match.end("amount")
                    if not _exact_amount_context(text, start, end, units):
                        continue
                    if match.groupdict().get("low") is None:
                        return True
                    low = parse_amount(match["low"], match["low_unit"] or match["high_unit"])
                    high = parse_amount(match["high"], match["high_unit"])
                    if (low["kind"] == high["kind"] == "exact" and
                            low["unit"] == high["unit"] == claimed["unit"] and
                            low["value"] == claimed["value"] and
                            high["value"] == claimed["upper"]):
                        return True
    return False


def _resource_quantity_supported(
    quantity: int, aliases: list[str], spans: list[EvidenceSpan], operation: str | None = None,
) -> bool:
    number = rf"(?<![\d./]){quantity}(?![\d./])"
    counter = r"(?:个|口|台|只|把|套|具)"
    return any(
        (operation is None or operation in clause)
        and (alias in clause if quantity == 1 else (
            re.search(rf"{number}\s*{counter}\s*{re.escape(alias)}", clause)
            or re.search(rf"{re.escape(alias)}\s*{number}\s*{counter}", clause)
        ))
        for span in spans for clause in _evidence_clauses(span.quote) for alias in aliases
    )


def _resource(alias: str, spans: list[EvidenceSpan], text: str) -> str:
    _check_spans(text, spans)
    if alias not in RESOURCE_ALIASES or not any(alias in span.quote for span in spans):
        raise ValueError("resource alias must appear in its evidence")
    canonical = RESOURCE_ALIASES[alias]
    if canonical not in DEFAULT_CAPACITIES:
        raise ValueError("unknown kitchen resource")
    return canonical


def _relation(spans: list[EvidenceSpan], text: str, continuous: bool = False) -> None:
    _check_spans(text, spans)
    words = CONTINUOUS_WORDS if continuous else ORDER_WORDS
    if not any(any(word in span.quote for word in words) for span in spans):
        raise ValueError("relation needs an explicit ordering/continuity cue")


def _id_map(text: str, name: str, local_ids: list[str]) -> tuple[str, dict[str, str]]:
    digest = hashlib.sha256(text.encode()).hexdigest()
    recipe_id = str(uuid5(NAMESPACE_URL, f"recipe-distillation:{digest}:{name}"))
    return recipe_id, {local: str(uuid5(NAMESPACE_URL, f"{recipe_id}:{local}")) for local in local_ids}


def _remap(recipe: Recipe, text: str) -> Recipe:
    data = recipe.model_dump(exclude_unset=True)
    old_ids = [task["id"] for task in data["tasks"]]
    if len(set(old_ids)) != len(old_ids):
        raise ValueError("duplicate local task ID")
    recipe_id, ids = _id_map(text, data["name"], old_ids)
    data["recipe_id"] = recipe_id
    for task in data["tasks"]:
        if len(task.get("dependencies", [])) != len(set(task.get("dependencies", []))):
            raise ValueError("duplicate task dependency")
        task["id"] = ids[task["id"]]
        task["recipe_id"] = recipe_id
        task["dependencies"] = [ids[dep] for dep in task.get("dependencies", [])]
    for hold in data.get("holds", []):
        hold["start_task"] = ids[hold["start_task"]]
        if hold.get("end_task"):
            hold["end_task"] = ids[hold["end_task"]]
    for group in data.get("continuous_groups", []):
        group["task_ids"] = [ids[local] for local in group["task_ids"]]
    result = Recipe.model_validate(data)
    if result.source_type not in {"text", "url"}:
        raise ValueError("text routes require text or URL recipe source")
    if any(key not in DEFAULT_CAPACITIES for task in result.tasks for key in task.resources):
        raise ValueError("unknown kitchen resource")
    if any(hold.resource not in DEFAULT_CAPACITIES for hold in result.holds):
        raise ValueError("unknown hold resource")
    _reject_double_count(result)
    return result


def _reject_double_count(recipe: Recipe) -> None:
    tasks = {task.id: task for task in recipe.tasks}
    for hold in recipe.holds:
        for task in recipe.tasks:
            if hold.resource not in task.resources:
                continue
            # A held resource covers its acquisition/release operations and any
            # task whose dependency chain lies between them.
            def ancestors(task_id: str) -> set[str]:
                return {dep for key in tasks[task_id].dependencies for dep in ({key} | ancestors(key))}
            acquired = task.id == hold.start_task or hold.start_task in ancestors(task.id)
            before_release = (hold.end_task is None or task.id == hold.end_task
                              or task.id in ancestors(hold.end_task))
            if acquired and before_release:
                raise ValueError("resource counted in both task demand and hold")


class FieldClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1)
    state: SourceState
    evidence: list[EvidenceSpan] = Field(default_factory=list)
    estimate_reason: str | None = None


class DirectOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    output_version: Literal["1.0"] = OUTPUT_VERSION
    recipe: Recipe
    claims: list[FieldClaim]


def _direct_required(recipe: Recipe) -> set[str]:
    required = {"name"}
    if "servings" in recipe.model_fields_set:
        required.add("servings")
    if "max_holding_seconds" in recipe.model_fields_set:
        required.add("max_holding_seconds")
    for index, ingredient in enumerate(recipe.ingredients):
        required.add(f"ingredients[{index}].name")
        required.add(f"ingredients[{index}].quantity")
        if ingredient.unit:
            required.add(f"ingredients[{index}].unit")
        if "role" in ingredient.model_fields_set:
            required.add(f"ingredients[{index}].role")
    for index, task in enumerate(recipe.tasks):
        required.update({f"tasks[{index}].name", f"tasks[{index}].duration_seconds"})
        if task.notes:
            required.add(f"tasks[{index}].notes")
        if "attention_type" in task.model_fields_set:
            required.add(f"tasks[{index}].attention_type")
        required.update(f"tasks[{index}].resources.{key}" for key in task.resources)
        required.update(f"tasks[{index}].dependencies[{j}]" for j in range(len(task.dependencies)))
    required.update(f"holds[{i}]" for i in range(len(recipe.holds)))
    required.update(f"continuous_groups[{i}]" for i in range(len(recipe.continuous_groups)))
    return required


def convert_direct(text: str, direct: DirectOutput) -> Recipe:
    claims = {claim.path: claim for claim in direct.claims}
    required = _direct_required(direct.recipe)
    if len(claims) != len(direct.claims) or set(claims) != required:
        raise ValueError("direct claims must cover every factual field exactly once")
    estimated = set(direct.recipe.estimated_fields)
    for path, claim in claims.items():
        _check_spans(text, claim.evidence, claim.state in {SourceState.EXPLICIT, SourceState.UNKNOWN})
        if claim.state == SourceState.ESTIMATED:
            if not claim.estimate_reason or path not in estimated:
                raise ValueError("estimate requires reason and estimated_fields marker")
        elif path in estimated:
            raise ValueError("estimated_fields conflicts with claim state")
        if claim.state == SourceState.MISSING and claim.evidence:
            raise ValueError("missing field cannot cite source evidence")
        value = _direct_value(direct.recipe, path)
        if claim.state == SourceState.EXPLICIT:
            if path.endswith(".duration_seconds"):
                index = int(re.match(r"tasks\[(\d+)\]", path)[1])
                if (not _duration_supported(text, value, claim.evidence)
                        or not any(direct.recipe.tasks[index].name in span.quote for span in claim.evidence)):
                    raise ValueError("duration is not supported by cited source")
            elif path == "max_holding_seconds":
                if not _duration_supported(text, value, claim.evidence):
                    raise ValueError("holding time is not supported by cited source")
            elif path == "servings":
                if not _servings_supported(value, claim.evidence):
                    raise ValueError("servings are not supported by cited source")
            elif path.endswith(".quantity"):
                index = int(re.match(r"ingredients\[(\d+)\]", path)[1])
                ingredient = direct.recipe.ingredients[index]
                if not _ingredient_quantity_supported(
                    ingredient.name, value, ingredient.unit, claim.evidence, text,
                ):
                    raise ValueError("quantity is not supported by cited source")
            elif ".resources." in path:
                key = path.rsplit(".", 1)[-1]
                index = int(re.match(r"tasks\[(\d+)\]", path)[1])
                aliases = [alias for alias, canonical in RESOURCE_ALIASES.items() if canonical == key]
                if not _resource_quantity_supported(
                    direct.recipe.tasks[index].resources[key], aliases, claim.evidence,
                    operation=direct.recipe.tasks[index].name,
                ):
                    raise ValueError("resource is not supported by cited source")
            elif ".dependencies[" in path:
                _relation(claim.evidence, text)
            elif path.startswith("holds["):
                index = int(re.match(r"holds\[(\d+)\]", path)[1])
                resource = direct.recipe.holds[index].resource
                _relation(claim.evidence, text)
                aliases = [alias for alias, canonical in RESOURCE_ALIASES.items() if canonical == resource]
                if not _resource_quantity_supported(direct.recipe.holds[index].quantity, aliases, claim.evidence):
                    raise ValueError("hold resource is not supported by cited source")
            elif path.startswith("continuous_groups["):
                _relation(claim.evidence, text, continuous=True)
                index = int(re.match(r"continuous_groups\[(\d+)\]", path)[1])
                gap = direct.recipe.continuous_groups[index].max_gap_seconds
                if gap and not _duration_supported(text, gap, claim.evidence):
                    raise ValueError("continuous gap is not supported by cited source")
            elif str(value) not in " ".join(span.quote for span in claim.evidence):
                raise ValueError("asserted value is absent from cited source")
        elif claim.state == SourceState.MISSING:
            if not path.endswith(".quantity") or value != "":
                raise ValueError("only empty ingredient quantity may be missing")
        elif claim.state == SourceState.UNKNOWN:
            if not path.endswith(".quantity") or value not in {"适量", "少许", "酌量"}:
                raise ValueError("unknown must use a nonnumeric quantity token")
            if not any(value in span.quote for span in claim.evidence):
                raise ValueError("unknown quantity is not supported by cited source")
    if estimated - required:
        raise ValueError("estimated_fields contains an unclaimed path")
    return _remap(direct.recipe, text)


def _direct_value(recipe: Recipe, path: str):
    if path == "name":
        return recipe.name
    if path == "servings":
        return recipe.servings
    if path == "max_holding_seconds":
        return recipe.max_holding_seconds
    match = re.fullmatch(r"ingredients\[(\d+)\]\.(name|quantity|unit|role)", path)
    if match:
        return getattr(recipe.ingredients[int(match[1])], match[2])
    match = re.fullmatch(r"tasks\[(\d+)\]\.(name|duration_seconds|notes|attention_type)", path)
    if match:
        return getattr(recipe.tasks[int(match[1])], match[2])
    if ".resources." in path or ".dependencies[" in path or path.startswith(("holds[", "continuous_groups[")):
        return path
    raise ValueError("unsupported direct claim path")


class IngredientExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    name_evidence: list[EvidenceSpan] = Field(min_length=1)
    quantity_raw: str | None = None
    unit: str = ""
    quantity_state: SourceState
    quantity_evidence: list[EvidenceSpan] = Field(default_factory=list)
    estimate_reason: str | None = None


class ResourceExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: str
    quantity: int = Field(default=1, gt=0)
    evidence: list[EvidenceSpan] = Field(min_length=1)


class DependencyExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before: str
    evidence: list[EvidenceSpan] = Field(min_length=1)


class StepExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    local_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    name_evidence: list[EvidenceSpan] = Field(min_length=1)
    duration_seconds: int | None = Field(default=None, gt=0)
    duration_state: SourceState
    duration_evidence: list[EvidenceSpan] = Field(default_factory=list)
    estimate_reason: str | None = None
    attention_type: Literal["active", "passive", "intermittent"] = "active"
    resources: list[ResourceExtract] = Field(default_factory=list)
    dependencies: list[DependencyExtract] = Field(default_factory=list)


class HoldExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource_alias: str
    quantity: int = Field(default=1, gt=0)
    start_task: str
    end_task: str | None = None
    evidence: list[EvidenceSpan] = Field(min_length=1)


class ContinuousExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_ids: list[str] = Field(min_length=2)
    max_gap_seconds: int = Field(default=0, ge=0)
    evidence: list[EvidenceSpan] = Field(min_length=1)


class LayeredOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    output_version: Literal["1.0"] = OUTPUT_VERSION
    name: str = Field(min_length=1)
    name_evidence: list[EvidenceSpan] = Field(min_length=1)
    servings: int | None = Field(default=None, ge=1, le=20)
    servings_state: SourceState
    servings_evidence: list[EvidenceSpan] = Field(default_factory=list)
    servings_estimate_reason: str | None = None
    ingredients: list[IngredientExtract]
    steps: list[StepExtract] = Field(min_length=1)
    holds: list[HoldExtract] = Field(default_factory=list)
    continuous_groups: list[ContinuousExtract] = Field(default_factory=list)


class InsufficientSource(ValueError):
    """Extraction has no source-supported or marked estimated schedulable duration."""


def convert_layered(text: str, output: LayeredOutput) -> Recipe:
    _check_spans(text, output.name_evidence)
    if not any(output.name in span.quote for span in output.name_evidence):
        raise ValueError("recipe name is not supported by source")
    data = {"name": output.name, "source_type": "text", "confirmed": False,
            "ingredients": [], "tasks": [], "holds": [], "continuous_groups": [],
            "estimated_fields": []}
    if output.servings_state in {SourceState.EXPLICIT, SourceState.ESTIMATED}:
        if output.servings is None:
            raise ValueError("servings value required")
        if output.servings_state == SourceState.EXPLICIT:
            _check_spans(text, output.servings_evidence)
            if not _servings_supported(output.servings, output.servings_evidence):
                raise ValueError("servings not supported by source")
        elif not output.servings_estimate_reason:
            raise ValueError("estimated servings require a reason")
        else:
            data["estimated_fields"].append("servings")
        data["servings"] = output.servings
    elif output.servings is not None:
        raise ValueError("missing/unknown servings cannot carry a number")
    elif output.servings_state == SourceState.UNKNOWN:
        _check_spans(text, output.servings_evidence)
    elif output.servings_evidence:
        raise ValueError("missing servings cannot cite source evidence")
    for index, ingredient in enumerate(output.ingredients):
        _check_spans(text, ingredient.name_evidence)
        if not any(ingredient.name in span.quote for span in ingredient.name_evidence):
            raise ValueError("ingredient name not supported by source")
        quantity = ingredient.quantity_raw
        if ingredient.quantity_state == SourceState.EXPLICIT:
            _check_spans(text, ingredient.quantity_evidence)
            if not quantity or not _ingredient_quantity_supported(
                ingredient.name, quantity, ingredient.unit, ingredient.quantity_evidence, text,
            ):
                raise ValueError("ingredient quantity not supported by source")
            if ingredient.unit and not any(ingredient.unit in span.quote for span in ingredient.quantity_evidence):
                raise ValueError("ingredient unit not supported by source")
        elif ingredient.quantity_state == SourceState.ESTIMATED:
            if not quantity or not ingredient.estimate_reason:
                raise ValueError("estimated quantity needs value and reason")
            data["estimated_fields"].append(f"ingredients[{index}].quantity")
        elif ingredient.quantity_state == SourceState.UNKNOWN:
            _check_spans(text, ingredient.quantity_evidence)
            if quantity not in {"适量", "少许", "酌量"} or not any(
                quantity in span.quote for span in ingredient.quantity_evidence
            ):
                raise ValueError("unknown quantity must be source-supported")
        elif quantity is not None:
            raise ValueError("missing quantity cannot carry value")
        # Reuse existing conservative parser, including unit normalization.
        parsed = parse_amount(quantity or "", ingredient.unit)
        data["ingredients"].append({"name": ingredient.name, "quantity": quantity or "",
                                    "unit": ingredient.unit, "amount": parsed})
    local_ids = [step.local_id for step in output.steps]
    if len(set(local_ids)) != len(local_ids):
        raise ValueError("duplicate local task ID")
    recipe_id, ids = _id_map(text, output.name, local_ids)
    data["recipe_id"] = recipe_id
    for index, step in enumerate(output.steps):
        _check_spans(text, step.name_evidence)
        if not any(step.name in span.quote for span in step.name_evidence):
            raise ValueError("step name not supported by source")
        if step.duration_state in {SourceState.MISSING, SourceState.UNKNOWN}:
            if step.duration_seconds is not None:
                raise ValueError("unknown/missing duration cannot carry seconds")
            raise InsufficientSource("step duration requires confirmation before Recipe conversion")
        if step.duration_seconds is None:
            raise ValueError("duration value required")
        if step.duration_state == SourceState.EXPLICIT:
            _check_spans(text, step.duration_evidence)
            if (not _duration_supported(text, step.duration_seconds, step.duration_evidence)
                    or not any(step.name in span.quote for span in step.duration_evidence)):
                raise ValueError("duration is not supported by cited source")
        elif not step.estimate_reason:
            raise ValueError("estimated duration requires reason")
        else:
            data["estimated_fields"].append(f"tasks[{index}].duration_seconds")
        resources = {}
        for item in step.resources:
            resource = _resource(item.alias, item.evidence, text)
            if not _resource_quantity_supported(item.quantity, [item.alias], item.evidence, step.name):
                raise ValueError("resource quantity is not supported by cited source")
            if resource in resources:
                raise ValueError("duplicate resource demand")
            resources[resource] = item.quantity
        dependencies = []
        for dep in step.dependencies:
            _relation(dep.evidence, text)
            if dep.before not in ids:
                raise ValueError("unknown dependency local ID")
            dependencies.append(ids[dep.before])
        if len(dependencies) != len(set(dependencies)):
            raise ValueError("duplicate dependency")
        data["tasks"].append({"id": ids[step.local_id], "recipe_id": recipe_id,
                              "name": step.name, "duration_seconds": step.duration_seconds,
                              "attention_type": step.attention_type,
                              "resources": resources, "dependencies": dependencies,
                              "notes": f"估计时长：{step.estimate_reason}" if step.duration_state == SourceState.ESTIMATED else ""})
    for hold in output.holds:
        resource = _resource(hold.resource_alias, hold.evidence, text)
        _relation(hold.evidence, text)
        if not _resource_quantity_supported(hold.quantity, [hold.resource_alias], hold.evidence):
            raise ValueError("hold quantity is not supported by cited source")
        if hold.start_task not in ids or (hold.end_task and hold.end_task not in ids):
            raise ValueError("unknown hold endpoint")
        data["holds"].append({"resource": resource, "quantity": hold.quantity,
                              "start_task": ids[hold.start_task],
                              "end_task": ids[hold.end_task] if hold.end_task else None})
    for group in output.continuous_groups:
        _relation(group.evidence, text, continuous=True)
        if group.max_gap_seconds and not _duration_supported(text, group.max_gap_seconds, group.evidence):
            raise ValueError("continuous gap is not supported by cited source")
        if any(local not in ids for local in group.task_ids):
            raise ValueError("unknown continuous-group member")
        data["continuous_groups"].append({"task_ids": [ids[local] for local in group.task_ids],
                                          "max_gap_seconds": group.max_gap_seconds})
    recipe = Recipe.model_validate(data)
    Request(tasks=recipe.tasks, holds=recipe.holds, continuous_groups=recipe.continuous_groups)
    _reject_double_count(recipe)
    return recipe
