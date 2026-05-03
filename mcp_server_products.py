import json
import os
import sqlite3

from mcp.server.fastmcp import FastMCP


DB_PATH = os.environ.get("PRODUCTS_DB_PATH", "products.db")
mcp = FastMCP("products-db")


def query(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


@mcp.tool()
def search_products(keyword: str, limit: int = 5, min_price: int = None, max_price: int = None) -> str:
    """키워드로 상품을 검색합니다.

    상품명, 설명, 카테고리에 keyword가 포함된 상품을 찾습니다.
    min_price와 max_price를 함께 사용하면 가격 범위를 제한할 수 있습니다.
    """
    limit = max(1, min(limit, 20))
    pattern = f"%{keyword}%"

    sql = """
        SELECT id, name, category, price, stock
        FROM products
        WHERE (name LIKE ? OR description LIKE ? OR category LIKE ?)
    """
    params = [pattern, pattern, pattern]

    if min_price is not None:
        sql += " AND price >= ?"
        params.append(min_price)
    if max_price is not None:
        sql += " AND price <= ?"
        params.append(max_price)

    sql += " ORDER BY id LIMIT ?"
    params.append(limit)

    rows = query(sql, tuple(params))
    if not rows:
        return json.dumps(
            {"count": 0, "results": [], "message": f"'{keyword}'에 해당하는 상품이 없습니다."},
            ensure_ascii=False,
        )
    return json.dumps({"count": len(rows), "results": rows}, ensure_ascii=False)


@mcp.tool()
def get_product_detail(product_id: int) -> str:
    """상품 ID로 상세 정보를 조회합니다."""
    if product_id < 1:
        return json.dumps({"error": "product_id는 1 이상의 정수여야 합니다."}, ensure_ascii=False)

    rows = query("SELECT * FROM products WHERE id = ?", (product_id,))
    if not rows:
        return json.dumps({"error": f"ID {product_id}인 상품을 찾을 수 없습니다."}, ensure_ascii=False)
    return json.dumps(rows[0], ensure_ascii=False)


@mcp.tool()
def check_stock(product_id: int) -> str:
    """상품 ID로 현재 재고 수량과 구매 가능 여부를 확인합니다."""
    rows = query("SELECT id, name, stock FROM products WHERE id = ?", (product_id,))
    if not rows:
        return json.dumps({"error": f"ID {product_id}인 상품을 찾을 수 없습니다."}, ensure_ascii=False)

    product = rows[0]
    return json.dumps(
        {
            "product_id": product["id"],
            "name": product["name"],
            "stock": product["stock"],
            "available": product["stock"] > 0,
        },
        ensure_ascii=False,
    )


@mcp.tool()
def list_categories() -> str:
    """등록된 상품 카테고리와 카테고리별 상품 수를 조회합니다."""
    rows = query(
        """
        SELECT category, COUNT(*) AS count
        FROM products
        GROUP BY category
        ORDER BY category
        """
    )
    return json.dumps({"count": len(rows), "categories": rows}, ensure_ascii=False)


@mcp.tool()
def list_low_stock(max_stock: int = 5) -> str:
    """재고가 max_stock 이하인 상품을 조회합니다."""
    rows = query(
        """
        SELECT id, name, category, price, stock
        FROM products
        WHERE stock <= ?
        ORDER BY stock ASC, id ASC
        """,
        (max_stock,),
    )
    return json.dumps({"count": len(rows), "results": rows}, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
