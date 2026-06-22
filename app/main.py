"""
app.main
--------
FastAPI service exposing Stack Exchange search over local Elasticsearch.
"""

from fastapi import FastAPI, HTTPException
from elasticsearch import Elasticsearch

from app.config import settings
from app.models import (
    SearchRequest,
    GetPostRequest,
    SearchCommentsRequest,
    HealthResponse,
    StatsResponse,
)


app = FastAPI(
    title="Stack Exchange API",
    description="Search Stack Exchange communities via local Elasticsearch.",
    version="0.1.0",
)

es = Elasticsearch(settings.es_host, request_timeout=settings.es_timeout)


# ------------------------------------------------------------------ #
# Helpers                                                              #
# ------------------------------------------------------------------ #

def _get_answers(post_id: int, community: str, accepted_id: int | None) -> list[dict]:
    """Fetch top answers for a single question."""
    try:
        response = es.search(
            index=settings.posts_index,
            body={
                "query": {
                    "bool": {
                        "must": [
                            {"term": {"parent_id": post_id}},
                            {"term": {"post_type": "answer"}},
                            {"term": {"community": community}},
                        ]
                    }
                },
                "sort": [{"score": {"order": "desc"}}],
                "size": settings.default_max_answers,
            }
        )
        return [
            _format_answer(hit["_source"], accepted_id)
            for hit in response["hits"]["hits"]
        ]
    except Exception:
        return []

def _get_answers_bulk(
        post_ids: list[int],
        community: str,
        accepted_ids: dict[int, int | None],
) -> dict[int, list[dict]]:
    """
    Fetch answers for multiple questions in a single ES query.

    Returns a dict mapping post_id -> list of formatted answers.
    """
    if not post_ids:
        return {}
    try:
        response = es.search(
            index=settings.posts_index,
            body={
                "query": {
                    "bool": {
                        "must": [
                            {"terms": {"parent_id": post_ids}},
                            {"term": {"post_type": "answer"}},
                        ]
                    }
                },
                "sort": [{"score": {"order": "desc"}}],
                "size": len(post_ids) * settings.default_max_answers,
            }
        )

        # Group answers by parent_id
        answers_by_post: dict[int, list[dict]] = {pid: [] for pid in post_ids}
        for hit in response["hits"]["hits"]:
            source = hit["_source"]
            parent_id = source.get("parent_id")
            if parent_id in answers_by_post:
                accepted_id = accepted_ids.get(parent_id)
                if len(answers_by_post[parent_id]) < settings.default_max_answers:
                    answers_by_post[parent_id].append(
                        _format_answer(source, accepted_id)
                    )

        return answers_by_post
    except Exception:
        return {pid: [] for pid in post_ids}


def _get_comments(post_id: int, community: str) -> list[dict]:
    """Fetch comments for a post."""
    try:
        response = es.search(
            index=settings.comments_index,
            body={
                "query": {
                    "bool": {
                        "must": [
                            {"term": {"post_id": post_id}},
                            {"term": {"community": community}},
                        ]
                    }
                },
                "sort": [{"score": {"order": "desc"}}],
                "size": 5,
            }
        )
        return [hit["_source"] for hit in response["hits"]["hits"]]
    except Exception:
        return []


def _format_answer(answer: dict, accepted_id: int | None) -> dict:
    """Format an answer for the response."""
    return {
        "post_id": answer.get("post_id"),
        "score": answer.get("score", 0),
        "body": answer.get("body", ""),
        "is_accepted": accepted_id is not None and answer.get("post_id") == accepted_id,
        "creation_date": answer.get("creation_date"),
    }


def _format_question(question: dict, include_answers: bool = True) -> dict:
    """Format a question with optional answers."""
    post_id = question.get("post_id")
    community = question.get("community", "")
    accepted_id = question.get("accepted_answer_id")

    result = {
        "post_id": post_id,
        "post_type": "question",
        "title": question.get("title", ""),
        "body": question.get("body", ""),
        "tags": question.get("tags", []),
        "score": question.get("score", 0),
        "view_count": question.get("view_count"),
        "answer_count": question.get("answer_count", 0),
        "accepted_answer_id": accepted_id,
        "community": community,
        "creation_date": question.get("creation_date"),
        "answers": [],
    }

    if include_answers:
        answers = _get_answers(post_id, community, accepted_id)
        result["answers"] = [_format_answer(a, accepted_id) for a in answers]

    return result


