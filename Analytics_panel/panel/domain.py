
import json
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

Text = Annotated[str, Field(pattern=r"\S")]
Probability = Annotated[float, Field(strict=True, ge=0, le=1)]
LAYERS = ("L1", "L2.1", "L2.2", "L3")
MAX_RULESET = 1024 * 1024


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class L1Settings(Model):
    case_sensitive: StrictBool = False
    normalize_unicode: StrictBool = True
    normalize_whitespace: StrictBool = True
    whole_words: StrictBool = True

    def normalize(self, text: str) -> str:
        if self.normalize_unicode:
            text = unicodedata.normalize("NFKC", text)
        if not self.case_sensitive:
            text = text.casefold()
        return " ".join(text.split()) if self.normalize_whitespace else text


class Thresholds(Model):
    low: Probability
    high: Probability


class Overrides(Model):
    low: Probability | None = None
    high: Probability | None = None


class Settings(Model):
    L1: L1Settings = L1Settings()
    L2: Thresholds
    L3: Model = Model()


class Patterns(Model):
    keywords: list[Annotated[Text, Field(max_length=256)]] = Field(default=[], max_length=256)
    regex: list[Annotated[Text, Field(max_length=1024)]] = Field(default=[], max_length=256)


Example = Annotated[Text, Field(max_length=2048)]


class Examples(Model):
    positive_examples: list[Example] = Field(min_length=1, max_length=100)
    negative_examples: list[Example] = Field(min_length=1, max_length=100)
    hypothesis: Text = Field(max_length=1024)
    thresholds: Overrides | None = None


class Instructions(Model):
    instructions: Text = Field(max_length=4096)


class Rule(Model):
    id: StrictInt
    name: Text
    description: Text
    enabled: StrictBool = True
    L1: Patterns = Patterns()
    L2: Examples
    L3: Instructions


class Ruleset(Model):
    schema_version: Literal["1.0"]
    version: Text
    name: Text
    description: Text
    language: Literal["ru", "en"]
    settings: Settings
    rules: list[Rule] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_rules(self):
        defaults = self.settings.L2
        if defaults.low >= defaults.high:
            raise ValueError("В settings.L2 порог low должен быть меньше high")
        ids = set()
        regex_count = 0
        normalize_example = L1Settings().normalize
        for rule in self.rules:
            if rule.id in ids:
                raise ValueError(f"Повторяется id правила {rule.id}")
            ids.add(rule.id)
            title = f"Правило {rule.id}"
            keywords = [self.settings.L1.normalize(s) for s in rule.L1.keywords]
            patterns = rule.L1.regex
            regex_count += len(patterns)
            if regex_count > 256:
                raise ValueError("Допустимо не более 256 регулярных выражений")
            if len(set(keywords)) != len(keywords) or len(set(patterns)) != len(patterns):
                raise ValueError(f"{title} содержит повторы в L1")
            try:
                for pattern in patterns:
                    re.compile(pattern)
            except (re.error, OverflowError, RecursionError):
                raise ValueError(f"{title} содержит неверное регулярное выражение")

            examples = rule.L2.positive_examples + rule.L2.negative_examples
            if len(examples) > 100:
                raise ValueError(f"{title} содержит больше 100 примеров")
            if len({normalize_example(s) for s in examples}) != len(examples):
                raise ValueError(f"{title} содержит повторяющиеся примеры L2")
            override = rule.L2.thresholds or Overrides()
            low = override.low if override.low is not None else defaults.low
            high = override.high if override.high is not None else defaults.high
            if low >= high:
                raise ValueError(f"{title} требует low < high в L2")
        return self


class ModerationRequest(Model):
    content: Text = Field(max_length=32768)
    ruleset: Ruleset
    completion_mode: Literal["first_violation", "all_violations"] = "first_violation"
    call_mode: Literal["batch", "per_rule"] = "batch"
    detail_level: Literal["summary", "detailed"] = "summary"


def parse_ruleset(source: str) -> dict:
    if len(source.encode()) > MAX_RULESET:
        raise ValueError("Размер набора не должен превышать 1 МБ.")
    data = json.loads(source)
    model = Ruleset.model_validate(data)
    if len(model.model_dump_json().encode()) > MAX_RULESET:
        raise ValueError("Набор правил превышает 1 МБ")
    return data
