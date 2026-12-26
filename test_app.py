from ai import classify
from app import app


def test_classify():
    assert classify("wifi not working") == ("IT", "High")
    assert classify("salary not credited")[0] == "Finance"


def test_login_required():
    assert app.test_client().get("/leave").status_code == 302


def test_csrf_required():
    assert app.test_client().post("/login", data={}).status_code == 400
