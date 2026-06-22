"""
app.models
----------
Pydantic request and response models.
"""

from pydantic import BaseModel


class SearchRequest(BaseModel):
    query: str
    community: str | None = None
    tags: list[str] | None = None
    min_score: int = 1
    num_results: int = 5


class GetPostRequest(BaseModel):
    post_id: int
    community: str | None = None


class SearchCommentsRequest(BaseModel):
    query: str
    community: str | None = None
    num_results: int = 5


class HealthResponse(BaseModel):
    status: str
    es_connected: bool


class StatsResponse(BaseModel):
    total_posts: int
    total_comments: int
    communities: dict[str, int]