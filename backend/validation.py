from typing import Annotated
from fastapi import Path
from pydantic import Field

INT_MAX = 2**31 - 1
BIGINT_MAX = 2**63 - 1
IntId = Annotated[int, Path(gt=0, le=INT_MAX)]
BigId = Annotated[int, Path(gt=0, le=BIGINT_MAX)]
ReferenceId = Annotated[int, Field(gt=0, le=INT_MAX)]
