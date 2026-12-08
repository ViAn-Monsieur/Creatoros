import unittest

from google.genai import types

from app.core.tool_schema_exporter import ToolSchemaExporter
from app.models.tool_schema import ToolSchema


class TestGeminiToolExporter(unittest.TestCase):

    def setUp(self):
        self.schemas = [
            ToolSchema(
                name="rss_tool",
                action="collect",
                description="Collect articles from RSS feeds",
                parameters={
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            ),
            ToolSchema(
                name="article_tool",
                action="extract",
                description="Extract article content",
                parameters={
                    "type": "object",
                    "properties": {
                        "article_url": {
                            "type": "string",
                            "format": "uri",
                            "description": "URL of the article"
                        }
                    },
                    "required": ["article_url"]
                }
            )
        ]

    def test_export_returns_gemini_tool(self):
        result = ToolSchemaExporter.to_gemini_tools(
            self.schemas
        )

        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], types.Tool)

    def test_export_function_declarations(self):
        result = ToolSchemaExporter.to_gemini_tools(
            self.schemas
        )

        declarations = result[0].function_declarations

        self.assertEqual(len(declarations), 2)

        self.assertEqual(
            declarations[0].name,
            "rss_tool_collect"
        )

        self.assertEqual(
            declarations[1].name,
            "article_tool_extract"
        )

    def test_export_function_description(self):
        result = ToolSchemaExporter.to_gemini_tools(
            self.schemas
        )

        declarations = result[0].function_declarations

        self.assertEqual(
            declarations[0].description,
            "Collect articles from RSS feeds"
        )

    def test_export_function_parameters(self):
        result = ToolSchemaExporter.to_gemini_tools(
            self.schemas
        )

        declarations = result[0].function_declarations

        parameters = declarations[1].parameters_json_schema

        self.assertEqual(
            parameters["type"],
            "object"
        )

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
            self.schemas[0],
            self.schemas[0]
        ]

        with self.assertRaisesRegex(
            ValueError,
            "Duplicate function name"
        ):
            ToolSchemaExporter.to_gemini_tools(
                duplicate_schemas
            )

    def test_export_empty_schemas(self):
        result = ToolSchemaExporter.to_gemini_tools([])

        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()