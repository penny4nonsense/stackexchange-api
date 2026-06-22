import requests

# Health check
response = requests.get("http://localhost:8000/health")
print("Health:", response.json())

# Stats
response = requests.get("http://localhost:8000/stats")
print("Stats:", response.json())

# Search
response = requests.post("http://localhost:8000/search", json={
    "query": "ARIMA time series Python",
    "community": "stackoverflow",
    "num_results": 2
})
print("Search:", response.json())