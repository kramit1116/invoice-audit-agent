"""Base for models that the API returns."""

from pydantic import BaseModel, ConfigDict


class Model(BaseModel):
    """Fields with a default are still always sent, so clients may rely on them being there."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
