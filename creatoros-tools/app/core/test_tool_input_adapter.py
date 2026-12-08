
import unittest

from pydantic import ValidationError

from app.core.tool_input_adapter import (
    ArticleExtractInput,
    ToolInputAdapter
)

from app.models.agent_state import AgentState
from app.models.rss_item import RSSItem


class TestToolInputAdapter(unittest.TestCase):

    def setUp(self):

        self.rss_item = RSSItem(
            sourceName="VnExpress",
            sourceUrl="https://example.com/news/article-01",
            rssTitle="Bài viết kiểm thử",
            rssSummary="Nội dung tóm tắt"
        )

        self.state = AgentState(
            task_id="test-task-001",
            rss_items=[self.rss_item]
        )

    def test_validate_article_input_success(self):

        result = ArticleExtractInput.model_validate({
            "article_url": "https://example.com/news/article-01"
        })

        self.assertEqual(
            str(result.article_url),
            "https://example.com/news/article-01"
        )

    def test_reject_invalid_url(self):

        with self.assertRaises(ValidationError):

            ArticleExtractInput.model_validate({
                "article_url": "not-a-url"
            })

    def test_reject_extra_fields(self):

        with self.assertRaises(ValidationError):

            ArticleExtractInput.model_validate({
                "article_url": "https://example.com/news/article-01",
                "unknown_field": "unexpected"
            })

    def test_resolve_article_input_success(self):

        result = ToolInputAdapter.resolve_article_input(
            arguments={
                "article_url": "https://example.com/news/article-01"
            },
            state=self.state
        )

        self.assertEqual(
            result.source_url,
            self.rss_item.source_url
        )

    def test_resolve_article_input_not_found(self):

        with self.assertRaises(ValueError):

            ToolInputAdapter.resolve_article_input(
                arguments={
                    "article_url": "https://example.com/news/unknown"
                },
                state=self.state
            )

    def test_build_article_arguments(self):

        result = ToolInputAdapter.build_article_arguments(
            arguments={
                "article_url": "https://example.com/news/article-01"
            },
            state=self.state
        )

        self.assertIn("rss_item", result)

        self.assertEqual(
            result["rss_item"].rss_title,
            "Bài viết kiểm thử"
        )


if __name__ == "__main__":
    unittest.main()
