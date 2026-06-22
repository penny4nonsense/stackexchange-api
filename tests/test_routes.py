"""Tests for stackexchange-api routes."""

import pytest
from fastapi.testclient import TestClient
from unittest.mock import MagicMock, patch


# ------------------------------------------------------------------ #
# Helpers                                                              #
# ------------------------------------------------------------------ #

def make_es_response(hits: list[dict], total: int = None) -> dict:
    """Build a mock Elasticsearch search response."""
    return {
        "hits": {
            "hits": [{"_source": hit, "_score": 1.0} for hit in hits],
            "total": {"value": total if total is not None else len(hits)},
        }
    }


def make_es_count_response(count: int) -> dict:
    return {"count": count}


def make_es_agg_response(communities: dict, total: int) -> dict:
    return {
        "hits": {"total": {"value": total}, "hits": []},
        "aggregations": {
            "by_community": {
                "buckets": [
                    {"key": k, "doc_count": v}
                    for k, v in communities.items()
                ]
            }
        }
    }


SAMPLE_QUESTION = {
    "post_id": 12345,
    "post_type": "question",
    "title": "How do I implement ARIMA in Python?",
    "body": "I want to forecast time series data.",
    "tags": ["python", "arima"],
    "score": 42,
    "view_count": 15000,
    "answer_count": 3,
    "accepted_answer_id": 12346,
    "community": "stackoverflow",
    "creation_date": "2020-01-15T10:00:00",
    "parent_id": None,
}

SAMPLE_ANSWER = {
    "post_id": 12346,
    "post_type": "answer",
    "title": "",
    "body": "Use statsmodels to implement ARIMA.",
    "tags": [],
    "score": 35,
    "view_count": None,
    "answer_count": None,
    "accepted_answer_id": None,
    "community": "stackoverflow",
    "creation_date": "2020-01-15T11:00:00",
    "parent_id": 12345,
}

SAMPLE_COMMENT = {
    "comment_id": 99001,
    "post_id": 12345,
    "text": "Have you tried statsmodels?",
    "score": 5,
    "community": "stackoverflow",
    "creation_date": "2020-01-15T12:00:00",
}


@pytest.fixture
def client():
    """Build a test client with mocked Elasticsearch."""
    with patch("app.main.es") as mock_es:
        mock_es.ping.return_value = True
        mock_es.search.return_value = make_es_response([])
        mock_es.count.return_value = make_es_count_response(0)
        from app.main import app
        with TestClient(app) as c:
            c.mock_es = mock_es
            yield c


# ------------------------------------------------------------------ #
# Health                                                               #
# ------------------------------------------------------------------ #

class TestHealth:
    def test_returns_200(self, client):
        response = client.get("/health")
        assert response.status_code == 200

    def test_returns_ok_status(self, client):
        response = client.get("/health")
        assert response.json()["status"] == "ok"

    def test_es_connected_true_when_ping_succeeds(self, client):
        client.mock_es.ping.return_value = True
        response = client.get("/health")
        assert response.json()["es_connected"] is True

    def test_es_connected_false_when_ping_fails(self, client):
        client.mock_es.ping.side_effect = Exception("Connection refused")
        response = client.get("/health")
        assert response.json()["es_connected"] is False


# ------------------------------------------------------------------ #
# Stats                                                                #
# ------------------------------------------------------------------ #

