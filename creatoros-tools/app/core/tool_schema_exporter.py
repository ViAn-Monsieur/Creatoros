
import json
from google import genai
from google.genai import types
from app.models.tool_schema import ToolSchema


class ToolSchemaExporter:

    @staticmethod
    def to_openai_tools(
        schemas: list[ToolSchema]
    ) -> list[dict]:

        tools = []
        registered_names = set()

        for schema in schemas:

            # Tạo tên Function từ Tool và Action
            function_name = f"{schema.name}_{schema.action}"

            # Kiểm tra tên Function trùng lặp
            if function_name in registered_names:
                raise ValueError(
                    f"Duplicate function name: {function_name}"
                )

            registered_names.add(function_name)

            # Chuyển ToolSchema thành Function Definition
            tool_definition = {
                "type": "function",
                "function": {
                    "name": function_name,
                    "description": schema.description,
                    "parameters": schema.parameters
                }
            }

            tools.append(tool_definition)

        return tools

    @staticmethod
    def to_json(
        schemas: list[ToolSchema],
        indent: int = 4
    ) -> str:

        tools = ToolSchemaExporter.to_openai_tools(schemas)

        return json.dumps(
            tools,
            indent=indent,
            ensure_ascii=False
        )

    @staticmethod
    def to_gemini_tools(
        schemas: list[ToolSchema]
    ) -> list[types.Tool]:
        """
        Chuyển danh sách ToolSchema sang định dạng Gemini.
        """

        function_declarations = []
        registered_names = set()

        for schema in schemas:
            function_name = f"{schema.name}_{schema.action}"

            # Kiểm tra tên function trùng lặp
            if function_name in registered_names:
                raise ValueError(
                    f"Duplicate function name: {function_name}"
                )

            registered_names.add(function_name)

            function_declarations.append(
                types.FunctionDeclaration(
                    name=function_name,
                    description=schema.description,
                    parameters_json_schema=schema.parameters
                )
            )

        if not function_declarations:
            return []

        return [
            types.Tool(
                function_declarations=function_declarations
            )
        ]