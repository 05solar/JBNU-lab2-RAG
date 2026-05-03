import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import OpenAI


MODEL = "gpt-4o-mini"


def ensure_api_key():
    if os.environ.get("OPENAI_API_KEY"):
        return

    import getpass

    key = getpass.getpass("OpenAI API Key를 입력하세요: ").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY가 필요합니다.")
    os.environ["OPENAI_API_KEY"] = key


def mcp_tool_to_openai(mcp_tool):
    return {
        "type": "function",
        "function": {
            "name": mcp_tool.name,
            "description": mcp_tool.description or "",
            "parameters": mcp_tool.inputSchema or {"type": "object", "properties": {}},
        },
    }


def build_server_params(db_path):
    return StdioServerParameters(
        command=sys.executable,
        args=["mcp_server_products.py"],
        env={**os.environ, "PRODUCTS_DB_PATH": os.path.abspath(db_path)},
    )


async def chat_with_mcp(openai_client, server_params, user_message, max_iterations=5, verbose=True):
    async with stdio_client(server_params, errlog=None) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            openai_tools = [mcp_tool_to_openai(tool) for tool in tools_result.tools]

            messages = [
                {
                    "role": "system",
                    "content": (
                        "당신은 상품 데이터베이스를 조회할 수 있는 한국어 쇼핑 도우미입니다. "
                        "사용자 질문에 답하기 위해 필요한 도구를 호출하고, 결과를 정확하게 요약하세요. "
                        "가격은 '1,234,000원' 형식으로 표시하고, 재고가 0이면 품절이라고 말하세요. "
                        "도구 결과에 없는 정보는 추측하지 마세요."
                    ),
                },
                {"role": "user", "content": user_message},
            ]

            for iteration in range(max_iterations):
                resp = openai_client.chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    tools=openai_tools,
                )
                msg = resp.choices[0].message

                if not msg.tool_calls:
                    return msg.content, iteration

                messages.append(msg)
                for tool_call in msg.tool_calls:
                    name = tool_call.function.name
                    args = json.loads(tool_call.function.arguments or "{}")
                    if verbose:
                        print(f"도구 호출: {name}({args})")

                    try:
                        result = await session.call_tool(name, args)
                        result_text = result.content[0].text if result.content else "(빈 응답)"
                    except Exception as exc:
                        result_text = f"호출 오류: {exc}"

                    if verbose:
                        preview = result_text[:160]
                        suffix = "..." if len(result_text) > 160 else ""
                        print(f"  -> {preview}{suffix}")

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": result_text,
                        }
                    )

            return "최대 도구 호출 반복 횟수를 초과했습니다.", max_iterations


async def show_tools(server_params):
    async with stdio_client(server_params, errlog=None) as (read, write):
        async with ClientSession(read, write) as session:
            init_result = await session.initialize()
            print(f"서버 연결: {init_result.serverInfo.name} v{init_result.serverInfo.version}")
            tools_result = await session.list_tools()
            print(f"노출된 도구 {len(tools_result.tools)}개:")
            for tool in tools_result.tools:
                description = (tool.description or "").splitlines()[0]
                print(f"  - {tool.name}: {description}")


async def interactive_chat(db_path):
    ensure_api_key()
    openai_client = OpenAI()
    server_params = build_server_params(db_path)

    print("상품 DB MCP 챗봇이 시작되었습니다.")
    print('예시: "노트북 추천해줘", "갤럭시 탭 S10 재고 있어?", "품절 상품 알려줘"')
    print("종료: quit, exit, 종료")
    print("=" * 70)

    try:
        while True:
            user_input = input("\nYou: ").strip()
            if user_input.lower() in ("quit", "exit", "종료"):
                break
            if not user_input:
                continue

            answer, iterations = await chat_with_mcp(openai_client, server_params, user_input)
            print(f"\nBot: {answer}")
            if iterations:
                print(f"MCP 호출 {iterations}회")
    except KeyboardInterrupt:
        print("\n중단됨")

    print("\n대화 종료")


def parse_args():
    parser = argparse.ArgumentParser(description="상품 DB MCP 챗봇")
    parser.add_argument("--db", default="products.db", help="상품 SQLite DB 경로")
    parser.add_argument("--tools", action="store_true", help="MCP 서버 도구 목록만 확인")
    return parser.parse_args()


def main():
    args = parse_args()
    if not os.path.exists(args.db):
        raise FileNotFoundError(
            f"DB 파일을 찾을 수 없습니다: {args.db}\n먼저 create_products_db.py를 실행하세요."
        )

    server_params = build_server_params(args.db)
    if args.tools:
        asyncio.run(show_tools(server_params))
    else:
        asyncio.run(interactive_chat(args.db))


if __name__ == "__main__":
    main()