class TestStats:
    def test_returns_200(self, client):
        client.mock_es.search.return_value = make_es_agg_response(
            {"stackoverflow": 60_000_000, "stats": 422_747}, 60_422_747
        )
        client.mock_es.count.return_value = make_es_count_response(95_000_000)
        response = client.get("/stats")
        assert response.status_code == 200

    def test_returns_total_posts(self, client):
        client.mock_es.search.return_value = make_es_agg_response(
            {"stackoverflow": 1000}, 1000
        )
        client.mock_es.count.return_value = make_es_count_response(5000)
        response = client.get("/stats")
        assert response.json()["total_posts"] == 1000

    def test_returns_total_comments(self, client):
        client.mock_es.search.return_value = make_es_agg_response(
            {"stackoverflow": 1000}, 1000
        )
        client.mock_es.count.return_value = make_es_count_response(5000)
        response = client.get("/stats")
        assert response.json()["total_comments"] == 5000

    def test_returns_communities(self, client):
        client.mock_es.search.return_value = make_es_agg_response(
            {"stackoverflow": 1000, "stats": 500}, 1500
        )
        client.mock_es.count.return_value = make_es_count_response(0)
        response = client.get("/stats")
        communities = response.json()["communities"]
        assert "stackoverflow" in communities
        assert "stats" in communities

    def test_returns_500_on_es_error(self, client):
        client.mock_es.search.side_effect = Exception("ES error")
        response = client.get("/stats")
        assert response.status_code == 500


# ------------------------------------------------------------------ #
# Search                                                               #
# ------------------------------------------------------------------ #

