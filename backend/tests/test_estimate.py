from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

from backend.app.main import app


def test_quote_example_and_downloads():
    client = TestClient(app)
    endpoint = "/api/v1/sample/estimate?boxes=3&discount=5"
    data = client.get(endpoint).json()
    assert data["grand_total"] == "2606.33"
    assert "margin_pct" not in data and "cost" not in data
    assert client.get(endpoint + "&grade=304").status_code == 422
    assert client.get(endpoint + "&output=pdf&grade=304").status_code == 422
    assert client.get("/api/v1/sample/estimate?boxes=0").status_code == 422
    pdf = PdfReader(BytesIO(client.get(endpoint + "&output=pdf").content))
    assert "SAMPLE" in pdf.pages[0].extract_text()
    book = load_workbook(BytesIO(client.get(endpoint + "&output=xlsx").content))
    assert any(c.value == 2606.33 for row in book.active for c in row)
