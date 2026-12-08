
from pydantic import BaseModel, Field, HttpUrl, ConfigDict

from app.models.agent_state import AgentState
from app.models.rss_item import RSSItem


class ArticleExtractInput(BaseModel):

    model_config = ConfigDict(extra="forbid")

    article_url: HttpUrl = Field(
        ...,
        description="URL của bài viết cần trích xuất"
    )


class ToolInputAdapter:

    @staticmethod
    def resolve_article_input(
        arguments: dict,
        state: AgentState
    ) -> RSSItem:

        # 1. Validate dữ liệu LLM gửi vào
        validated_input = ArticleExtractInput.model_validate(
            arguments
        )

        article_url = str(validated_input.article_url)

        # 2. Tìm RSSItem tương ứng trong AgentState
        for rss_item in state.rss_items:

            if str(rss_item.source_url) == article_url:
                return rss_item

        # 3. Không tìm thấy bài viết
        raise ValueError(
            f"Không tìm thấy RSSItem tương ứng với URL: {article_url}"
        )

    @staticmethod
    def build_article_arguments(
        arguments: dict,
        state: AgentState
    ) -> dict:

        rss_item = ToolInputAdapter.resolve_article_input(
            arguments=arguments,
            state=state
        )

        # 4. Chuyển đổi sang định dạng ArticleTool cần
        return {
            "rss_item": rss_item
        }
