"""T01 public task envelope; extraction fields are specified in T07."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from service.schemas import Recipe

CONTRACT_VERSION = "1.0"


class TaskMode(str, Enum):
    EXTRACT_TEXT = "extract_text"
    RETRIEVE_BY_NAME = "retrieve_by_name"


class ResultStatus(str, Enum):
    SUCCESS = "success"
    INSUFFICIENT = "insufficient_information"
    NEEDS_REVIEW = "needs_human_review"
    FAILED = "failed"


class ErrorCode(str, Enum):
    SOURCE_NOT_FOUND = "source_not_found"
    INCOMPLETE_SOURCE = "incomplete_source"
    NOT_A_RECIPE = "not_a_recipe"
    MULTIPLE_RECIPES = "multiple_recipes"
    UNSUPPORTED_CONTENT = "unsupported_content"
    AMBIGUOUS_SOURCE = "ambiguous_source"
    VALIDATION_FAILED = "validation_failed"
    INFERENCE_FAILED = "inference_failed"
    TIMEOUT = "timeout"


_ALLOWED_CODES = {
    ResultStatus.SUCCESS: frozenset(),
    ResultStatus.INSUFFICIENT: frozenset({ErrorCode.SOURCE_NOT_FOUND, ErrorCode.INCOMPLETE_SOURCE, ErrorCode.NOT_A_RECIPE}),
    ResultStatus.NEEDS_REVIEW: frozenset({ErrorCode.MULTIPLE_RECIPES, ErrorCode.AMBIGUOUS_SOURCE, ErrorCode.VALIDATION_FAILED}),
    ResultStatus.FAILED: frozenset({ErrorCode.UNSUPPORTED_CONTENT, ErrorCode.INFERENCE_FAILED, ErrorCode.TIMEOUT}),
}


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["1.0"] = CONTRACT_VERSION
    mode: TaskMode
    text: str | None = Field(default=None, max_length=20000)
    dish_name: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def match_mode(self):
        if self.mode == TaskMode.EXTRACT_TEXT:
            if not self.text or not self.text.strip() or self.dish_name is not None:
                raise ValueError("extract_text requires nonblank text and no dish_name")
        elif not self.dish_name or not self.dish_name.strip() or self.text is not None:
            raise ValueError("retrieve_by_name requires nonblank dish_name and no text")
        return self


class TaskResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["1.0"] = CONTRACT_VERSION
    status: ResultStatus
    error_code: ErrorCode | None = None
    recipe: Recipe | None = None
    message: str = Field(default="", max_length=1000)
    program_default_fields: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def match_status(self):
        if self.status == ResultStatus.SUCCESS:
            if self.error_code is not None or self.recipe is None:
                raise ValueError("success requires a validated recipe and no error code")
            if self.recipe.source_type not in {"text", "url"}:
                raise ValueError("successful text tasks require text or url source_type")
            inferred = set(_default_field_paths(self.recipe, "recipe"))
            supplied = set(self.program_default_fields)
            if len(supplied) != len(self.program_default_fields):
                raise ValueError("duplicate program default field path")
            if supplied - _all_field_paths(self.recipe, "recipe"):
                raise ValueError("unknown program default field path")
            if "program_default_fields" in self.model_fields_set and not inferred <= supplied:
                raise ValueError("program default markers cannot omit implicit defaults")
            self.program_default_fields = sorted(supplied | inferred)
        elif self.error_code not in _ALLOWED_CODES[self.status] or self.recipe is not None:
            raise ValueError("non-success requires its matching error code and no recipe")
        elif self.program_default_fields:
            raise ValueError("non-success cannot report recipe default fields")
        return self


def _default_field_paths(value: BaseModel, path: str) -> list[str]:
    """Expose implicit Pydantic defaults so they cannot appear to be source facts."""
    paths = []
    for name in type(value).model_fields:
        field_path = f"{path}.{name}"
        if name not in value.model_fields_set:
            paths.append(field_path)
        child = getattr(value, name)
        if isinstance(child, BaseModel):
            paths.extend(_default_field_paths(child, field_path))
        elif isinstance(child, list):
            for index, item in enumerate(child):
                if isinstance(item, BaseModel):
                    paths.extend(_default_field_paths(item, f"{field_path}[{index}]"))
    return paths


def _all_field_paths(value: BaseModel, path: str) -> set[str]:
    paths = set()
    for name in type(value).model_fields:
        field_path = f"{path}.{name}"
        paths.add(field_path)
        child = getattr(value, name)
        if isinstance(child, BaseModel):
            paths.update(_all_field_paths(child, field_path))
        elif isinstance(child, list):
            for index, item in enumerate(child):
                if isinstance(item, BaseModel):
                    paths.update(_all_field_paths(item, f"{field_path}[{index}]"))
    return paths
