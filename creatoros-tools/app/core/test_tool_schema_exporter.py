
import unittest
import json

from app.models.tool_schema import ToolSchema
from app.core.tool_schema_exporter import ToolSchemaExporter


class TestToolSchemaExporter(unittest.TestCase):

    def setUp(self):

        self.schemas = [
            ToolSchema(
                name="rss_tool",
                action="collect",
                description="Thu thập dữ liệu RSS"
            ),
            ToolSchema(
                name="article_tool",
                action="extract",
                description="Trích xuất nội dung bài viết",
                parameters={
                    "type": "object",
                    "properties": {
                        "article_url": {
                            "type": "string",
                            "description": "URL bài viết"
                        }
                    },
                    "required": ["article_url"]
                }
            )
        ]

    def test_export_tools_success(self):

        tools = ToolSchemaExporter.to_openai_tools(
            self.schemas
        )

        self.assertEqual(len(tools), 2)

        self.assertEqual(
            tools[0]["function"]["name"],
            "rss_tool_collect"
        )

        self.assertEqual(
            tools[1]["function"]["name"],
            "article_tool_extract"
        )

    def test_export_function_description(self):

        tools = ToolSchemaExporter.to_openai_tools(
            self.schemas
        )

        self.assertEqual(
            tools[0]["function"]["description"],
            "Thu thập dữ liệu RSS"
        )

    def test_export_function_parameters(self):

        tools = ToolSchemaExporter.to_openai_tools(
            self.schemas
        )

        parameters = tools[1]["function"]["parameters"]

        self.assertEqual(parameters["type"], "object")

        self.assertIn(
            "article_url",
            parameters["properties"]
        )

        self.assertEqual(
            parameters["required"],
            ["article_url"]
        )

    def test_export_duplicate_function_name(self):

        duplicate_schemas = [
            ToolSchema(
                name="rss_tool",
                action="collect",
                description="RSS Tool"
            ),
            ToolSchema(
                name="rss_tool",
                action="collect",
                description="Another RSS Tool"
            )
        ]

        with self.assertRaises(ValueError):

            ToolSchemaExporter.to_openai_tools(
                duplicate_schemas
            )

    def test_export_json(self):

        result = ToolSchemaExporter.to_json(
            self.schemas
        )

        parsed_result = json.loads(result)

        self.assertEqual(len(parsed_result), 2)

        self.assertEqual(
            parsed_result[0]["type"],
            "function"
        )

    def test_export_empty_list(self):

        result = ToolSchemaExporter.to_openai_tools([])

        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
