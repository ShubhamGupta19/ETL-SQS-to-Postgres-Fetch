from hashlib import sha256


def mask_pii_data(data):
    """Produce new records without retaining either raw identifier."""
    rows = []
    for event in data:
        row = event.copy()
        for field in ("ip", "device_id"):
            value = row.pop(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Expected a nonempty string for {field}")
            row["masked_" + field] = sha256(value.encode("utf-8")).hexdigest()
        rows.append(row)
    return rows
