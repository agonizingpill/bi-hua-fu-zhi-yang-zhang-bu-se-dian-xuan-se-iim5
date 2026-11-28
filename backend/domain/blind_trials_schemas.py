from typing import Annotated

from pydantic import BaseModel, ConfigDict, FiniteFloat, StringConstraints


class OpenBlindTrial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    colorist: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class SealBlindReading(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trial: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    chip_no: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16)]
    receipt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    observed_de: FiniteFloat


class UnblindTrial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trial: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    study: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
