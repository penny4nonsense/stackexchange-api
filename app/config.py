"""
app.config
----------
Configuration settings loaded from environment variables.
"""

import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    es_host: str = os.getenv("ES_HOST", "http://localhost:9200")
    es_timeout: int = int(os.getenv("ES_TIMEOUT", "30"))
    posts_index: str = "se_posts"
    comments_index: str = "se_comments"
    default_num_results: int = 5
    default_min_score: int = 1
    default_max_answers: int = 3


settings = Settings()