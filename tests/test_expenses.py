def _submit(client, **overrides):
    payload = {
        "description": "Coffee",
        "amount_minor": 450,
        "currency": "usd",
        "category": "Food",
        "submitted_by": "alice",
    }
    payload.update(overrides)
    return client.post("/expenses/", json=payload)


def test_submit_expense_is_pending_with_passthrough_amount(client):
    response = _submit(client)
    assert response.status_code == 201
    body = response.json()
    assert body["original_amount_minor"] == 450
    assert body["original_currency"] == "USD"
    assert body["converted_amount_minor"] == 450  # TODO: real FX conversion not wired up yet
    assert body["status"] == "pending"
    assert body["decided_at"] is None


def test_submit_expense_rejects_non_positive_amount(client):
    response = _submit(client, amount_minor=0)
    assert response.status_code == 422


def test_submit_expense_rejects_malformed_currency(client):
    response = _submit(client, currency="US")
    assert response.status_code == 422


def test_list_expenses_filters_by_status_and_category(client):
    _submit(client, category="Food")
    travel_id = _submit(client, category="Travel").json()["id"]
    client.post(f"/expenses/{travel_id}/approve")

    response = client.get("/expenses/", params={"category": "Travel"})
    assert response.status_code == 200
    assert [e["id"] for e in response.json()] == [travel_id]

    response = client.get("/expenses/", params={"status": "approved"})
    assert response.status_code == 200
    assert [e["id"] for e in response.json()] == [travel_id]

    response = client.get("/expenses/", params={"status": "pending", "category": "Travel"})
    assert response.status_code == 200
    assert response.json() == []


def test_get_expense_not_found(client):
    response = client.get("/expenses/999")
    assert response.status_code == 404


def test_get_expense(client):
    expense_id = _submit(client).json()["id"]
    response = client.get(f"/expenses/{expense_id}")
    assert response.status_code == 200
    assert response.json()["id"] == expense_id


def test_approve_pending_expense(client):
    expense_id = _submit(client).json()["id"]
    response = client.post(f"/expenses/{expense_id}/approve")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["decided_at"] is not None


def test_reject_pending_expense(client):
    expense_id = _submit(client).json()["id"]
    response = client.post(f"/expenses/{expense_id}/reject")
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"


def test_decide_missing_expense_is_404(client):
    response = client.post("/expenses/999/approve")
    assert response.status_code == 404


def test_decide_already_decided_expense_is_409(client):
    expense_id = _submit(client).json()["id"]
    client.post(f"/expenses/{expense_id}/approve")

    response = client.post(f"/expenses/{expense_id}/reject")
    assert response.status_code == 409
