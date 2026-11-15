def extract_name(record):
    record.get("name", "")


def clean_names(records):
    names = (extract_name(r).strip() for r in records)
    return [n for n in names if n]
