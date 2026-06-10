from typing import Any
from tortoise.fields.base import Field
from collections.abc import Iterable


class ArrayField(Field, list):
    def __init__(self, field: Field, **kwargs) -> None:
        super().__init__(**kwargs)
        self.sub_field = field
        self.SQL_TYPE = "%s[]" % field.SQL_TYPE

    def to_python_value(self, value: Any) -> Any:
        if value is None:
            return []  # Return empty list for None values
            
        # Handle the case where the value is a boolean
        if isinstance(value, bool):
            # Instead of raising an error, return an empty list
            # This handles potential data inconsistency in the database
            return []

        if isinstance(value, (list, tuple)):
            return [self.sub_field.to_python_value(v) for v in value]
            
        # If value is a string that looks like '[]', convert it to an empty list
        if isinstance(value, str) and value.strip() in ('[]', '{}', ''):
            return []
            
        # For other string values that might be JSON arrays
        if isinstance(value, str) and (value.startswith('[') or value.startswith('{')):
            try:
                import json
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return [self.sub_field.to_python_value(v) for v in parsed]
            except (json.JSONDecodeError, TypeError):
                pass  # If it's not valid JSON, continue to the error

        raise ValueError(f"Expected iterable for value, got {type(value)}: {value}")

    def to_db_value(self, value: Any, instance: Any) -> Any:
        if value is None:
            return []  # Or return None if your DB column allows NULL
            
        # Handle boolean values (should be rare, but just in case)
        if isinstance(value, bool):
            return []
            
        if not isinstance(value, Iterable) or isinstance(value, (str, bytes)):
            raise ValueError(f"Expected iterable for db value, got {type(value)}")

        return [self.sub_field.to_db_value(v, instance) for v in value]