# ------------------------------------------------------------------ #
# Routes                                                               #
# ------------------------------------------------------------------ #

@app.get("/health", response_model=HealthResponse)
def health():
    """Check API and Elasticsearch health."""
    try:
        connected = es.ping()
    except Exception:
        connected = False
    return HealthResponse(status="ok", es_connected=connected)


@app.get("/stats", response_model=StatsResponse)
def stats():
    """Return index statistics."""
    try:
        posts_response = es.search(
            index=settings.posts_index,
            body={
                "size": 0,
                "aggs": {
                    "by_community": {"terms": {"field": "community", "size": 50}}
                }
            }
        )
        comments_response = es.count(index=settings.comments_index)

        total_posts = posts_response["hits"]["total"]["value"]
        total_comments = comments_response["count"]
        communities = {
            bucket["key"]: bucket["doc_count"]
            for bucket in posts_response["aggregations"]["by_community"]["buckets"]
        }

        return StatsResponse(
            total_posts=total_posts,
            total_comments=total_comments,
            communities=communities,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



@app.post("/search")
def search(request: SearchRequest):
    """Full text search returning questions with top answers."""
    must = [
        {
            "multi_match": {
                "query": request.query,
                "fields": ["title^3", "body"],
                "type": "best_fields",
            }
        },
        {"term": {"post_type": "question"}},
        {"range": {"score": {"gte": request.min_score}}},
    ]

    if request.community:
        must.append({"term": {"community": request.community}})

    if request.tags:
        must.append({"terms": {"tags": request.tags}})

    try:
        response = es.search(
            index=settings.posts_index,
            body={
                "query": {"bool": {"must": must}},
                "sort": [
                    {"_score": {"order": "desc"}},
                    {"score": {"order": "desc"}},
                ],
                "size": request.num_results,
            }
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    hits = response["hits"]["hits"]
    if not hits:
        return {"results": [], "total": 0}

    # Build questions without answers first
    questions = [hit["_source"] for hit in hits]
    post_ids = [q["post_id"] for q in questions if q.get("post_id")]
    accepted_ids = {
        q["post_id"]: q.get("accepted_answer_id")
        for q in questions if q.get("post_id")
    }

    # Fetch all answers in one query
    answers_by_post = _get_answers_bulk(post_ids, request.community or "", accepted_ids)

    # Assemble results
    results = []
    for question in questions:
        post_id = question.get("post_id")
        result = _format_question(question, include_answers=False)
        result["answers"] = answers_by_post.get(post_id, [])
        results.append(result)

    return {"results": results, "total": response["hits"]["total"]["value"]}


@app.post("/get_post")
def get_post(request: GetPostRequest):
    """Retrieve a specific post with answers and comments."""
    must = [{"term": {"post_id": request.post_id}}]
    if request.community:
        must.append({"term": {"community": request.community}})

    try:
        response = es.search(
            index=settings.posts_index,
            body={"query": {"bool": {"must": must}}, "size": 1}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    hits = response["hits"]["hits"]
    if not hits:
        raise HTTPException(status_code=404, detail=f"Post {request.post_id} not found.")

    post = hits[0]["_source"]
    post_id = post.get("post_id")
    community = post.get("community", "")

    if post.get("post_type") == "question":
        result = _format_question(post, include_answers=True)
        result["comments"] = _get_comments(post_id, community)
    else:
        result = {
            "post_id": post_id,
            "post_type": "answer",
            "body": post.get("body", ""),
            "score": post.get("score", 0),
            "community": community,
            "creation_date": post.get("creation_date"),
            "comments": _get_comments(post_id, community),
        }

    return result


@app.post("/search_comments")
def search_comments(request: SearchCommentsRequest):
    """Search comments by text."""
    must = [
        {"match": {"text": request.query}},
        {"range": {"score": {"gte": 1}}},
    ]
    if request.community:
        must.append({"term": {"community": request.community}})

    try:
        response = es.search(
            index=settings.comments_index,
            body={
                "query": {"bool": {"must": must}},
                "sort": [{"score": {"order": "desc"}}],
                "size": request.num_results,
            }
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    hits = response["hits"]["hits"]
    return {
        "results": [hit["_source"] for hit in hits],
        "total": response["hits"]["total"]["value"],
    }