class TestSearch:
    def test_returns_200(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/search", json={"query": "ARIMA Python"})
        assert response.status_code == 200

    def test_returns_results_list(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/search", json={"query": "ARIMA Python"})
        assert "results" in response.json()
        assert isinstance(response.json()["results"], list)

    def test_returns_total(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION], total=100)
        response = client.post("/search", json={"query": "ARIMA Python"})
        assert response.json()["total"] == 100

    def test_returns_empty_on_no_results(self, client):
        client.mock_es.search.return_value = make_es_response([])
        response = client.post("/search", json={"query": "xyznonexistent"})
        assert response.json()["results"] == []
        assert response.json()["total"] == 0

    def test_includes_question_title(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/search", json={"query": "ARIMA Python"})
        result = response.json()["results"][0]
        assert result["title"] == "How do I implement ARIMA in Python?"

    def test_includes_tags(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/search", json={"query": "ARIMA Python"})
        result = response.json()["results"][0]
        assert "python" in result["tags"]

    def test_includes_score(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/search", json={"query": "ARIMA Python"})
        result = response.json()["results"][0]
        assert result["score"] == 42

    def test_includes_answers(self, client):
        client.mock_es.search.side_effect = [
            make_es_response([SAMPLE_QUESTION]),
            make_es_response([SAMPLE_ANSWER]),  # bulk answer fetch
        ]
        response = client.post("/search", json={"query": "ARIMA Python"})
        result = response.json()["results"][0]
        assert "answers" in result

    def test_marks_accepted_answer(self, client):
        client.mock_es.search.side_effect = [
            make_es_response([SAMPLE_QUESTION]),
            make_es_response([SAMPLE_ANSWER]),  # bulk answer fetch
        ]
        response = client.post("/search", json={"query": "ARIMA Python"})
        answer = response.json()["results"][0]["answers"][0]
        assert answer["is_accepted"] is True

    def test_filters_by_community(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        client.post("/search", json={"query": "ARIMA", "community": "stackoverflow"})
        call_body = client.mock_es.search.call_args_list[0][1]["body"]
        must = call_body["query"]["bool"]["must"]
        assert any(c.get("term", {}).get("community") == "stackoverflow" for c in must)

    def test_filters_by_tags(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        client.post("/search", json={"query": "ARIMA", "tags": ["python"]})
        call_body = client.mock_es.search.call_args_list[0][1]["body"]
        must = call_body["query"]["bool"]["must"]
        assert any("terms" in c for c in must)

    def test_filters_by_min_score(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        client.post("/search", json={"query": "ARIMA", "min_score": 10})
        call_body = client.mock_es.search.call_args_list[0][1]["body"]
        must = call_body["query"]["bool"]["must"]
        score_filter = next(c for c in must if "range" in c)
        assert score_filter["range"]["score"]["gte"] == 10

    def test_uses_num_results(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        client.post("/search", json={"query": "ARIMA", "num_results": 3})
        call_body = client.mock_es.search.call_args[1]["body"]
        assert call_body["size"] == 3

    def test_returns_500_on_es_error(self, client):
        client.mock_es.search.side_effect = Exception("ES error")
        response = client.post("/search", json={"query": "ARIMA"})
        assert response.status_code == 500


# ------------------------------------------------------------------ #
# Get post                                                             #
# ------------------------------------------------------------------ #

class TestGetPost:
    def test_returns_200_for_existing_post(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/get_post", json={"post_id": 12345})
        assert response.status_code == 200

    def test_returns_404_for_missing_post(self, client):
        client.mock_es.search.return_value = make_es_response([])
        response = client.post("/get_post", json={"post_id": 99999})
        assert response.status_code == 404

    def test_returns_question_fields(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_QUESTION])
        response = client.post("/get_post", json={"post_id": 12345})
        data = response.json()
        assert data["post_id"] == 12345
        assert data["post_type"] == "question"
        assert data["title"] == "How do I implement ARIMA in Python?"

    def test_returns_answers_for_question(self, client):
        client.mock_es.search.side_effect = [
            make_es_response([SAMPLE_QUESTION]),
            make_es_response([SAMPLE_ANSWER]),
            make_es_response([SAMPLE_COMMENT]),
            make_es_response([]),
        ]
        response = client.post("/get_post", json={"post_id": 12345})
        assert "answers" in response.json()

    def test_returns_comments_for_question(self, client):
        client.mock_es.search.side_effect = [
            make_es_response([SAMPLE_QUESTION]),
            make_es_response([SAMPLE_ANSWER]),
            make_es_response([SAMPLE_COMMENT]),
            make_es_response([]),
        ]
        response = client.post("/get_post", json={"post_id": 12345})
        assert "comments" in response.json()

    def test_returns_answer_post_type(self, client):
        client.mock_es.search.side_effect = [
            make_es_response([SAMPLE_ANSWER]),
            make_es_response([]),
        ]
        response = client.post("/get_post", json={"post_id": 12346})
        assert response.json()["post_type"] == "answer"

    def test_returns_500_on_es_error(self, client):
        client.mock_es.search.side_effect = Exception("ES error")
        response = client.post("/get_post", json={"post_id": 12345})
        assert response.status_code == 500


# ------------------------------------------------------------------ #
# Search comments                                                      #
# ------------------------------------------------------------------ #

class TestSearchComments:
    def test_returns_200(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_COMMENT])
        response = client.post("/search_comments", json={"query": "statsmodels"})
        assert response.status_code == 200

    def test_returns_results_list(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_COMMENT])
        response = client.post("/search_comments", json={"query": "statsmodels"})
        assert "results" in response.json()
        assert isinstance(response.json()["results"], list)

    def test_returns_comment_text(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_COMMENT])
        response = client.post("/search_comments", json={"query": "statsmodels"})
        result = response.json()["results"][0]
        assert result["text"] == "Have you tried statsmodels?"

    def test_returns_empty_on_no_results(self, client):
        client.mock_es.search.return_value = make_es_response([])
        response = client.post("/search_comments", json={"query": "xyznonexistent"})
        assert response.json()["results"] == []

    def test_filters_by_community(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_COMMENT])
        client.post("/search_comments", json={"query": "statsmodels", "community": "stackoverflow"})
        call_body = client.mock_es.search.call_args[1]["body"]
        must = call_body["query"]["bool"]["must"]
        assert any(c.get("term", {}).get("community") == "stackoverflow" for c in must)

    def test_uses_num_results(self, client):
        client.mock_es.search.return_value = make_es_response([SAMPLE_COMMENT])
        client.post("/search_comments", json={"query": "statsmodels", "num_results": 3})
        call_body = client.mock_es.search.call_args[1]["body"]
        assert call_body["size"] == 3

    def test_returns_500_on_es_error(self, client):
        client.mock_es.search.side_effect = Exception("ES error")
        response = client.post("/search_comments", json={"query": "statsmodels"})
        assert response.status_code == 500