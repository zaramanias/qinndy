"""Receipt prediction abstention semantics shared by review and RH-4 scoring."""
def prediction_abstained(field, value):
    return (field == 'merchant' and value == 'Не найдено') or (field == 'date' and value is None)
