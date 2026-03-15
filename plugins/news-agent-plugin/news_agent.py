import sys
import json
from news_fetcher import fetch_news_as_dict

def main():
    query = sys.argv[1] if len(sys.argv) > 1 else ""
    print("LOCAL NEWS TOOL EXECUTED | query=", query, file=sys.stderr)

    keywords = [x.strip() for x in query.split() if x.strip()]

    result = fetch_news_as_dict(
        keywords=keywords,
        max_items_per_feed=10
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()