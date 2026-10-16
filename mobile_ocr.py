"""Bounded engine-neutral OCR observations; coordinates normalized bottom-left."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, model_validator
from ocr_layout import group_observations

Number = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
class Box(BaseModel):
    model_config = ConfigDict(extra='forbid')
    x: Number
    y: Number
    width: Number
    height: Number
    @model_validator(mode='after')
    def bounds(self):
        if self.width <= 0 or self.height <= 0 or self.x+self.width > 1.000001 or self.y+self.height > 1.000001:
            raise ValueError('Invalid normalized rectangle')
        return self

class Token(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: Annotated[StrictStr, Field(min_length=1, max_length=512)]
    span: tuple[StrictInt, StrictInt]
    bounding_box: Box

class OCRLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order: Annotated[StrictInt, Field(ge=0, le=999)]
    text: Annotated[StrictStr, Field(min_length=1, max_length=2048)]
    bounding_box: Box
    confidence: Number | None = None
    tokens: Annotated[list[Token], Field(max_length=128)]
    @model_validator(mode='after')
    def spans(self):
        for token in self.tokens:
            start,end=token.span
            if not 0 <= start < end <= len(self.text) or self.text[start:end] != token.text:
                raise ValueError('Invalid token span')
        return self

class OCRWarning(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order: Annotated[StrictInt, Field(ge=0, le=999)]
    reason: Literal['native_range_box_unavailable']

class MobileOCR(BaseModel):
    model_config = ConfigDict(extra='forbid')
    engine: Literal['apple-vision', 'ml-kit']
    platform: Literal['ios', 'android']
    raw_text: Annotated[StrictStr, Field(min_length=1, max_length=131072)]
    lines: Annotated[list[OCRLine], Field(min_length=1, max_length=1000)]
    warnings: Annotated[list[OCRWarning], Field(max_length=5000)] = Field(default_factory=list)
    @model_validator(mode='after')
    def ordering(self):
        if [line.order for line in self.lines] != list(range(len(self.lines))):
            raise ValueError('Observation order must be contiguous')
        if self.raw_text != '\n'.join(line.text for line in self.lines):
            raise ValueError('Raw text must preserve observations')
        if (self.engine,self.platform) not in [('apple-vision','ios'),('ml-kit','android')]:
            raise ValueError('Engine/platform mismatch')
        if any(w.order >= len(self.lines) for w in self.warnings):
            raise ValueError('Invalid warning observation')
        return self
    def receipt_lines(self):
        boxes=[]
        for line in self.lines:
            boxes.append(dict(source_index=line.order, raw_text=line.text, text=line.text.strip(),
                              **({"confidence":line.confidence} if line.confidence is not None else {}),
                              **line.bounding_box.model_dump(),
                              tokens=[dict(text=t.text,span=list(t.span),**t.bounding_box.model_dump()) for t in line.tokens]))
        result=group_observations(boxes,[line.text for line in self.lines],
            [{'source_index':w.order,'reason':w.reason} for w in self.warnings])
        result.geometry['engine']=self.engine
        result.geometry['platform']=self.platform
        # Existing geometry schema name is retained as compatibility encoding;
        # values/types and extraction are independent of Vision/macOS.
        return result
