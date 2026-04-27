import pandas as pd


def load_report(path: str):
    frame = pd.read_excel_fast(path)
    return frame.to_dict(orient="records")
