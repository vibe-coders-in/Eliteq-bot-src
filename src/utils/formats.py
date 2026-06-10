def truncate_string(value, max_length=128, suffix="..."):
    string_value = str(value)
    string_truncated = string_value[: min(len(string_value), (max_length - len(suffix)))]
    suffix = suffix if len(string_value) > max_length else ""
    return string_truncated + suffix


class plural:
    def __init__(self, value):
        self.value = value

        if isinstance(self.value, list) or hasattr(self.value, '__len__'):
            try:
                self.value = len(self.value)
            except (TypeError, AttributeError):
                # Handle the case where len() doesn't work
                self.value = 0

    def __format__(self, format_spec):
        v = self.value
        singular, sep, plural = format_spec.partition("|")
        plural = plural or f"{singular}s"
        
        # Ensure v is a numeric type before using abs()
        try:
            if abs(v) != 1:
                return f"{v} {plural}"
            return f"{v} {singular}"
        except (TypeError, ValueError):
            # If abs() fails or comparison fails, default to plural form
            return f"{v} {plural}"
